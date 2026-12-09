"""
MarkSense parent report generator (static, no AI, no API key).

Reads only CSV files:
  banks/    question_bank_READING.csv, question_bank_QR.csv, question_bank_AR.csv  (answer keys + tags)
  config/   mocks.csv, tips.csv, score_bands.csv, school_cutoffs.csv, centre.csv
  data/     a responses CSV (one row per student per question, from the OMR reader)
and writes one 3-page A4 PDF per student.

Command line:
  python3 generate_report.py --mock "Mock 1" --responses data/responses_mock1_SAMPLE.csv --student 120101
  python3 generate_report.py --mock "Mock 1" --responses data/responses_mock1_SAMPLE.csv --all

From Python (e.g. inside the FastAPI app):
  from generate_report import build_report
  pdf_path = build_report("120101", "Mock 1", "data/responses_mock1.csv")

Needs: pip install matplotlib reportlab

Changes made for MarkSense (the centre's WhatsApp answers override this template):
  - Writing is required: a report is never built without the Writing mark (no "Not marked yet",
    no total out of 300). The sample writing_note was removed from config/centre.csv.
  - Bands: three only (config/score_bands.csv): Excellent 235+, Good 210-234, Developing below 210,
    judged on the printed (rounded) total, rules.shown_total.
  - School cut-offs are hidden unless SHOW_CUTOFFS is on (rules.py, or show_cutoffs=True): the
    cut-off chart, the "marks short of the next line" sentence and the tier in the goal box.
  - The fixed rules (skill levels, timing, class size) live in rules.py so the web app shares them.
  - load_inputs() also takes the responses as a list of row dicts (no temp file needed), and
    build_report() takes path= for the output file.
"""
import argparse
import collections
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
    from report_engine.rules import (DEVELOPING_FROM, LATE_FROM, MAX_SKILL_BARS, MIN_CLASS, MIN_Q,
                                     QUESTIONS_PER_SECTION, SHOW_CUTOFFS, STRONG_FROM, level_name, shown_total)
except ImportError:  # run from this folder: python3 generate_report.py ...
    from rules import (DEVELOPING_FROM, LATE_FROM, MAX_SKILL_BARS, MIN_CLASS, MIN_Q,
                       QUESTIONS_PER_SECTION, SHOW_CUTOFFS, STRONG_FROM, level_name, shown_total)

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------- fixed settings (rules that may change live in rules.py) ----------------
SECTION_DEFS = [  # name exactly as printed, short label, bank file, column in mocks.csv
    ('Reading Comprehension', 'Reading', 'question_bank_READING.csv', 'reading_paper'),
    ('Quantitative Reasoning', 'Quantitative', 'question_bank_QR.csv', 'qr_paper'),
    ('Abstract Reasoning', 'Abstract', 'question_bank_AR.csv', 'ar_paper'),
]
SEC_COL = {'Reading Comprehension': '#3B6EA8', 'Quantitative Reasoning': '#2A9D8F',
           'Abstract Reasoning': '#E07A3F', 'Writing': '#8C6BB1'}
INK, MUTED, LINE, BG, NAVY = '#1E2433', '#6B7280', '#E3E6EC', '#F5F7FA', '#1F2F4F'
GOOD, MID, LOW, GREY = '#2E9E5B', '#D9962B', '#D9534F', '#B8BEC9'
LEVEL_COL = {'Few questions': GREY, 'Strong': GOOD, 'Developing': MID, 'Needs focus': LOW}


def read_csv(path):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def level(pct, n):
    name = level_name(pct, n)
    return name, LEVEL_COL[name]


# =====================================================================================
#  1. DATA: everything the report shows is calculated here, before any drawing
# =====================================================================================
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
                                                  'ans': {}, 'writing': None})
        if r['section'] == 'Writing':
            s['writing'] = float(r['response']) if str(r['response']).strip() else None
        else:
            s['ans'][r['question_id']] = (r['response'] or '').strip().upper()
    no_writing = [f"{s['name']} ({sid})" for sid, s in students.items() if s['writing'] is None]
    if no_writing:  # Writing is required: never a report out of 300
        raise ValueError(f'Writing mark missing for {len(no_writing)} student(s): {", ".join(no_writing)}')
    centre = {r['key']: r['value'] for r in read_csv(os.path.join(config_dir, 'centre.csv'))}
    return dict(
        mock=mock, mock_info=m, sections=sections, bank=bank, students=students, centre=centre,
        tips={(r['section'], r['skill']): r['tip'] for r in read_csv(os.path.join(config_dir, 'tips.csv'))},
        bands=sorted(read_csv(os.path.join(config_dir, 'score_bands.csv')), key=lambda r: -int(r['min_total'])),
        cutoffs=sorted(read_csv(os.path.join(config_dir, 'school_cutoffs.csv')), key=lambda r: -int(r['min_total'])),
    )


def mark_sheet(student, bank):
    """One row per question: the question's tags plus res = right / wrong / blank."""
    out = []
    for qid, q in bank.items():
        a = student['ans'].get(qid, '')
        res = 'blank' if a == '' else ('right' if a == q['answer'] else 'wrong')
        out.append(dict(q, given=a, res=res))
    return out


def section_scores(rows, sections, writing):
    sc = {}
    for sec, _ in sections:
        s_rows = [x for x in rows if x['section'] == sec]
        sc[sec] = 100 * sum(x['res'] == 'right' for x in s_rows) / len(s_rows)
    sc['Writing'] = writing
    return sc


def group(rows, key):
    """Group result rows by (section, tag) and count right / lost."""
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
        d['lost'] = d['n'] - d['right']
    return list(g.values())


def analyse(student_id, inp):
    """Return a plain dict with every figure the report needs (handy for an API or a web page too)."""
    bank, sections, students = inp['bank'], inp['sections'], inp['students']
    if student_id not in students:
        raise ValueError(f'Student {student_id} has no answers for {inp["mock"]}')
    me = students[student_id]
    rows = mark_sheet(me, bank)
    if me['writing'] is None:
        raise ValueError(f'{me["name"]} ({student_id}) has no Writing mark: a report needs it')
    scores = section_scores(rows, sections, me['writing'])
    total = sum(scores.values())
    max_total = 100 * (len(sections) + 1)

    everyone = {sid: mark_sheet(s, bank) for sid, s in students.items()}
    show_class = len(students) >= MIN_CLASS
    class_avg, class_total = {}, None
    if show_class:
        all_scores = [section_scores(everyone[sid], sections, s['writing']) for sid, s in students.items()]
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

    difficulty = {}
    for sec, _ in sections:
        for d in '123':
            mine = [x for x in rows if x['section'] == sec and x['difficulty'] == d]
            allr = [x for sid in everyone for x in everyone[sid] if x['section'] == sec and x['difficulty'] == d]
            difficulty[(sec, d)] = (100 * sum(x['res'] == 'right' for x in mine) / max(1, len(mine)),
                                    100 * sum(x['res'] == 'right' for x in allr) / max(1, len(allr)))

    gain = sum(round(f['lost'] / 2) for f in focus)
    gain_pts = gain / QUESTIONS_PER_SECTION * 100
    return dict(student_id=student_id, name=me['name'], first=me['name'].split()[0], year=me['year'],
                rows=rows, scores=scores, total=total, max_total=max_total,
                band=band, show_class=show_class, class_avg=class_avg, class_total=class_total,
                n_students=len(students), skills=skills, topics=topics, focus=focus, strengths=strengths,
                slips=slips, late=late, difficulty=difficulty, gain=gain, gain_pts=gain_pts,
                projected=total + gain_pts)


# =====================================================================================
#  2. CHARTS (matplotlib -> PNG in memory)
# =====================================================================================
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 8, 'axes.edgecolor': LINE,
                     'axes.labelcolor': MUTED, 'xtick.color': MUTED, 'ytick.color': INK})


def _img(fig):
    b = io.BytesIO()
    fig.savefig(b, format='png', dpi=220, bbox_inches='tight', pad_inches=0.02, transparent=True)
    plt.close(fig)
    b.seek(0)
    return ImageReader(b)


def chart_cutoffs(a, cutoffs):
    fig, ax = plt.subplots(figsize=(7.4, 1.5))
    lo, hi = 150, 400
    edges = [int(ct['min_total']) for ct in cutoffs]
    shades = ['#1F2F4F', '#3E5A86', '#7C95BC', '#BCCBE0', '#D9E2EF', '#E6ECF4']
    tops = [hi] + edges[:-1]
    for ct, top, col in zip(cutoffs, tops, shades):
        b0 = int(ct['min_total'])
        ax.add_patch(Rectangle((b0, 0), top - b0, 1, color=col, lw=0))
        ax.text((b0 + top) / 2, 0.5, f"{ct['min_total']}+", ha='center', va='center',
                color='white' if col in shades[:2] else INK, fontsize=8, fontweight='bold')
    ax.add_patch(Rectangle((lo, 0), edges[-1] - lo, 1, color='#EEF1F5', lw=0))
    ax.text((lo + edges[-1]) / 2, 0.5, 'below the cut-offs', ha='center', va='center', color=MUTED, fontsize=7.5)
    t = min(max(a['total'], lo), hi)
    ax.plot([t, t], [-0.15, 1.15], color='#E4572E', lw=2.4)
    ax.text(t, 1.55, f"{a['first']}: {a['total']:.0f}", ha='center', va='center', color='#E4572E', fontsize=8.5, fontweight='bold')
    if a['class_total'] is not None:
        ct_ = min(max(a['class_total'], lo), hi)
        ax.plot([ct_, ct_], [-0.15, 1.15], color=MUTED, lw=1.3, ls='--')
        ax.text(ct_, -0.55, f"Class average: {a['class_total']:.0f}", ha='center', va='center', color=MUTED, fontsize=8)
    ax.set_xlim(lo, hi)
    ax.set_ylim(-0.9, 1.9)
    ax.set_yticks([])
    ax.set_xticks(range(150, 401, 50))
    ax.tick_params(axis='x', length=0, labelsize=7)
    for sp in ax.spines.values():
        sp.set_visible(False)
    return _img(fig)


def chart_strips(a, sections):
    fig, ax = plt.subplots(figsize=(7.4, 1.9))
    cmap = {'right': GOOD, 'wrong': LOW, 'blank': '#FFFFFF'}
    for i, (sec, short) in enumerate(sections):
        y = len(sections) - 1 - i
        for x in a['rows']:
            if x['section'] != sec:
                continue
            q = int(x['question'])
            ax.add_patch(Rectangle((q - 0.45, y - 0.36), 0.9, 0.72, facecolor=cmap[x['res']],
                                   edgecolor=GREY if x['res'] == 'blank' else 'none', lw=0.8))
        ax.text(-0.2, y, short, ha='right', va='center', fontsize=8, color=INK, fontweight='bold')
    ax.axvspan(LATE_FROM - 0.6, QUESTIONS_PER_SECTION + 0.6, color='#FFF1CC', zorder=-1)
    ax.text((LATE_FROM + QUESTIONS_PER_SECTION) / 2, len(sections) - 0.28, 'last 8 questions',
            ha='center', fontsize=7, color=MUTED)
    ax.set_xlim(-6.5, QUESTIONS_PER_SECTION + 1)
    ax.set_ylim(-0.6, len(sections))
    ax.set_yticks([])
    ax.set_xticks([1, 5, 10, 15, 20, 25, 30, 35])
    ax.tick_params(axis='x', length=0, labelsize=7)
    for sp in ax.spines.values():
        sp.set_visible(False)
    return _img(fig)


def chart_lost(a):
    data = sorted([s for s in a['skills'] if s['lost'] > 0], key=lambda s: (-s['lost'], s['n']))[:MAX_SKILL_BARS]
    data = data[::-1]   # biggest at the top
    if not data:
        return None, 0
    fig, ax = plt.subplots(figsize=(4.3, 0.24 * len(data) + 0.3))
    top = {(f['section'], f['name']) for f in a['focus']}
    ys = list(range(len(data)))
    ax.barh(ys, [s['lost'] for s in data], color=[SEC_COL[s['section']] for s in data], height=0.62)
    for y, s in zip(ys, data):
        ax.text(s['lost'] + 0.08, y, f"{s['lost']} of {s['n']}", va='center', fontsize=7, color=MUTED)
    ax.set_yticks(ys)
    ax.set_yticklabels([s['name'] for s in data], fontsize=7.5)
    for lab, s in zip(ax.get_yticklabels(), data):
        if (s['section'], s['name']) in top:
            lab.set_fontweight('bold')
    ax.set_xlim(0, max(s['lost'] for s in data) + 1.3)
    ax.xaxis.set_visible(False)
    for k in ['top', 'right', 'bottom']:
        ax.spines[k].set_visible(False)
    return _img(fig), len(data)


def chart_difficulty(a, sections):
    fig, axs = plt.subplots(1, len(sections), figsize=(3.3, 1.5), sharey=True)
    for ax, (sec, short) in zip(axs, sections):
        mine = [a['difficulty'][(sec, d)][0] for d in '123']
        cls = [a['difficulty'][(sec, d)][1] for d in '123']
        xs = range(3)
        ax.bar([i - 0.19 for i in xs], mine, width=0.38, color=SEC_COL[sec])
        if a['show_class']:
            ax.bar([i + 0.19 for i in xs], cls, width=0.38, color=GREY)
        ax.set_xticks(list(xs))
        ax.set_xticklabels(['Easy', 'Med', 'Hard'], fontsize=6.5)
        ax.set_title(short, fontsize=7.5, color=INK, pad=3)
        ax.set_ylim(0, 105)
        ax.tick_params(axis='y', labelsize=6.5, length=0)
        ax.tick_params(axis='x', length=0)
        for k in ['top', 'right']:
            ax.spines[k].set_visible(False)
    axs[0].set_yticks([0, 50, 100])
    axs[0].set_yticklabels(['0%', '50%', '100%'])
    return _img(fig)


# =====================================================================================
#  3. PDF LAYOUT (reportlab, 3 A4 pages)
# =====================================================================================
class Pdf:
    W, H = A4
    MG = 34

    def __init__(self, path, title):
        self.c = canvas.Canvas(path, pagesize=A4)
        self.c.setTitle(title)

    def txt(self, s, x, y, size=9, col=INK, font='Helvetica', align='l'):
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
        c.setFont('Helvetica-Bold', size)
        w = c.stringWidth(s, 'Helvetica-Bold', size) + 10
        c.setFillColor(HexColor(fill or col))
        c.roundRect(x, y - 3, w, size + 6, (size + 6) / 2, stroke=0, fill=1)
        c.setFillColor(white if fill is None else HexColor(col))
        c.drawString(x + 5, y, s)
        return w

    def para(self, s, x, y, w, size=8.5, col=INK, lead=None):
        p = Paragraph(s, ParagraphStyle('p', fontName='Helvetica', fontSize=size, leading=lead or size * 1.35,
                                        textColor=HexColor(col)))
        _, h = p.wrap(w, 500)
        p.drawOn(self.c, x, y - h)
        return h

    def bar(self, x, y, w, h, frac, col):
        c = self.c
        c.setFillColor(HexColor('#EDF0F4'))
        c.roundRect(x, y, w, h, h / 2, stroke=0, fill=1)
        if frac > 0:
            c.setFillColor(HexColor(col))
            c.roundRect(x, y, max(h, w * frac), h, h / 2, stroke=0, fill=1)

    def h2(self, s, y, sub=None, x=None):
        x = self.MG if x is None else x
        self.txt(s, x, y, 12.5, font='Helvetica-Bold')
        if sub:
            self.txt(sub, x, y - 13, 8, MUTED)


def cutoff_sentence(a, cutoffs):
    """Page 1, under the cut-off chart (only printed when cut-offs are shown)."""
    reached = [ct for ct in cutoffs if a['total'] >= int(ct['min_total'])]
    nxt = [ct for ct in cutoffs if a['total'] < int(ct['min_total'])]
    msg = f"<b>{a['first']} scored {a['total']:.0f}</b>"
    if reached:
        msg += f", above the {reached[0]['min_total']}+ line"
    if nxt:
        msg += (f", and is <b>{int(nxt[-1]['min_total']) - a['total']:.0f} marks</b> short of the {nxt[-1]['min_total']}+ "
                f"line ({nxt[-1]['schools'].split(',')[0]} and others).")
    else:
        msg += '.'
    return msg


def goal_text(a, cutoffs):
    """Page 3 goal box. Names a cut-off tier only when cut-offs are shown."""
    goal = (f"Winning back half of the marks lost in the three focus skills means <b>{a['gain']} more correct answers</b>, "
            f"worth about <b>{a['gain_pts']:.0f} points</b>. That would lift the total from {a['total']:.0f} to about "
            f"<b>{a['projected']:.0f}</b>")
    nxt_line = next((ct for ct in reversed(cutoffs) if int(ct['min_total']) > a['total']), None)
    if a['show_cutoffs'] and nxt_line and a['projected'] >= int(nxt_line['min_total']):
        goal += f", past the {nxt_line['min_total']}+ line"
    return goal + '. Each correct answer is worth 100 ÷ 35 = about 2.9 points.'


def draw_header(p, page, a, inp):
    c, W, H, MG = p.c, p.W, p.H, p.MG
    centre, mi = inp['centre'], inp['mock_info']
    c.setFillColor(HexColor(NAVY))
    c.rect(0, H - 62, W, 62, stroke=0, fill=1)
    logo = os.path.join(HERE, centre.get('logo', ''))
    if centre.get('logo') and os.path.exists(logo):
        c.setFillColor(white)
        c.roundRect(MG - 4, H - 54, 96, 46, 5, stroke=0, fill=1)
        c.drawImage(logo, MG, H - 50, 88, 38, preserveAspectRatio=True, mask='auto')
        tx = MG + 106
    else:
        tx = MG
    p.txt(f"{centre.get('report_title', 'Selective Entrance')} {inp['mock']}  ·  Student Report", tx, H - 28, 13,
          '#FFFFFF', 'Helvetica-Bold')
    p.txt(f"{centre.get('test_name', 'Practice test')}  ·  {mi['date']}", tx, H - 43, 8.5, '#C9D3E6')
    p.txt(a['name'], W - MG, H - 28, 12, '#FFFFFF', 'Helvetica-Bold', 'r')
    p.txt(f"{a['year']}  ·  Student ID {a['student_id']}", W - MG, H - 43, 8.5, '#C9D3E6', align='r')
    p.txt(f'Page {page} of 3', W - MG, 18, 7.5, MUTED, align='r')
    p.txt('Marked from the answer sheet against the tagged answer keys. Section score = correct answers ÷ 35 × 100. '
          'No negative marking.', MG, 18, 7, MUTED)


def page_one(p, a, inp):
    c, W, MG = p.c, p.W, p.MG
    sections, cutoffs = inp['sections'], inp['cutoffs']
    draw_header(p, 1, a, inp)
    y = p.H - 92
    p.h2('Results at a glance', y)
    tx, tw, th = MG, 170, 132
    ty = y - 150
    p.box(tx, ty, tw, th, NAVY, NAVY)
    p.txt('TOTAL SCORE', tx + 14, ty + th - 22, 8, '#C9D3E6', 'Helvetica-Bold')
    p.txt(f"{a['total']:.0f}", tx + 14, ty + th - 70, 44, '#FFFFFF', 'Helvetica-Bold')
    p.txt(f"/ {a['max_total']}", tx + 18 + c.stringWidth(f"{a['total']:.0f}", 'Helvetica-Bold', 44), ty + th - 70, 13, '#C9D3E6')
    if a['band']:
        p.pill(a['band'].upper(), tx + 14, ty + 36, NAVY, 8, '#FFFFFF')
    if a['show_class']:
        p.txt(f"Class average {a['class_total']:.0f}  ·  {a['n_students']} students", tx + 14, ty + 16, 7.5, '#C9D3E6')
    cw, ch = (W - 2 * MG - tw - 12 - 10) / 2, 61
    for i, sec in enumerate([s for s, _ in sections] + ['Writing']):
        x = tx + tw + 12 + (i % 2) * (cw + 10)
        yy = ty + th - ch - (i // 2) * (ch + 10)
        p.box(x, yy, cw, ch)
        c.setFillColor(HexColor(SEC_COL[sec]))
        c.rect(x, yy + 8, 3, ch - 16, stroke=0, fill=1)
        p.txt(sec.upper(), x + 12, yy + ch - 16, 7, MUTED, 'Helvetica-Bold')
        val = a['scores'][sec]
        p.txt(f'{val:.0f}', x + 12, yy + ch - 41, 20, INK, 'Helvetica-Bold')
        p.txt('/100', x + 14 + c.stringWidth(f'{val:.0f}', 'Helvetica-Bold', 20), yy + ch - 41, 9, MUTED)
        if sec != 'Writing':
            n = sum(q['res'] == 'right' for q in a['rows'] if q['section'] == sec)
            p.txt(f'{n} of 35 correct', x + cw - 12, yy + ch - 30, 8, INK, 'Helvetica-Bold', 'r')
        p.bar(x + 12, yy + 9, cw - 24, 5, val / 100, SEC_COL[sec])
        if a['show_class'] and a['class_avg'].get(sec) is not None:
            p.txt(f"Class average {a['class_avg'][sec]:.0f}", x + cw - 12, yy + ch - 42, 7.5, MUTED, align='r')
            c.setStrokeColor(HexColor(INK))
            c.setLineWidth(1)
            mx = x + 12 + (cw - 24) * a['class_avg'][sec] / 100
            c.line(mx, yy + 6, mx, yy + 17)

    y = ty - 30
    if a['show_cutoffs']:
        p.h2('How close is this to the school cut-offs?', y,
             'Total out of 400 against the cut-offs set by the centre.')
        c.drawImage(chart_cutoffs(a, cutoffs), MG, y - 126, W - 2 * MG, 102, preserveAspectRatio=True, anchor='c', mask='auto')
        ly = y - 142
        for i, ct in enumerate(cutoffs):
            xx = MG + (i % 2) * ((W - 2 * MG) / 2)
            yy = ly - (i // 2) * 13
            p.txt(f"{ct['min_total']}+", xx, yy, 7.5, INK, 'Helvetica-Bold')
            p.txt(ct['schools'], xx + 28, yy, 7.5, MUTED)
        ly -= 13 * ((len(cutoffs) - 1) // 2)
        p.box(MG, ly - 50, W - 2 * MG, 26, BG, BG)
        p.para(cutoff_sentence(a, cutoffs), MG + 10, ly - 31, W - 2 * MG - 20, 8.5)
        y = ly - 76
    p.h2('Every answer, question by question', y,
         'Green = correct, red = wrong, white = left blank. The shaded band marks the last 8 questions, where timing problems show.')
    c.drawImage(chart_strips(a, sections), MG, y - 162, W - 2 * MG, 136, preserveAspectRatio=True, anchor='c', mask='auto')
    yy = y - 180
    for i, (sec, short) in enumerate(sections):
        rows = [q for q in a['rows'] if q['section'] == sec]
        r_, w_, b_ = (sum(q['res'] == k for q in rows) for k in ('right', 'wrong', 'blank'))
        xx = MG + i * (W - 2 * MG) / 3
        p.txt(f'{short}:', xx, yy, 8, INK, 'Helvetica-Bold')
        p.txt(f'{r_} correct · {w_} wrong · {b_} blank', xx + c.stringWidth(f'{short}: ', 'Helvetica-Bold', 8), yy, 8, MUTED)
    if yy - 66 > 50:
        p.box(MG, max(44, yy - 112), W - 2 * MG, min(yy - 66, 88), BG, BG)   # sized to its text, not the page
        p.txt('How to read this report', MG + 12, yy - 40, 9.5, font='Helvetica-Bold')
        p.para('<b>Page 1</b> shows the scores'
               + (' and how close the total is to the school cut-offs' if a['show_cutoffs'] else
                  ' for each section and every answer, question by question') + '.<br/>'
               '<b>Page 2</b> breaks every section into skills and topics, and shows which skills cost the most marks.<br/>'
               '<b>Page 3</b> picks the three skills to work on before the next mock, with a practice tip for each, '
               'plus any careless slips and timing problems.', MG + 12, yy - 48, W - 2 * MG - 24, 8.5)
    c.showPage()


def page_two(p, a, inp):
    c, W, MG = p.c, p.W, p.MG
    sections = inp['sections']
    draw_header(p, 2, a, inp)
    y = p.H - 92
    p.h2('Which skills cost the most marks?', y,
         f'The {MAX_SKILL_BARS} skills that lost the most marks across the three multiple-choice sections. '
         'The three focus skills are in bold.')
    im, n = chart_lost(a)
    ch_h = 14.5 * n + 12 if n else 40
    if im:
        c.drawImage(im, MG, y - 24 - ch_h, 300, ch_h, preserveAspectRatio=True, anchor='nw', mask='auto')
    lx = MG + 316
    for i, (sec, short) in enumerate(sections):
        c.setFillColor(HexColor(SEC_COL[sec]))
        c.rect(lx, y - 36 - i * 14, 8, 8, stroke=0, fill=1)
        p.txt(short, lx + 13, y - 35 - i * 14, 8)
    lost_total = sum(s['lost'] for s in a['skills'])
    f_lost = sum(f['lost'] for f in a['focus'])
    bh = max(ch_h - 50, 150)
    p.box(lx, y - 74 - bh, W - MG - lx, bh, BG, BG)
    share = f" ({100 * f_lost / lost_total:.0f}%)" if lost_total else ''
    p.para(f"<b>{lost_total} marks</b> were lost across the three sections. The three focus skills account for "
           f"<b>{f_lost}</b> of them{share}.<br/><br/>"
           "Each question is tagged with one skill. A bar shows how many questions in that skill were wrong or blank, "
           "out of how many were asked.<br/><br/>"
           f"A skill is only called a strength or a weakness once it has at least {MIN_Q} questions in the mock. "
           "Smaller skills are added up across mocks.", lx + 10, y - 82, W - MG - lx - 20, 8)

    y = y - 24 - max(ch_h, bh + 50) - 22
    p.h2('Skill by skill', y, f'% correct in each skill.  Strong: {STRONG_FROM}%+   '
                              f'Developing: {DEVELOPING_FROM}-{STRONG_FROM - 1}%   Needs focus: under {DEVELOPING_FROM}%')
    colw = (W - 2 * MG - 20) / 3
    top = y - 22
    per = {sec: sorted([s for s in a['skills'] if s['section'] == sec], key=lambda s: (s['n'] < MIN_Q, -s['pct']))
           for sec, _ in sections}
    hmax = 22 + 27 * max(len(v) for v in per.values())
    for i, (sec, short) in enumerate(sections):
        x = MG + i * (colw + 10)
        p.box(x, top - hmax, colw, hmax)
        p.txt(sec.upper(), x + 10, top - 14, 7, SEC_COL[sec], 'Helvetica-Bold')
        ry = top - 31
        for s in per[sec]:
            lab, col = level(s['pct'], s['n'])
            nm = s['name']
            while c.stringWidth(nm, 'Helvetica', 7.5) > colw - 56:
                nm = nm[:-2]
            p.txt(nm + ('…' if nm != s['name'] else ''), x + 10, ry, 7.5)
            p.txt(f"{s['right']}/{s['n']}", x + colw - 10, ry, 7.5, col if col != GREY else MUTED, 'Helvetica-Bold', 'r')
            p.bar(x + 10, ry - 9, colw - 20, 4, s['pct'] / 100, col)
            p.txt(lab, x + 10, ry - 17, 6.3, col if col != GREY else MUTED)
            ry -= 27

    y = top - hmax - 22
    sub = f"% correct by difficulty. Coloured = {a['first']}" + (', grey = class.' if a['show_class'] else '.')
    p.h2('Easy, medium and hard questions', y, sub)
    c.drawImage(chart_difficulty(a, sections), MG, y - 150, 245, 128, preserveAspectRatio=True, anchor='nw', mask='auto')
    x2 = MG + 268
    small = [t for t in a['topics'] if t['n'] < MIN_Q]
    p.h2('By topic', y, f'Topics with {MIN_Q}+ questions. {len(small)} smaller topics are added up across mocks.', x=x2)
    ty_ = y - 30
    shown = 0
    big = [t for t in a['topics'] if t['n'] >= MIN_Q]
    for sec, _ in sections:
        for t in sorted([t for t in big if t['section'] == sec], key=lambda t: -t['n']):
            if ty_ < 52:
                break
            shown += 1
            lab, col = level(t['pct'], t['n'])
            c.setFillColor(HexColor(SEC_COL[sec]))
            c.circle(x2 + 2, ty_ + 2.5, 2, stroke=0, fill=1)
            p.txt(t['name'], x2 + 9, ty_, 7.5)
            p.txt(f"{t['right']}/{t['n']}", W - MG - 60, ty_, 7.5, col, 'Helvetica-Bold', 'r')
            p.txt(lab, W - MG, ty_, 6.5, col, align='r')
            ty_ -= 10
        ty_ -= 3
    if shown < len(big):
        p.txt(f'+ {len(big) - shown} more topics not shown', x2 + 9, 42, 7, MUTED)
    c.showPage()


def page_three(p, a, inp):
    c, W, MG = p.c, p.W, p.MG
    sections, cutoffs, tips = inp['sections'], inp['cutoffs'], inp['tips']
    draw_header(p, 3, a, inp)
    y = p.H - 92
    p.h2(f"What {a['first']} should work on next", y,
         f'The three skills that cost the most marks (skills with at least {MIN_Q} questions), and how to practise them.')
    fy = y - 26
    if not a['focus']:
        p.para('No skill with enough questions lost any marks. Keep practising full timed papers.', MG, fy, W - 2 * MG)
        fy -= 30
    for i, f in enumerate(a['focus']):
        fh = 80
        fy -= fh
        p.box(MG, fy, W - 2 * MG, fh)
        c.setFillColor(HexColor('#FCE9E7'))
        c.circle(MG + 24, fy + fh - 24, 13, stroke=0, fill=1)
        p.txt(str(i + 1), MG + 24, fy + fh - 29, 13, LOW, 'Helvetica-Bold', 'c')
        p.txt(f['name'], MG + 48, fy + fh - 22, 11.5, font='Helvetica-Bold')
        p.pill(f['section'], MG + 56 + c.stringWidth(f['name'], 'Helvetica-Bold', 11.5), fy + fh - 23, SEC_COL[f['section']], 7)
        p.txt(f"{f['lost']} marks lost  ·  {f['right']} of {f['n']} correct  ·  questions to review: "
              + ', '.join(f'Q{q}' for q in f['lost_q']), MG + 48, fy + fh - 37, 8, MUTED)
        tip = tips.get((f['section'], f['name']), 'Ask your tutor for practice questions on this skill.')
        p.para('<b>How to practise:</b> ' + tip, MG + 48, fy + fh - 44, W - 2 * MG - 64, 8.5)
        fy -= 10

    y = fy - 16
    half = (W - 2 * MG - 12) / 2
    p.h2('Strengths', y)
    yy = y - 16
    if not a['strengths']:
        p.txt(f'No skill reached {STRONG_FROM}% with enough questions yet.', MG, yy - 12, 8, MUTED)
        yy -= 31
    for s_ in a['strengths']:
        p.box(MG, yy - 22, half, 26, '#EAF6EF', '#EAF6EF')
        p.txt(s_['name'], MG + 10, yy - 12, 8.5, font='Helvetica-Bold')
        p.txt(f"{s_['right']}/{s_['n']}  ·  {s_['section'].split()[0]}", MG + half - 10, yy - 12, 8, GOOD, 'Helvetica-Bold', 'r')
        yy -= 31
    wx = MG + half + 12
    p.h2('Watch-outs', y, x=wx)
    wy = y - 16
    slip_txt = ', '.join(f"{q['section'].split()[0]} Q{q['question']}" for q in a['slips']) or 'none'
    late_txt = '; '.join(f"{sec.split()[0]} {sum(q['res'] != 'right' for q in a['late'][sec])} missed"
                         f" ({sum(q['res'] == 'blank' for q in a['late'][sec])} blank)" for sec, _ in sections)
    for title, body in [('Possible careless slips',
                         f"{len(a['slips'])} easy questions were missed: {slip_txt}. When easy questions are missed but harder "
                         'ones are right, the cause is usually rushing rather than a gap.'),
                        ('Timing', f'Last 8 questions: {late_txt}. Blanks at the end of a section mean time ran out.')]:
        p.box(wx, wy - 66, half, 70, '#FFF6E5', '#FFF6E5')
        p.txt(title, wx + 10, wy - 12, 8.5, font='Helvetica-Bold')
        p.para(body, wx + 10, wy - 18, half - 20, 7.6)
        wy -= 78

    y = min(yy, wy) - 18
    p.box(MG, y - 70, W - 2 * MG, 70, NAVY, NAVY)
    p.txt('Goal for the next mock', MG + 14, y - 20, 11, '#FFFFFF', 'Helvetica-Bold')
    p.para(goal_text(a, cutoffs), MG + 14, y - 28, W - 2 * MG - 28, 9, '#FFFFFF')
    note = inp['centre'].get('writing_note', '')
    if note:
        y -= 90
        p.txt('About Writing', MG, y, 9, font='Helvetica-Bold')
        p.para(note, MG, y - 6, W - 2 * MG, 7.8, MUTED)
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
