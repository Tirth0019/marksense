"""
MarkSense parent report generator (static, no AI, no API key).

Reads only CSV files:
  banks/    question_bank_READING.csv, question_bank_QR.csv, question_bank_AR.csv  (answer keys + tags)
  config/   mocks.csv, tips.csv, score_bands.csv, school_cutoffs.csv, centre.csv,
            skill_descriptions.csv, weekly_plan.csv, writing_rubric.csv
  data/     a responses CSV (one row per student per question, from the OMR reader)
and writes one 4-page A4 PDF per student.

Command line:
  python3 generate_report.py --mock "Mock 1" --responses data/responses_mock1_SAMPLE.csv --student 120101
  python3 generate_report.py --mock "Mock 1" --responses data/responses_mock1_SAMPLE.csv --all

From Python (e.g. inside the FastAPI app):
  from generate_report import build_report
  pdf_path = build_report("120101", "Mock 1", "data/responses_mock1.csv")

Needs: pip install matplotlib reportlab

Responses format: her responses_TEMPLATE.csv. Besides one row per question and one Writing row
(the Writing total), MarkSense adds optional rows for the Writing card:
  section "Writing rubric",   question = a key from config/writing_rubric.csv, response = the mark
  section "Writing feedback", question = strength / next,                      response = the text

The centre's rules (v1.1, December 2026 feedback):
  - Palette: Deep Navy #243162, Vibrant Orange #F5953E, Bright Blue #376BDF on white.
    Reading = navy, Quantitative = blue, Abstract = orange. Green right, red wrong.
  - Four bands out of 400 (config/score_bands.csv), judged on the printed (rounded) total.
  - "Questions missed", never "marks lost". No conclusion that a student ran out of time:
    "Possible pacing concern" only with 3+ blanks in the last 8 questions of a section.
  - Easy questions missed are "Potential careless errors - review required", never put down to rushing.
  - Writing is required: a report is never built without the Writing mark.
  - School cut-offs are hidden unless SHOW_CUTOFFS is on (rules.py, or show_cutoffs=True).
"""
import argparse
import collections
import json
import csv
import io
import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

try:  # imported by MarkSense as report_engine.generate_report
    from report_engine.rules import (DEVELOPING_FROM, LATE_FROM, MIN_CLASS, MIN_Q, PLAN_TASKS, SHOW_CLASS,
                                     QUESTIONS_PER_SECTION, SHOW_CUTOFFS, STRONG_FROM, level_name,
                                     pacing_concern, shown_total)
except ImportError:  # run from this folder: python3 generate_report.py ...
    from rules import (DEVELOPING_FROM, LATE_FROM, MIN_CLASS, MIN_Q, PLAN_TASKS, SHOW_CLASS,
                       QUESTIONS_PER_SECTION, SHOW_CUTOFFS, STRONG_FROM, level_name,
                       pacing_concern, shown_total)

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = 5
try:
    from report_engine import cutoffs as _cutoffs
except ImportError:
    import cutoffs as _cutoffs

# ---------------- fonts: Carlito (metric-compatible with Calibri, SIL Open Font License, in assets/fonts) ----------------
FONT, BOLD, ITALIC = 'Helvetica', 'Helvetica-Bold', 'Helvetica-Oblique'


def _register_fonts():
    global FONT, BOLD, ITALIC
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    d = os.path.join(HERE, 'assets', 'fonts')
    files = {'Carlito': 'Carlito-Regular.ttf', 'Carlito-Bold': 'Carlito-Bold.ttf',
             'Carlito-Italic': 'Carlito-Italic.ttf', 'Carlito-BoldItalic': 'Carlito-BoldItalic.ttf'}
    if not all(os.path.exists(os.path.join(d, f)) for f in files.values()):
        return   # falls back to Helvetica
    for name, f in files.items():
        pdfmetrics.registerFont(TTFont(name, os.path.join(d, f)))
    addMapping('Carlito', 0, 0, 'Carlito')
    addMapping('Carlito', 1, 0, 'Carlito-Bold')
    addMapping('Carlito', 0, 1, 'Carlito-Italic')
    addMapping('Carlito', 1, 1, 'Carlito-BoldItalic')
    FONT, BOLD, ITALIC = 'Carlito', 'Carlito-Bold', 'Carlito-Italic'
    from matplotlib import font_manager
    for f in files.values():
        font_manager.fontManager.addfont(os.path.join(d, f))


_register_fonts()

# ---------------- fixed settings (rules that may change live in rules.py) ----------------
SECTION_DEFS = [  # name exactly as printed, short label, bank file, column in mocks.csv
    ('Reading Comprehension', 'Reading', 'question_bank_READING.csv', 'reading_paper'),
    ('Quantitative Reasoning', 'Quantitative', 'question_bank_QR.csv', 'qr_paper'),
    ('Abstract Reasoning', 'Abstract', 'question_bank_AR.csv', 'ar_paper'),
]
# The centre's palette
NAVY, ORANGE, BLUE = '#243162', '#F5953E', '#376BDF'
SEC_COL = {'Reading Comprehension': NAVY, 'Quantitative Reasoning': BLUE,
           'Abstract Reasoning': ORANGE, 'Writing': '#7E89B8'}
# Text in a section's colour (orange is too light for small text on white)
SEC_TXT = {'Reading Comprehension': NAVY, 'Quantitative Reasoning': '#2453B8',
           'Abstract Reasoning': '#B85F12', 'Writing': '#4F5A8A'}
INK, MUTED, LINE, BG = '#1B2340', '#5B6478', '#E1E4EC', '#F4F6FA'
NAVY_SOFT, ORANGE_SOFT, BLUE_SOFT = '#E9ECF5', '#FEF1E4', '#EAF0FC'
HEAD_SUB = '#C9D0E6'
GOOD, MID, LOW, GREY = '#2E9E5B', '#C98A12', '#D9534F', '#B8BEC9'
LEVEL_COL = {'Few questions': GREY, 'Strong': GOOD, 'Developing': MID, 'Needs focus': LOW}
RUBRIC_SECTION, FEEDBACK_SECTION = 'Writing rubric', 'Writing feedback'
REPORT_SECTION = 'Writing report'   # MarkSense: an imported Writing report (JSON), Mock 1 only


def read_csv(path):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def read_optional(path):
    return read_csv(path) if os.path.exists(path) else []


def level(pct, n):
    name = level_name(pct, n)
    return name, LEVEL_COL[name]


def esc(text):
    return str(text or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


# =====================================================================================
#  1. DATA: everything the report shows is calculated here, before any drawing
# =====================================================================================
def load_rubric(config_dir):
    """[(key, criterion, max)] from config/writing_rubric.csv (empty when the file is missing)."""
    return [(r['key'], r['criterion'], float(r['max']))
            for r in read_optional(os.path.join(config_dir, 'writing_rubric.csv'))]


def load_redo_links(config_dir, mock):
    """config/redo_links.csv: mock,section,url. The online version of each paper, for the student to redo."""
    path = os.path.join(config_dir, 'redo_links.csv')
    if not os.path.exists(path):
        return {}
    return {r['section']: r['url'].strip() for r in read_csv(path) if r['mock'] == mock and r.get('url', '').strip()}


def load_inputs(mock, responses, banks_dir, config_dir):
    """responses: a responses CSV path, or the same rows as a list of dicts (MarkSense passes rows)."""
    mocks = {r['mock']: r for r in read_csv(os.path.join(config_dir, 'mocks.csv'))}
    if mock not in mocks:
        raise ValueError(f'{mock} is not in config/mocks.csv')
    m = mocks[mock]
    sections, bank = [], collections.OrderedDict()
    for name, short, fname, col in SECTION_DEFS:
        paper = m[col]
        rows = [r for r in read_csv(os.path.join(banks_dir, fname)) if r['paper'] == paper]
        if len(rows) != QUESTIONS_PER_SECTION:
            raise ValueError(f'{name}: found {len(rows)} questions for "{paper}" in {fname}, expected {QUESTIONS_PER_SECTION}')
        for r in rows:
            r['section'] = name
            bank[r['question_id']] = r
        sections.append((name, short))
    students = collections.OrderedDict()
    rows = read_csv(responses) if isinstance(responses, (str, os.PathLike)) else responses
    for r in rows:
        if r['mock'] != mock:
            continue
        s = students.setdefault(r['student_id'], {'name': r['student_name'], 'year': r['year_level'],
                                                  'ans': {}, 'writing': None, 'rubric': {}, 'feedback': {},
                                                  'writing_report': None})
        resp = str(r.get('response') or '').strip()
        if r['section'] == 'Writing':
            s['writing'] = float(resp) if resp else None
        elif r['section'] == RUBRIC_SECTION:
            if resp:
                s['rubric'][r['question']] = float(resp)
        elif r['section'] == FEEDBACK_SECTION:
            s['feedback'][r['question']] = resp
        elif r['section'] == REPORT_SECTION:
            s['writing_report'] = json.loads(resp) if resp else None
        else:
            s['ans'][r['question_id']] = resp.upper()
    no_writing = [f"{s['name']} ({sid})" for sid, s in students.items() if s['writing'] is None]
    if no_writing:  # Writing is required: never a report out of 300
        raise ValueError(f'Writing mark missing for {len(no_writing)} student(s): {", ".join(no_writing)}')
    centre = {r['key']: r['value'] for r in read_csv(os.path.join(config_dir, 'centre.csv'))}
    plan = collections.defaultdict(dict)
    for r in read_optional(os.path.join(config_dir, 'weekly_plan.csv')):
        if r['kind'] == 'skill':
            plan['skill'][(r['section'], r['skill'])] = r['task']
        else:
            plan[r['kind']] = r['task']
    return dict(
        mock=mock, mock_info=m, sections=sections, bank=bank, students=students, centre=centre,
        tips={(r['section'], r['skill']): r['tip']
              for r in read_optional(os.path.join(config_dir, 'tips.csv'))},
        descriptions={(r['section'], r['skill']): r['description']
                      for r in read_optional(os.path.join(config_dir, 'skill_descriptions.csv'))},
        shorts={(r['section'], r['skill']): r.get('short') or r['skill']
                for r in read_optional(os.path.join(config_dir, 'skill_descriptions.csv'))},
        plan=dict(plan), rubric=load_rubric(config_dir),
        qr_topics={r['topic']: r for r in read_optional(os.path.join(config_dir, 'qr_topics.csv'))},
        bands=sorted(read_csv(os.path.join(config_dir, 'score_bands.csv')), key=lambda r: -int(r['min_total'])),
        cutoffs=sorted(read_csv(os.path.join(config_dir, 'school_cutoffs.csv')), key=lambda r: -float(r['min_total'])),
        schools=_cutoffs.load_schools(config_dir),
        redo=load_redo_links(config_dir, mock),
        scaling=load_scaling(config_dir, mock),
    )


def load_scaling(config_dir, mock):
    """{section: {number right: scaled /100}} for this mock, from config/score_scaling.csv (optional).
    Client, 20 Dec 2026: Mock 1 Reading only; every other mock and section stays % right."""
    out = collections.defaultdict(dict)
    for r in read_optional(os.path.join(config_dir, 'score_scaling.csv')):
        if r['mock'] == mock:
            out[r['section']][int(r['correct'])] = float(r['scaled'])
    return dict(out)


def mark_sheet(student, bank):
    """One row per question: the question's tags plus res = right / wrong / blank."""
    out = []
    for qid, q in bank.items():
        a = student['ans'].get(qid, '')
        res = 'blank' if a == '' else ('right' if a == q['answer'] else 'wrong')
        out.append(dict(q, given=a, res=res))
    return out


def section_scores(rows, sections, writing, scaling=None):
    """Score /100 per section: % right, or the centre's scaled score where config/score_scaling.csv
    has a table for this mock and section (raw number right -> scaled /100)."""
    sc = {}
    for sec, _ in sections:
        s_rows = [x for x in rows if x['section'] == sec]
        right = sum(x['res'] == 'right' for x in s_rows)
        table = (scaling or {}).get(sec)
        if table:
            if right not in table:
                raise ValueError(f'config/score_scaling.csv has no scaled score for {right} right in {sec}')
            sc[sec] = table[right]
        else:
            sc[sec] = 100 * right / len(s_rows)
    sc['Writing'] = writing
    return sc


def group(rows, key):
    """Group result rows by (section, tag) and count right / missed."""
    g = collections.OrderedDict()
    for x in rows:
        d = g.setdefault((x['section'], x[key]), {'section': x['section'], 'name': x[key], 'n': 0, 'right': 0, 'lost_q': []})
        d['n'] += 1
        if x['res'] == 'right':
            d['right'] += 1
        else:
            d['lost_q'].append(int(x['question']))
    for d in g.values():
        d['pct'] = 100 * d['right'] / d['n']
        d['lost'] = d['n'] - d['right']        # questions missed (wrong or blank)
    return list(g.values())


def weekly_plan(a, inp):
    """Three numbered tasks for before the next mock, from the student's own results."""
    plan, first = inp.get('plan') or {}, a['first']
    tasks = []
    if a['many_blanks'] and plan.get('finish'):
        tasks.append(('Finish every section', plan['finish']))
    nxt = (a['writing_detail'] or {}).get('next', '')
    writing = ('Writing', plan['writing'].replace('{next}', nxt.rstrip('.') + '.')) if nxt and plan.get('writing') else None
    room = PLAN_TASKS - len(tasks) - (1 if writing else 0)
    for f in a['focus']:
        if room <= 0:
            break
        task = (plan.get('skill') or {}).get((f['section'], f['name']))
        if task:
            tasks.append((f"{f['name']} ({f['section'].split()[0]})", task))
            room -= 1
    if writing:
        tasks.append(writing)
    while len(tasks) < PLAN_TASKS and plan.get('default') and not any(t[1] == plan['default'] for t in tasks):
        tasks.append(('Practice paper', plan['default']))
    return [(title, text.replace('{first}', first)) for title, text in tasks[:PLAN_TASKS]]


def analyse(student_id, inp):
    """Return a plain dict with every figure the report needs (handy for an API or a web page too)."""
    bank, sections, students = inp['bank'], inp['sections'], inp['students']
    if student_id not in students:
        raise ValueError(f'Student {student_id} has no answers for {inp["mock"]}')
    me = students[student_id]
    rows = mark_sheet(me, bank)
    if me['writing'] is None:
        raise ValueError(f'{me["name"]} ({student_id}) has no Writing mark: a report needs it')
    scores = section_scores(rows, sections, me['writing'], inp.get('scaling'))
    total = sum(scores.values())
    max_total = 100 * (len(sections) + 1)

    everyone = {sid: mark_sheet(s, bank) for sid, s in students.items()}
    show_class = SHOW_CLASS and len(students) >= MIN_CLASS
    class_avg, class_total = {}, None
    if show_class:
        all_scores = [section_scores(everyone[sid], sections, s['writing'], inp.get('scaling'))
                      for sid, s in students.items()]
        for sec in scores:
            class_avg[sec] = sum(a[sec] for a in all_scores) / len(all_scores)
        class_total = sum(class_avg.values())

    band = next((b['band'] for b in inp['bands'] if shown_total(total) >= int(b['min_total'])), '')  # the printed total
    skills = group(rows, 'skill')
    topics = group(rows, 'topic')
    judged = [s for s in skills if s['n'] >= MIN_Q]
    focus = sorted([s for s in judged if s['lost'] > 0], key=lambda s: (-s['lost'], s['pct']))[:3]
    strengths = [s for s in sorted(judged, key=lambda s: (-s['pct'], -s['n'])) if s['pct'] >= STRONG_FROM][:3]
    slips = [x for x in rows if x['difficulty'] == '1' and x['res'] != 'right']
    late = {sec: [x for x in rows if x['section'] == sec and int(x['question']) >= LATE_FROM] for sec, _ in sections}
    counts = {}
    for sec, _ in sections:
        s_rows = [x for x in rows if x['section'] == sec]
        counts[sec] = {k: sum(x['res'] == k for x in s_rows) for k in ('right', 'wrong', 'blank')}
        counts[sec]['answered'] = counts[sec]['right'] + counts[sec]['wrong']
        counts[sec]['late_blank'] = sum(x['res'] == 'blank' for x in late[sec])
        counts[sec]['late_missed'] = sum(x['res'] != 'right' for x in late[sec])
    pacing = [sec for sec, _ in sections if pacing_concern(counts[sec]['late_blank'])]
    many_blanks = any(c['blank'] >= 3 for c in counts.values())

    difficulty = {}
    for sec, _ in sections:
        for d in '123':
            mine = [x for x in rows if x['section'] == sec and x['difficulty'] == d]
            allr = [x for sid in everyone for x in everyone[sid] if x['section'] == sec and x['difficulty'] == d]
            difficulty[(sec, d)] = (100 * sum(x['res'] == 'right' for x in mine) / max(1, len(mine)),
                                    100 * sum(x['res'] == 'right' for x in allr) / max(1, len(allr)))

    writing_detail = None
    wr = me.get('writing_report')
    if wr:   # imported report: its three areas stand in for the rubric everywhere else in the report
        writing_detail = {'criteria': [(lab, mark, top) for lab, mark, top in wr['areas']],
                          'strength': (wr.get('working') or [''])[0], 'next': wr.get('priority', ''),
                          'report': wr}
    elif inp.get('rubric') and me.get('rubric'):
        writing_detail = {'criteria': [(label, me['rubric'].get(key), top) for key, label, top in inp['rubric']],
                          'strength': me['feedback'].get('strength', ''), 'next': me['feedback'].get('next', '')}
    elif me.get('feedback'):
        writing_detail = {'criteria': [], 'strength': me['feedback'].get('strength', ''),
                          'next': me['feedback'].get('next', '')}

    gain = sum(round(f['lost'] / 2) for f in focus)
    gain_pts = gain / QUESTIONS_PER_SECTION * 100
    a = dict(student_id=student_id, name=me['name'], first=me['name'].split()[0], year=me['year'],
             rows=rows, scores=scores, total=total, max_total=max_total,
             band=band, show_class=show_class, class_avg=class_avg, class_total=class_total,
             n_students=len(students), skills=skills, topics=topics, focus=focus, strengths=strengths,
             slips=slips, late=late, counts=counts, pacing=pacing, many_blanks=many_blanks,
             difficulty=difficulty, gain=gain, gain_pts=gain_pts, projected=total + gain_pts,
             writing_detail=writing_detail)
    a['plan'] = weekly_plan(a, inp)
    return a


# =====================================================================================
#  2. CHARTS (matplotlib -> PNG in memory)
# =====================================================================================
plt.rcParams.update({'font.family': 'Carlito' if FONT == 'Carlito' else 'DejaVu Sans', 'font.size': 8, 'axes.edgecolor': LINE,
                     'axes.labelcolor': MUTED, 'xtick.color': MUTED, 'ytick.color': INK})


def _img(fig):
    b = io.BytesIO()
    fig.savefig(b, format='png', dpi=220, bbox_inches='tight', pad_inches=0.02, transparent=True)
    plt.close(fig)
    b.seek(0)
    return ImageReader(b)


def chart_strips(a, sections):
    """Every question as a circle: green right, red wrong, white with an outline for blank."""
    fig, ax = plt.subplots(figsize=(7.4, 1.75))
    fill = {'right': GOOD, 'wrong': LOW, 'blank': '#FFFFFF'}
    for i, (sec, short) in enumerate(sections):
        y = len(sections) - 1 - i
        xs = [int(x['question']) for x in a['rows'] if x['section'] == sec]
        res = [x['res'] for x in a['rows'] if x['section'] == sec]
        ax.scatter(xs, [y] * len(xs), s=95, c=[fill[r] for r in res],
                   edgecolors=['#8A92A6' if r == 'blank' else fill[r] for r in res], linewidths=0.9, zorder=3)
        ax.text(-0.6, y, short, ha='right', va='center', fontsize=8.5, color=INK, fontweight='bold')
    ax.axvspan(LATE_FROM - 0.55, QUESTIONS_PER_SECTION + 0.55, color=ORANGE_SOFT, zorder=0)
    ax.text((LATE_FROM + QUESTIONS_PER_SECTION) / 2, len(sections) - 0.42, 'last 8 questions',
            ha='center', fontsize=7, color=MUTED)
    ax.set_xlim(-7.5, QUESTIONS_PER_SECTION + 1)
    ax.set_ylim(-0.6, len(sections) - 0.15)
    ax.set_yticks([])
    ax.set_xticks([1, 5, 10, 15, 20, 25, 30, 35])
    ax.tick_params(axis='x', length=0, labelsize=7.5)
    for sp in ax.spines.values():
        sp.set_visible(False)
    return _img(fig)


def chart_difficulty(a, sections):
    fig, axs = plt.subplots(1, len(sections), figsize=(3.6, 1.7), sharey=True)
    for ax, (sec, short) in zip(axs, sections):
        mine = [a['difficulty'][(sec, d)][0] for d in '123']
        cls = [a['difficulty'][(sec, d)][1] for d in '123']
        xs = range(3)
        ax.bar([i - 0.19 for i in xs], mine, width=0.38, color=SEC_COL[sec])
        if a['show_class']:
            ax.bar([i + 0.19 for i in xs], cls, width=0.38, color='#C9CEDA')
        ax.set_xticks(list(xs))
        ax.set_xticklabels(['Easy', 'Med', 'Hard'], fontsize=7.5)
        ax.set_title(short, fontsize=8.5, color=SEC_TXT[sec], pad=3, fontweight='bold')
        ax.set_ylim(0, 105)
        ax.tick_params(axis='y', labelsize=7.5, length=0)
        ax.tick_params(axis='x', length=0)
        for k in ['top', 'right']:
            ax.spines[k].set_visible(False)
    axs[0].set_yticks([0, 50, 100])
    axs[0].set_yticklabels(['0%', '50%', '100%'])
    return _img(fig)


# =====================================================================================
#  3. PDF LAYOUT (reportlab, 4 A4 pages)
# =====================================================================================
class Pdf:
    W, H = A4
    MG = 34

    def __init__(self, path, title):
        self.c = canvas.Canvas(path, pagesize=A4)
        self.c.setTitle(title)

    def txt(self, s, x, y, size=9, col=INK, font=None, align='l'):
        font = font or FONT
        c = self.c
        c.setFont(font, size)
        c.setFillColor(HexColor(col))
        {'l': c.drawString, 'r': c.drawRightString, 'c': c.drawCentredString}[align](x, y, s)

    def box(self, x, y, w, h, fill='#FFFFFF', stroke=LINE, r=6):
        c = self.c
        c.setFillColor(HexColor(fill))
        c.setStrokeColor(HexColor(stroke))
        c.setLineWidth(0.7)
        c.roundRect(x, y, w, h, r, stroke=1, fill=1)

    def pill(self, s, x, y, col, size=7.5, fill=None):
        c = self.c
        c.setFont(BOLD, size)
        w = c.stringWidth(s, BOLD, size) + 10
        c.setFillColor(HexColor(fill or col))
        c.roundRect(x, y - 3, w, size + 6, (size + 6) / 2, stroke=0, fill=1)
        c.setFillColor(white if fill is None else HexColor(col))
        c.drawString(x + 5, y, s)
        return w

    def style(self, size=8.5, col=INK, lead=None, font=None):
        font = font or FONT
        return ParagraphStyle('p', fontName=font, fontSize=size, leading=lead or size * 1.35, textColor=HexColor(col))

    def para_h(self, s, w, size=8.5, lead=None, font=None):
        return Paragraph(s, self.style(size, INK, lead, font)).wrap(w, 900)[1]

    def para(self, s, x, y, w, size=8.5, col=INK, lead=None, font=None):
        p = Paragraph(s, self.style(size, col, lead, font))
        _, h = p.wrap(w, 900)
        p.drawOn(self.c, x, y - h)
        return h

    def bar(self, x, y, w, h, frac, col, track='#ECEEF3'):
        c = self.c
        c.setFillColor(HexColor(track))
        c.roundRect(x, y, w, h, h / 2, stroke=0, fill=1)
        if frac > 0:
            c.setFillColor(HexColor(col))
            c.roundRect(x, y, max(h, w * min(frac, 1)), h, h / 2, stroke=0, fill=1)

    def h2(self, s, y, sub=None, x=None, w=None):
        """Section heading; returns the y just below it."""
        x = self.MG if x is None else x
        self.txt(s, x, y, 13.5, NAVY, BOLD)
        if not sub:
            return y - 10
        h = self.para(sub, x, y - 6, w or (self.W - x - self.MG), 8.5, MUTED)
        return y - 10 - h


def cutoff_sentence(a, schools):
    """Under the cut-off chart: where the total sits among the schools."""
    return _cutoffs.sentence(a, schools, esc)


def goal_text(a, cutoffs):
    """Goal box on the last page. Names a cut-off tier only when cut-offs are shown."""
    goal = (f"Getting half of the missed questions in the three focus skills right next time means "
            f"<b>{a['gain']} more correct answers</b>, worth about <b>{a['gain_pts']:.0f} points</b>. "
            f"That would lift the total from {a['total']:.0f} to about <b>{a['projected']:.0f}</b>")
    nxt_line = next((ct for ct in reversed(cutoffs) if float(ct['min_total']) > a['total']), None)
    if a['show_cutoffs'] and nxt_line and a['projected'] >= float(nxt_line['min_total']):
        goal += f", past the {float(nxt_line['min_total']):.0f}+ line"
    return goal + '. Each correct answer is worth 100 ÷ 35 = about 2.9 points.'


def draw_header(p, page, a, inp):
    c, W, H, MG = p.c, p.W, p.H, p.MG
    centre, mi = inp['centre'], inp['mock_info']
    c.setFillColor(HexColor(NAVY))
    c.rect(0, H - 66, W, 66, stroke=0, fill=1)
    c.setFillColor(HexColor(ORANGE))
    c.rect(0, H - 69, W, 3, stroke=0, fill=1)
    logo = os.path.join(HERE, centre.get('logo', ''))
    if centre.get('logo') and os.path.exists(logo):
        c.setFillColor(white)
        c.roundRect(MG - 6, H - 58, 104, 50, 8, stroke=0, fill=1)   # white tile so the colour logo shows
        c.drawImage(logo, MG, H - 54, 92, 42, preserveAspectRatio=True, mask='auto')
        tx = MG + 112
    else:
        tx = MG
    p.txt(f"{centre.get('report_title', 'Selective Entrance')} {inp['mock']}  ·  Student Report", tx, H - 30, 13.5,
          '#FFFFFF', BOLD)
    p.txt(f"{centre.get('test_name', 'Practice test')}  ·  {mi['date']}", tx, H - 46, 9, HEAD_SUB)
    room = W - MG - (tx + c.stringWidth(f"{centre.get('report_title', 'Selective Entrance')} {inp['mock']}  ·  Student Report",
                                          BOLD, 13.5) + 14)
    size, name = 12.5, a['name']
    while size > 8.5 and c.stringWidth(name, BOLD, size) > room:
        size -= 0.5
    while len(name) > 4 and c.stringWidth(name, BOLD, size) > room:
        name = name[:-2].rstrip() + '…' if not name.endswith('…') else name[:-3].rstrip() + '…'
    p.txt(name, W - MG, H - 30, size, '#FFFFFF', BOLD, 'r')
    p.txt(f"{a['year']}  ·  Student ID {a['student_id']}", W - MG, H - 46, 9, HEAD_SUB, align='r')
    p.txt(f'{page} / {PAGES}', W / 2, 20, 7.5, '#9AA0AE', align='c')


def writing_card(p, a, x, top, w, room=None):
    """Writing performance: total, one bar per criterion, strength and next improvement.
    Returns the card's height (draws nothing when there is no detail to show). With little room
    (room = points available) the criteria go in two columns and the comments in smaller type."""
    d, c = a['writing_detail'], p.c
    if not d:
        return 0
    inner = w - 28
    crit = [x_ for x_ in d['criteria'] if x_[1] is not None]
    texts = [(lab, d[k]) for lab, k in (('Strength', 'strength'), ('Next improvement', 'next')) if d.get(k)]
    th = sum(p.para_h(f'<b>{lab}:</b> {esc(t)}', inner, 9) + 5 for lab, t in texts)
    h = 40 + 21 * len(crit) + (th + 8 if texts else 0) + 6
    if room is not None and h > room:
        return compact_writing_card(p, a, x, top, w, crit, texts)
    p.box(x, top - h, w, h)
    c.setFillColor(HexColor(SEC_COL['Writing']))
    c.rect(x, top - h + 8, 3, h - 16, stroke=0, fill=1)
    p.txt('Writing performance', x + 14, top - 20, 11.5, NAVY, BOLD)
    p.txt(f"{a['scores']['Writing']:g}", x + w - 44, top - 21, 15, INK, BOLD, 'r')
    p.txt('/100', x + w - 14, top - 21, 9, MUTED, align='r')
    yy = top - 42
    lw = 180
    for label, mark, top_mark in crit:
        p.txt(label, x + 14, yy, 9)
        p.bar(x + 14 + lw, yy - 1, inner - lw - 46, 6, (mark or 0) / top_mark, SEC_COL['Writing'])
        p.txt(f'{mark:g}/{top_mark:g}', x + w - 14, yy, 9, INK, BOLD, 'r')
        yy -= 21
    if texts:
        yy -= 2
        c.setStrokeColor(HexColor(LINE))
        c.line(x + 14, yy + 8, x + w - 14, yy + 8)
        for lab, t in texts:
            yy -= p.para(f'<b>{lab}:</b> {esc(t)}', x + 14, yy, inner, 9) + 5
    return h


def compact_writing_card(p, a, x, top, w, crit, texts):
    c, inner = p.c, w - 28
    rows = (len(crit) + 1) // 2
    th = sum(p.para_h(f'<b>{lab}:</b> {esc(t)}', inner, 8, 10) + 3 for lab, t in texts)
    h = 34 + 17 * rows + (th + 6 if texts else 0) + 4
    p.box(x, top - h, w, h)
    c.setFillColor(HexColor(SEC_COL['Writing']))
    c.rect(x, top - h + 8, 3, h - 16, stroke=0, fill=1)
    p.txt('Writing performance', x + 14, top - 18, 11, NAVY, BOLD)
    p.txt(f"{a['scores']['Writing']:g}", x + w - 44, top - 19, 14, INK, BOLD, 'r')
    p.txt('/100', x + w - 14, top - 19, 9, MUTED, align='r')
    colw = (inner - 20) / 2
    for i, (label, mark, top_mark) in enumerate(crit):
        cx, cy = x + 14 + (i % 2) * (colw + 20), top - 36 - (i // 2) * 17
        p.txt(label, cx, cy, 8.5)
        p.bar(cx + 132, cy - 1, colw - 172, 5, (mark or 0) / top_mark, SEC_COL['Writing'])
        p.txt(f'{mark:g}/{top_mark:g}', cx + colw, cy, 8.5, INK, BOLD, 'r')
    yy = top - 36 - rows * 17 + 6
    for lab, t in texts:
        yy -= p.para(f'<b>{lab}:</b> {esc(t)}', x + 14, yy, inner, 8, INK, 10) + 3
    return h


def page_one(p, a, inp):
    c, W, MG = p.c, p.W, p.MG
    sections, cutoffs = inp['sections'], inp['cutoffs']
    draw_header(p, 1, a, inp)
    y = p.H - 98
    p.h2('Results at a glance', y)
    tx, tw, th = MG, 170, 150
    ty = y - 14 - th
    p.box(tx, ty, tw, th, NAVY, NAVY)
    p.txt('TOTAL SCORE', tx + 14, ty + th - 22, 8, HEAD_SUB, BOLD)
    p.txt(f"{a['total']:.0f}", tx + 14, ty + th - 68, 44, '#FFFFFF', BOLD)
    p.txt(f"/ {a['max_total']}", tx + 18 + c.stringWidth(f"{a['total']:.0f}", BOLD, 44), ty + th - 68, 13, HEAD_SUB)
    if a['band']:
        bh = p.para_h(f"<b>{esc(a['band'])}</b>", tw - 40, 9.5)
        c.setFillColor(HexColor(ORANGE))
        c.roundRect(tx + 14, ty + 30, tw - 28, bh + 10, 6, stroke=0, fill=1)
        p.para(f"<b>{esc(a['band'])}</b>", tx + 20, ty + 35 + bh, tw - 40, 9.5, NAVY)
    if a['show_class']:
        p.txt(f"Class average {a['class_total']:.0f}  ·  {a['n_students']} students", tx + 14, ty + 14, 7.5, HEAD_SUB)
    cw, ch = (W - 2 * MG - tw - 12 - 10) / 2, (th - 10) / 2
    for i, sec in enumerate([s for s, _ in sections] + ['Writing']):
        x = tx + tw + 12 + (i % 2) * (cw + 10)
        yy = ty + th - ch - (i // 2) * (ch + 10)
        p.box(x, yy, cw, ch)
        c.setFillColor(HexColor(SEC_COL[sec]))
        c.rect(x, yy + 8, 3, ch - 16, stroke=0, fill=1)
        p.txt(sec.upper(), x + 12, yy + ch - 16, 7, SEC_TXT[sec], BOLD)
        val = a['scores'][sec]
        p.txt(f'{val:.0f}', x + 12, yy + ch - 42, 21, INK, BOLD)
        p.txt('/100', x + 14 + c.stringWidth(f'{val:.0f}', BOLD, 21), yy + ch - 42, 9, MUTED)
        if sec != 'Writing':
            k = a['counts'][sec]
            p.txt(f"{k['right']} of 35 correct", x + cw - 12, yy + ch - 30, 8, INK, BOLD, 'r')
            p.txt(f"answered {k['answered']} of 35", x + cw - 12, yy + ch - 41, 7.5, MUTED, align='r')
        if a['show_class'] and a['class_avg'].get(sec) is not None:
            p.txt(f"Class average {a['class_avg'][sec]:.0f}", x + 12, yy + 19, 7, MUTED)
            mx = x + 12 + (cw - 24) * a['class_avg'][sec] / 100
            p.bar(x + 12, yy + 8, cw - 24, 5, val / 100, SEC_COL[sec])
            c.setStrokeColor(HexColor(INK))
            c.setLineWidth(1)
            c.line(mx, yy + 5, mx, yy + 16)
        else:
            p.bar(x + 12, yy + 8, cw - 24, 5, val / 100, SEC_COL[sec])

    y = ty - 30
    if a['show_cutoffs']:
        y = p.h2('How close is this to the school cut-offs?', y)
        _cutoffs.draw(c, MG, y + 4, W - 2 * MG, a, cutoffs, FONT, BOLD)
        ly = y - _cutoffs.chart_height() - 2
        for lab, schools in _cutoffs.legend_rows(cutoffs):
            p.txt(lab, MG, ly, 8, INK, BOLD)
            p.txt(schools, MG + 44, ly, 8, MUTED)
            ly -= 11.5
        ly -= 6
        sent = cutoff_sentence(a, inp.get('schools') or [])
        sh = p.para_h(sent, W - 2 * MG - 20, 8.5) + 12
        p.box(MG, ly - sh, W - 2 * MG, sh, BG, BG)
        p.para(sent, MG + 10, ly - 6, W - 2 * MG - 20, 8.5)
        y = ly - sh - 22
    y = p.h2('Every answer, question by question', y,
             'Green = correct, red = wrong, white = left blank. The shaded band marks the last 8 questions of each section.')
    strip_h = 118 if not a['show_cutoffs'] else 96
    c.drawImage(chart_strips(a, sections), MG, y - strip_h - 4, W - 2 * MG, strip_h, preserveAspectRatio=True,
                anchor='c', mask='auto')
    yy = y - strip_h - 20
    for i, (sec, short) in enumerate(sections):
        k = a['counts'][sec]
        xx = MG + i * (W - 2 * MG) / 3
        p.txt(f'{short}:', xx, yy, 8.5, SEC_TXT[sec], BOLD)
        p.txt(f"{k['right']} correct · {k['wrong']} wrong · {k['blank']} blank",
              xx + c.stringWidth(f'{short}: ', BOLD, 8.5), yy, 8.5, MUTED)
    yy -= 22
    hw = writing_card(p, a, MG, yy, W - 2 * MG, room=yy - 34)
    if hw:
        yy -= hw + 16
    if yy - 70 > 40:
        body = ('<b>Page 1</b> shows the scores and every answer. <b>Page 2</b> shows where questions were missed in '
                'each subject. <b>Page 3</b> goes skill by skill, with what each skill means. <b>Page 4</b> is the '
                'plan for the next mock, and <b>page 5</b> has a free tips booklet.')
        bh = p.para_h(body, W - 2 * MG - 24, 8.5) + 30
        p.box(MG, yy - bh, W - 2 * MG, bh, BG, BG)
        p.txt('How to read this report', MG + 12, yy - 16, 9.5, NAVY, BOLD)
        p.para(body, MG + 12, yy - 22, W - 2 * MG - 24, 8.5)
    c.showPage()


def subject_chart(p, a, sec, x, top, w):
    """One subject's skills: questions missed out of asked, a bar in the subject's colour."""
    c = p.c
    data = sorted([s for s in a['skills'] if s['section'] == sec], key=lambda s: (-s['lost'], -s['n'], s['name']))
    h = 34 + 27 * len(data) + 6
    p.box(x, top - h, w, h)
    c.setFillColor(HexColor(SEC_COL[sec]))
    c.roundRect(x, top - 6, w, 6, 3, stroke=0, fill=1)
    c.rect(x, top - 6, w, 3, stroke=0, fill=1)
    p.txt(sec, x + 10, top - 22, 9.5, SEC_TXT[sec], BOLD)
    focus = {(f['section'], f['name']) for f in a['focus']}
    yy = top - 42
    for s in data:
        nm, bold = s['name'], (s['section'], s['name']) in focus
        font = BOLD if bold else FONT
        while c.stringWidth(nm, font, 8.5) > w - 70:
            nm = nm[:-2]
        p.txt(nm + ('…' if nm != s['name'] else ''), x + 10, yy, 8.5, INK, font)
        p.txt(f"{s['lost']} of {s['n']}", x + w - 10, yy, 8.5, INK if s['lost'] else MUTED, BOLD, 'r')
        p.bar(x + 10, yy - 10, w - 20, 5, s['lost'] / s['n'] if s['n'] else 0, SEC_COL[sec])
        yy -= 27
    return h


def page_two(p, a, inp):
    c, W, MG = p.c, p.W, p.MG
    sections = inp['sections']
    draw_header(p, 2, a, inp)
    y = p.H - 98
    lost_total = sum(s['lost'] for s in a['skills'])
    f_lost = sum(f['lost'] for f in a['focus'])
    share = f" ({100 * f_lost / lost_total:.0f}%)" if lost_total else ''
    y = p.h2('Where were questions missed?', y,
             f"Each bar shows how many of a skill's questions were wrong or left blank (\"3 of 12\" = 3 missed out of 12 asked). "
             f"<b>{lost_total} questions</b> were missed in total; the three focus skills, in bold, account for "
             f"<b>{f_lost}</b>{share}.")
    colw = (W - 2 * MG - 20) / 3
    hs = [subject_chart(p, a, sec, MG + i * (colw + 10), y - 6, colw) for i, (sec, _) in enumerate(sections)]
    y = y - 6 - max(hs) - 30

    sub = f"% correct by difficulty. Coloured = {esc(a['first'])}" + (', grey = class average.' if a['show_class'] else '.')
    y2 = p.h2('Easy, medium and hard questions', y, sub, w=250)
    c.drawImage(chart_difficulty(a, sections), MG, y2 - 150, 250, 146, preserveAspectRatio=True, anchor='nw', mask='auto')
    x2 = MG + 276
    small = [t for t in a['topics'] if t['n'] < MIN_Q]
    ty_ = p.h2('By topic', y, x=x2) - 8
    shown = 0
    big = [t for t in a['topics'] if t['n'] >= MIN_Q]
    for sec, _ in sections:
        for t in sorted([t for t in big if t['section'] == sec], key=lambda t: -t['n']):
            if ty_ < 50:
                break
            shown += 1
            lab, col = level(t['pct'], t['n'])
            c.setFillColor(HexColor(SEC_COL[sec]))
            c.circle(x2 + 3, ty_ + 3, 2.6, stroke=0, fill=1)
            p.txt(t['name'], x2 + 11, ty_, 8.5)
            p.txt(f"{t['right']}/{t['n']}", W - MG - 72, ty_, 8.5, INK, BOLD, 'r')
            p.txt(lab, W - MG, ty_, 8, col if col != GREY else MUTED, align='r')
            ty_ -= 13
        ty_ -= 4
    c.showPage()


def page_three(p, a, inp):
    """Skill by skill, with a plain description of every skill for parents."""
    c, W, MG = p.c, p.W, p.MG
    sections, desc = inp['sections'], inp.get('descriptions') or {}
    draw_header(p, 3, a, inp)
    y = p.H - 98
    y = p.h2('Skill by skill', y,
             f'% correct in each skill. <b>Strong</b> {STRONG_FROM}%+ · <b>Developing</b> {DEVELOPING_FROM}–{STRONG_FROM - 1}% · '
             f'<b>Needs focus</b> under {DEVELOPING_FROM}% · a skill with fewer than {MIN_Q} questions is not judged yet.')
    y -= 6
    cellw = (W - 2 * MG - 30) / 2
    for sec, _ in sections:
        skills = sorted([s for s in a['skills'] if s['section'] == sec], key=lambda s: (s['n'] < MIN_Q, -s['pct']))
        cells = []
        for s in skills:
            d = desc.get((sec, s['name']), '')
            cells.append((s, d, p.para_h(esc(d), cellw - 10, 7.8, 9.4) if d else 0))
        rows_h = [max(24 + dh for _, _, dh in cells[i:i + 2]) + 6 for i in range(0, len(cells), 2)]
        h = 28 + sum(rows_h) + 2
        p.box(MG, y - h, W - 2 * MG, h)
        c.setFillColor(HexColor(SEC_COL[sec]))
        c.roundRect(MG, y - 6, W - 2 * MG, 6, 3, stroke=0, fill=1)
        c.rect(MG, y - 6, W - 2 * MG, 3, stroke=0, fill=1)
        p.txt(sec, MG + 12, y - 21, 10.5, SEC_TXT[sec], BOLD)
        ry = y - 28
        for r_i, rh in enumerate(rows_h):
            for j, (s, d, dh) in enumerate(cells[2 * r_i:2 * r_i + 2]):
                x = MG + 12 + j * (cellw + 6)
                lab, col = level(s['pct'], s['n'])
                p.txt(s['name'], x, ry - 10, 9, INK, BOLD)
                p.txt(f"{s['right']}/{s['n']}", x + cellw - 10, ry - 10, 9, INK, BOLD, 'r')
                if d:
                    p.para(esc(d), x, ry - 13, cellw - 10, 7.8, MUTED, 9.4)
                p.bar(x, ry - 20 - dh, cellw - 72, 5, s['pct'] / 100, col)
                p.txt(lab, x + cellw - 10, ry - 20 - dh, 7.5, col if col != GREY else MUTED, BOLD, 'r')
            ry -= rh
        y -= h + 10
    c.showPage()


def page_four(p, a, inp):
    c, W, MG = p.c, p.W, p.MG
    sections, cutoffs, tips = inp['sections'], inp['cutoffs'], inp['tips']
    desc = inp.get('descriptions') or {}
    draw_header(p, 4, a, inp)
    y = p.H - 98
    y = p.h2(f"What {a['first']} should work on next", y)
    fy = y - 6
    if not a['focus']:
        p.para('No skill with enough questions had a question missed. Keep practising full timed papers.', MG, fy, W - 2 * MG)
        fy -= 24
    inner = W - 2 * MG - 64
    for i, f in enumerate(a['focus']):
        d = desc.get((f['section'], f['name']), '')
        tip = tips.get((f['section'], f['name']), 'Ask your tutor for practice questions on this skill.')
        dh = p.para_h(f'<i>{esc(d)}</i>', inner, 8.5) + 3 if d else 0
        th = p.para_h('<b>How to practise:</b> ' + esc(tip), inner, 8.5)
        fh = 46 + dh + th
        fy -= fh
        p.box(MG, fy, W - 2 * MG, fh)
        c.setFillColor(HexColor(ORANGE_SOFT))
        c.circle(MG + 24, fy + fh - 22, 12, stroke=0, fill=1)
        p.txt(str(i + 1), MG + 24, fy + fh - 26.5, 12, '#B85F12', BOLD, 'c')
        p.txt(f['name'], MG + 48, fy + fh - 20, 11.5, INK, BOLD)
        p.pill(f['section'], MG + 56 + c.stringWidth(f['name'], BOLD, 11.5), fy + fh - 21, SEC_COL[f['section']], 7)
        p.txt(f"{f['lost']} questions missed  ·  {f['right']} of {f['n']} correct  ·  to review: "
              + ', '.join(f'Q{q}' for q in f['lost_q']), MG + 48, fy + fh - 34, 8, MUTED)
        ty = fy + fh - 40
        if d:
            ty -= p.para(f'<i>{esc(d)}</i>', MG + 48, ty, inner, 8.5, MUTED) + 3
        p.para('<b>How to practise:</b> ' + esc(tip), MG + 48, ty, inner, 8.5)
        fy -= 8

    # This week's plan
    y = fy - 12
    if a['plan']:
        items = [(f'<b>{esc(t)}.</b> {esc(body)}') for t, body in a['plan']]
        hs = [p.para_h(s, W - 2 * MG - 56, 9) for s in items]
        ph = 34 + sum(hs) + 8 * len(hs) + 4
        p.box(MG, y - ph, W - 2 * MG, ph, NAVY_SOFT, NAVY_SOFT)
        p.txt("This week's plan", MG + 14, y - 20, 11.5, NAVY, BOLD)
        ty = y - 32
        for n, (s, h) in enumerate(zip(items, hs), 1):
            c.setFillColor(HexColor(NAVY))
            c.circle(MG + 24, ty - 6, 8, stroke=0, fill=1)
            p.txt(str(n), MG + 24, ty - 9, 9, '#FFFFFF', BOLD, 'c')
            p.para(s, MG + 40, ty, W - 2 * MG - 56, 9)
            ty -= h + 8
        y -= ph + 18

    half = (W - 2 * MG - 12) / 2
    p.h2('Strengths', y)
    yy = y - 14
    if not a['strengths']:
        p.txt(f'No skill reached {STRONG_FROM}% with enough questions yet.', MG, yy - 12, 8.5, MUTED)
        yy -= 28
    for s_ in a['strengths']:
        p.box(MG, yy - 22, half, 26, '#EAF6EF', '#EAF6EF')
        p.txt(s_['name'], MG + 10, yy - 12, 8.5, INK, BOLD)
        p.txt(f"{s_['right']}/{s_['n']}  ·  {s_['section'].split()[0]}", MG + half - 10, yy - 12, 8, GOOD, BOLD, 'r')
        yy -= 31
    wx = MG + half + 12
    p.h2('Watch-outs', y, x=wx)
    wy = y - 14
    if a['slips']:
        slip_txt = ', '.join(f"{q['section'].split()[0]} Q{q['question']}" for q in a['slips'])
        careless = (f"{len(a['slips'])} easy question{'s were' if len(a['slips']) != 1 else ' was'} missed: {slip_txt}. "
                    'Go through each one with your tutor to see what went wrong.')
    else:
        careless = 'No easy questions were missed.'
    if a['pacing']:
        pace_title = 'Possible pacing concern'
        pace = '; '.join(f"{sec.split()[0]}: {a['counts'][sec]['late_blank']} of the last 8 questions left blank"
                         for sec in a['pacing']) + '. Practise finishing every section within the time.'
    else:
        pace_title = 'Last 8 questions of each section'
        pace = '; '.join(f"{sec.split()[0]} {a['counts'][sec]['late_missed']} missed ({a['counts'][sec]['late_blank']} blank)"
                         for sec, _ in sections) + '.'
    for title, body in [('Potential careless errors – review required', careless), (pace_title, pace)]:
        bh = p.para_h(esc(body), half - 20, 8.2) + 30
        p.box(wx, wy - bh, half, bh, ORANGE_SOFT, ORANGE_SOFT)
        p.txt(title, wx + 10, wy - 14, 8.8, INK, BOLD)
        p.para(esc(body), wx + 10, wy - 20, half - 20, 8.2)
        wy -= bh + 8

    y = min(yy, wy) - 12
    gh = p.para_h(goal_text(a, cutoffs), W - 2 * MG - 28, 9) + 36
    if y - gh > 30:
        p.box(MG, y - gh, W - 2 * MG, gh, NAVY, NAVY)
        p.txt('Goal for the next mock', MG + 14, y - 18, 11, '#FFFFFF', BOLD)
        p.para(goal_text(a, cutoffs), MG + 14, y - 26, W - 2 * MG - 28, 9, '#FFFFFF')
    c.showPage()


# =====================================================================================
#  4. ENTRY POINTS
# =====================================================================================
def build_report(student_id, mock, responses_path, out_dir=None, banks_dir=None, config_dir=None, inp=None,
                 path=None, show_cutoffs=None):
    """Make one student's PDF and return its path. path: exact output file (else out_dir/<Name>_<Mock>_Report.pdf).
    show_cutoffs: None = rules.SHOW_CUTOFFS."""
    banks_dir = banks_dir or os.path.join(HERE, 'banks')
    config_dir = config_dir or os.path.join(HERE, 'config')
    inp = inp or load_inputs(mock, responses_path, banks_dir, config_dir)
    a = analyse(student_id, inp)
    a['show_cutoffs'] = SHOW_CUTOFFS if show_cutoffs is None else bool(show_cutoffs)
    if path is None:
        out_dir = out_dir or os.path.join(HERE, 'output')
        path = os.path.join(out_dir, f"{a['name'].replace(' ', '_')}_{mock.replace(' ', '')}_Report.pdf")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    p = Pdf(path, f"{a['name']} - {mock} report")
    page_one(p, a, inp)
    page_two(p, a, inp)
    page_three(p, a, inp)
    page_four(p, a, inp)
    try:
        from report_engine import simple_report
    except ImportError:
        import simple_report
    simple_report.page_four(p, a, inp, draw_header=draw_header, page=5)   # about the centre + free booklet
    p.c.save()
    return path


def build_all(mock, responses_path, **kw):
    """Make a PDF for every student who sat the mock (loads the CSVs once)."""
    inp = load_inputs(mock, responses_path, kw.get('banks_dir') or os.path.join(HERE, 'banks'),
                      kw.get('config_dir') or os.path.join(HERE, 'config'))
    return [build_report(sid, mock, responses_path, inp=inp, **kw) for sid in inp['students']]


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='Make MarkSense parent reports from CSV files.')
    ap.add_argument('--mock', required=True, help='e.g. "Mock 1" (must be in config/mocks.csv)')
    ap.add_argument('--responses', required=True, help='responses CSV from the OMR reader')
    ap.add_argument('--student', help='one student ID')
    ap.add_argument('--all', action='store_true', help='every student who sat the mock')
    ap.add_argument('--out', default=None, help='output folder (default: output/)')
    args = ap.parse_args()
    if args.all:
        for pth in build_all(args.mock, args.responses, out_dir=args.out):
            print('saved', pth)
    elif args.student:
        print('saved', build_report(args.student, args.mock, args.responses, out_dir=args.out))
    else:
        ap.error('give --student ID or --all')
