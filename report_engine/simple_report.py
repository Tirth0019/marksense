"""
The simple parent report (REPORT_STYLE = simple): a clean, document-style report written to the parent.

Laid out like a printed progress report: a navy header with the student's details, then sections that
flow from page to page (ReportLab platypus), in Carlito (the Calibri-compatible font in assets/fonts).

  Overall result     total, band and a short personal summary, then a score tile per section
  Skills and topics  Reading and Abstract by skill, Quantitative by topic (chapter), no sub-skills
  Easy, medium, hard a small table
  Strengths and focus areas, What to work on, This week's plan (one task per focus area)
  (redo_section and config/redo_links.csv: online redo links, not shown for now)
  From Strive to Thrive: the free tips booklet (link), why Strive to Thrive, a call to talk, the signature

Sub-skills (the banks' subtopic column) are not in the parent report: tutors get them per question in
the tutor tags CSV that is built with the reports (report_engine/tutor_tags.py).

Quantitative Reasoning is reported by TOPIC (Data Interpretation, Ratio & Proportion, ...), with
descriptions, tips and practice tasks in config/qr_topics.csv. Reading and Abstract stay by skill
(config/skill_descriptions.csv short names, tips.csv, weekly_plan.csv).
"""
import os

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (CondPageBreak, Flowable, Image, KeepInFrame, KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

try:
    from report_engine import cutoffs as cut
    from report_engine import generate_report as base
    from report_engine.rules import DEVELOPING_FROM, MIN_Q, PLAN_TASKS, SHOW_CUTOFFS, STRONG_FROM
except ImportError:
    import cutoffs as cut
    import generate_report as base
    from rules import DEVELOPING_FROM, MIN_Q, PLAN_TASKS, SHOW_CUTOFFS, STRONG_FROM

NAVY, ORANGE = base.NAVY, base.ORANGE
INK, MUTED, FAINT, LINE = '#1F2433', '#5F6676', '#8A90A0', '#E4E6EC'
NAVY_SOFT, GREEN, GREEN_SOFT = '#EEF1F8', '#1F7A45', '#EAF6EE'
ORANGE_TXT, ORANGE_SOFT, AMBER, AMBER_SOFT = '#A8540F', '#FFF3E6', '#8A5A00', '#FDF3D7'
PAGES = None   # the simple report flows: as many pages as it needs (usually 3)
QR = 'Quantitative Reasoning'
SHORT = {'Reading Comprehension': 'Reading', QR: 'Quantitative', 'Abstract Reasoning': 'Abstract',
         'Writing': 'Writing'}
MG = 46
W = A4[0] - 2 * MG


def F():
    return base.FONT


def B():
    return base.BOLD


def I():
    return base.ITALIC


def _nospace(c):
    """Character spacing (Tc) outlives a text object: reset it so later text is not spaced out."""
    z = c.beginText()
    z.setCharSpace(0)
    c.drawText(z)


def esc(t):
    return base.esc(t)


def st(size=10, col=INK, lead=None, font=None, align=0, after=0):
    return ParagraphStyle('s', fontName=font or F(), fontSize=size, leading=lead or size * 1.38,
                          textColor=HexColor(col), alignment=align, spaceAfter=after)


# ---------------------------------------------------------------- data: skills, and QR by topic
def load_topics(config_dir):
    rows = base.read_optional(os.path.join(config_dir, 'qr_topics.csv'))
    return {r['topic']: r for r in rows}


def areas(a, inp):
    """Reading and Abstract by skill, Quantitative by topic. Each: section, name (as printed), n, right, lost,
    pct, lost_q, description, tip, task."""
    topics = inp.get('qr_topics') or {}
    out = []
    for sec, _ in inp['sections']:
        key = 'topic' if sec == QR else 'skill'
        for g in base.group([x for x in a['rows'] if x['section'] == sec], key):
            if sec == QR:
                t = topics.get(g['name'], {})
                g.update(label=g['name'], description=t.get('description', ''), tip=t.get('tip', ''),
                         task=t.get('task', ''))
            else:
                k = (sec, g['name'])
                g.update(label=(inp.get('shorts') or {}).get(k, g['name']),
                         description=(inp.get('descriptions') or {}).get(k, ''),
                         tip=(inp.get('tips') or {}).get(k, ''),
                         task=((inp.get('plan') or {}).get('skill') or {}).get(k, ''))
            out.append(g)
    return out


WEAK_SECTION = 40       # a section scored under this gets the emphasis (client 16 Dec: Reading 17/100)


def weakest_section(a, inp):
    """The bubbled section that most needs attention, if one clearly does: under WEAK_SECTION, or at least
    15 below the next lowest. None otherwise."""
    secs = sorted(((a['scores'][s_], s_) for s_, _ in inp['sections']))
    (low, sec), (nxt, _) = secs[0], secs[1]
    return sec if low < WEAK_SECTION or nxt - low >= 15 else None


def pick_focus(a, inp, ar):
    """The top 3 priorities. Normally the areas that cost the most marks. When one section is clearly
    weakest, two of the three come from it, so a stronger section never takes its place."""
    judged = [g for g in ar if g['n'] >= MIN_Q and g['lost'] > 0]
    rank = lambda g: (-g['lost'], g['pct'])
    weak = weakest_section(a, inp)
    if not weak:
        return sorted(judged, key=rank)[:3]
    first = sorted([g for g in judged if g['section'] == weak], key=rank)[:2]
    rest = sorted([g for g in judged if g not in first], key=rank)
    return (first + rest)[:3]


def missed(a, g):
    """(wrong question numbers, unanswered question numbers) for one area."""
    key = 'topic' if g['section'] == QR else 'skill'
    rows = [x for x in a['rows'] if x['section'] == g['section'] and x[key] == g['name']]
    num = lambda x: int(x['question'])
    return (sorted((num(x) for x in rows if x['res'] == 'wrong')),
            sorted((num(x) for x in rows if x['res'] == 'blank')))


def level(pct, n):
    """(tag text, text colour, background) for a skill or topic; None when there are too few questions."""
    if n < MIN_Q:
        return None
    if pct >= STRONG_FROM:
        return ('STRONG', GREEN, GREEN_SOFT)
    if pct >= DEVELOPING_FROM:
        return ('BUILDING', AMBER, AMBER_SOFT)
    return ('NEEDS FOCUS', ORANGE_TXT, ORANGE_SOFT)


def section_level(score):
    return level(score, MIN_Q)


def plan(a, inp, focus):
    """One task per focus area, in the same order, so the plan matches 'What to work on'.
    'Finish every section' comes first when blanks cost marks. Writing has its own next step in its section."""
    p = inp.get('plan') or {}
    tasks = []
    if a['many_blanks'] and p.get('finish'):
        tasks.append(('Finish every section', p['finish']))
    for f in focus:
        tasks.append((f['label'], f['task'] or p.get('default', '')))
    if not focus and p.get('default'):
        tasks.append(('Practice paper', p['default']))
    wr = (a.get('writing_detail') or {}).get('report')
    if wr and (wr.get('challenge') or wr.get('priority')):   # Mock 1: "what to do next" from the Writing report
        body = wr.get('challenge') or wr['priority']
        if wr.get('challenge') and wr.get('priority'):
            body += f" Keep the #1 writing priority in mind: {wr['priority'][0].lower() + wr['priority'][1:]}"
        tasks.append(('Writing', body))
    return [t for t in tasks if t[1]]


# ---------------------------------------------------------------- small drawn pieces
SEC_COL = {'Reading Comprehension': NAVY, QR: '#376BDF', 'Abstract Reasoning': ORANGE, 'Writing': '#7E89B8'}
SEC_TXT = {'Reading Comprehension': NAVY, QR: '#376BDF', 'Abstract Reasoning': '#C46A16', 'Writing': '#5E6A9E'}


def score_tiles(a, inp, width, counts=True):
    """A tile per section: name, score out of 100, how many right (and wrong / blank), a bar. Writing: score only."""
    gap = 10
    tw = (width - 3 * gap) / 4
    tiles = []
    for sec in [s_ for s_, _ in inp['sections']] + ['Writing']:
        score = a['scores'][sec]
        if sec == 'Writing':
            sub = [Paragraph('&nbsp;', st(11, MUTED, 14))] + ([Paragraph('&nbsp;', st(10, FAINT, 13))] if counts else [])
        else:
            k = a['counts'][sec]
            sub = [Paragraph(f"{k['right']} of 35 right", st(11, MUTED, 14))]
            if counts:
                sub.append(Paragraph(f"{k['wrong']} wrong · {k['blank']} blank", st(10, FAINT, 13)))
        inner = [Paragraph(f"<b>{SHORT[sec].upper()}</b>", st(9, SEC_TXT[sec], 11)), Spacer(1, 6),
                 Paragraph(f"<b>{score:.0f}</b><font size=11 color='{FAINT}'> /100</font>", st(28, INK, 31)),
                 Spacer(1, 2), *sub, Spacer(1, 7), Bar(score / 100, tw - 26, SEC_COL[sec], 6)]
        t = Table([[inner]], colWidths=[tw])
        t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.8, HexColor(LINE)), ('ROUNDEDCORNERS', [8, 8, 8, 8]),
                               ('LINEABOVE', (0, 0), (-1, 0), 4, HexColor(SEC_COL[sec])),
                               ('LEFTPADDING', (0, 0), (-1, -1), 13), ('RIGHTPADDING', (0, 0), (-1, -1), 13),
                               ('TOPPADDING', (0, 0), (-1, -1), 12), ('BOTTOMPADDING', (0, 0), (-1, -1), 13)]))
        tiles.append(t)
    row = Table([[tiles[0], '', tiles[1], '', tiles[2], '', tiles[3]]], colWidths=[tw, gap, tw, gap, tw, gap, tw])
    row.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                             ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                             ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    return row


def redo_section(a, inp, width):
    """Redo the test online: per section, the link and the questions to look at again (wrong or blank)."""
    links = inp.get('redo') or {}
    if not links:
        return []
    first = esc(a['first'])
    rows = []
    for sec, _ in inp['sections']:
        url = links.get(sec)
        if not url:
            continue
        missed = [x['question'] for x in a['rows'] if x['section'] == sec and x['res'] != 'right']
        missed = sorted(missed, key=int)
        what = (f"Look again at Q{', Q'.join(missed)}" if missed else 'Every question right: redo it for speed.')
        btn = Table([[Paragraph(f"<link href='{esc(url)}' color='{NAVY}'><b>Redo online  →</b></link>",
                                st(11.5, NAVY, 14))]], colWidths=[118])
        btn.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(ORANGE)), ('ROUNDEDCORNERS', [11, 11, 11, 11]),
                                 ('LEFTPADDING', (0, 0), (-1, -1), 12), ('TOPPADDING', (0, 0), (-1, -1), 5),
                                 ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        rows.append([[Paragraph(f"<b>{sec}</b>", st(12, INK, 15)), Spacer(1, 1), Paragraph(what, st(10.5, MUTED, 13.5))], btn])
    if not rows:
        return []
    t = Table(rows, colWidths=[width - 130, 130])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LINEBELOW', (0, 0), (-1, -1), 0.5, HexColor(LINE)),
                           ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('ALIGN', (1, 0), (1, -1), 'RIGHT')]))
    return [KeepTogether([Label('Redo the test online'), Spacer(1, 4),
                          Paragraph(f"The same papers {first} sat, online. Redo each one at home, then check the "
                                    f"questions below first.", st(12, MUTED, 16)), Spacer(1, 2), t]), Spacer(1, 16)]


class LinkButton(Flowable):
    """A rounded orange button; the whole button is clickable (not just its words)."""

    def __init__(self, text, url, width=210, height=26, size=12):
        super().__init__()
        self.text, self.url, self.w, self.h, self.size = text, url, width, height, size
        self.hAlign = 'LEFT'

    def wrap(self, aw, ah):
        return self.w, self.h

    def draw(self):
        c = self.canv
        c.setFillColor(HexColor(ORANGE))
        c.roundRect(0, 0, self.w, self.h, self.h / 2, stroke=0, fill=1)
        c.setFillColor(HexColor(NAVY))
        c.setFont(B(), self.size)
        c.drawString(14, self.h / 2 - self.size * 0.35, self.text)
        if self.url:
            c.linkURL(self.url, (0, 0, self.w, self.h), relative=1, thickness=0)


def tel(phone):
    return 'tel:' + ''.join(ch for ch in phone if ch.isdigit() or ch == '+')


class ScoreRing(Flowable):
    """The total in an orange ring, as in the results email header."""

    def __init__(self, total, max_total, size=104):
        super().__init__()
        self.total, self.max, self.size = total, max_total, size

    def wrap(self, aw, ah):
        return self.size, self.size

    def draw(self):
        c, d = self.canv, self.size
        r, w = d / 2 - 7, 10
        cx = cy = d / 2
        c.setLineWidth(w)
        c.setStrokeColor(HexColor('#D9DDEB'))
        c.circle(cx, cy, r, stroke=1, fill=0)
        frac = max(0.0, min(1.0, self.total / self.max if self.max else 0))
        if frac:
            c.setStrokeColor(HexColor(ORANGE))
            c.setLineCap(1)
            p = c.beginPath()
            p.arc(cx - r, cy - r, cx + r, cy + r, startAng=90, extent=-360 * frac)
            c.drawPath(p, stroke=1, fill=0)
        c.setFillColor(HexColor(NAVY))
        c.setFont(B(), 28)
        c.drawCentredString(cx, cy - 3, f"{self.total:.0f}")
        c.setFillColor(HexColor(MUTED))
        c.setFont(F(), 9)
        c.drawCentredString(cx, cy - 17, f"out of {self.max:.0f}")


class Label(Flowable):
    """A section label: orange dot, spaced capitals, a thin rule under it."""

    def __init__(self, text):
        super().__init__()
        self.text = text.upper()
        self.keepWithNext = True   # a heading never sits alone at the bottom of a page

    def wrap(self, aw, ah):
        self.width = aw
        return aw, 24

    def draw(self):
        c = self.canv
        c.setFillColor(HexColor(ORANGE))
        c.circle(3, 12.5, 2.6, stroke=0, fill=1)
        t = c.beginText(12, 9.5)
        t.setFont(B(), 9.5)
        t.setCharSpace(1.6)
        t.setFillColor(HexColor(NAVY))
        t.textLine(self.text)
        c.drawText(t)
        _nospace(c)
        c.setStrokeColor(HexColor(LINE))
        c.setLineWidth(0.8)
        c.line(0, 1, self.width, 1)


def KeepNext(h):
    sp = Spacer(1, h)
    sp.keepWithNext = True
    return sp


def KeepNextPara(*args, **kw):
    p = Paragraph(*args, **kw)
    p.keepWithNext = True
    return p


class Pill(Flowable):
    def __init__(self, text, fg, bg, size=8):
        super().__init__()
        self.text, self.fg, self.bg, self.size = text, fg, bg, size

    def wrap(self, aw, ah):
        from reportlab.pdfbase.pdfmetrics import stringWidth
        self.w = stringWidth(self.text, B(), self.size) + 1.0 * len(self.text) + 14
        return self.w, self.size + 8

    def draw(self):
        c = self.canv
        c.setFillColor(HexColor(self.bg))
        c.roundRect(0, 0, self.w, self.size + 8, (self.size + 8) / 2, stroke=0, fill=1)
        t = c.beginText(7, 4.6)
        t.setFont(B(), self.size)
        t.setCharSpace(1.0)
        t.setFillColor(HexColor(self.fg))
        t.textLine(self.text)
        c.drawText(t)
        _nospace(c)


class Bar(Flowable):
    def __init__(self, frac, width, col=NAVY, h=5):
        super().__init__()
        self.frac, self.bw, self.col, self.h = max(0.0, min(1.0, frac)), width, col, h

    def wrap(self, aw, ah):
        return self.bw, self.h + 2

    def draw(self):
        c = self.canv
        c.setFillColor(HexColor('#E9EBF1'))
        c.roundRect(0, 1, self.bw, self.h, self.h / 2, stroke=0, fill=1)
        if self.frac > 0:
            c.setFillColor(HexColor(self.col))
            c.roundRect(0, 1, max(self.h, self.bw * self.frac), self.h, self.h / 2, stroke=0, fill=1)


class Number(Flowable):
    """A numbered circle: outlined orange (things to work on) or filled navy (plan)."""

    def __init__(self, n, filled=False):
        super().__init__()
        self.n, self.filled = n, filled

    def wrap(self, aw, ah):
        return 20, 18

    def draw(self):
        c = self.canv
        if self.filled:
            c.setFillColor(HexColor(NAVY))
            c.circle(9, 9, 8.5, stroke=0, fill=1)
            c.setFillColor(white)
        else:
            c.setStrokeColor(HexColor(ORANGE))
            c.setLineWidth(1)
            c.setFillColor(white)
            c.circle(9, 9, 8.5, stroke=1, fill=1)
            c.setFillColor(HexColor(ORANGE_TXT))
        c.setFont(B(), 9)
        c.drawCentredString(9, 5.8, str(self.n))


def radar_image(crit, size=230):
    """Spider chart of the Writing criteria (share of each criterion's marks), as a ReportLab Image."""
    import io
    import math
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [f"{lab.replace(' and ', ' &' + chr(10), 1)}{chr(10)}{m:g}/{t:g}" for lab, m, t in crit]
    vals = [m / t for _, m, t in crit]
    n = len(vals)
    ang = [2 * math.pi * i / n for i in range(n)]          # 0 .. 2pi: the full circle
    fig = plt.figure(figsize=(3.4, 3.3))
    ax = fig.add_subplot(111, polar=True)
    ax.set_theta_offset(math.pi / 2)                         # first criterion at the top
    ax.set_theta_direction(-1)                               # then clockwise
    ax.set_thetalim(0, 2 * math.pi)
    ax.plot(ang + ang[:1], vals + vals[:1], color=NAVY, lw=2)
    ax.fill(ang + ang[:1], vals + vals[:1], color=NAVY, alpha=0.16)
    ax.scatter(ang, vals, s=40, color=ORANGE, zorder=3, edgecolors='white', linewidths=0.8)
    ax.set_ylim(0, 1)
    ax.set_yticks([0.25, 0.5, 0.75, 1])
    ax.set_yticklabels([])
    ax.set_xticks(ang)
    ax.set_xticklabels(labels, fontsize=11, color=INK, linespacing=1.15)
    ax.tick_params(axis='x', pad=14)
    ax.grid(color='#DADDE6', lw=0.8)
    ax.spines['polar'].set_color('#DADDE6')
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=220, bbox_inches='tight', transparent=True)
    plt.close(fig)
    buf.seek(0)
    img = Image(buf)
    k = size / max(img.imageWidth, img.imageHeight)
    img.drawWidth, img.drawHeight = img.imageWidth * k, img.imageHeight * k
    return img


def writing_section(a, inp):
    """The Writing section: spider chart of the rubric, the marks, what went well and the next step."""
    d = a['writing_detail'] or {}
    crit = [c for c in d.get('criteria', []) if c[1] is not None]
    if not crit:
        return []
    rows = [[Paragraph(esc(lab), st(12, INK, 15)), Paragraph(f"<b>{m:g}</b> / {t:g}", st(12, INK, 15, align=TA_RIGHT))]
            for lab, m, t in crit]
    rows.append([Paragraph('<b>Writing total</b>', st(12, NAVY, 15)),
                 Paragraph(f"<b>{a['scores']['Writing']:g}</b> / 100", st(12, NAVY, 15, align=TA_RIGHT))])
    marks = Table(rows, colWidths=[180, 70])
    marks.setStyle(TableStyle([('LINEBELOW', (0, 0), (-1, -2), 0.5, HexColor(LINE)),
                               ('LINEABOVE', (0, -1), (-1, -1), 0.9, HexColor(NAVY)),
                               ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    side = [marks, Spacer(1, 10)]
    for lab, k in (('What went well', 'strength'), ('Next step', 'next')):
        if d.get(k):
            side += [Paragraph(f"<b>{lab}:</b> {esc(d[k])}", st(12, INK, 16.5)), Spacer(1, 6)]
    t = Table([[radar_image(crit, 245), side]], colWidths=[W - 255, 255])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    return [KeepTogether([Label('Writing'), Spacer(1, 4), t]), Spacer(1, 18)]


class AnswerCircles(Flowable):
    """Every answer as a circle (green right, red wrong, white blank), drawn in the report's own font."""

    ROW, TOP, AXIS = 19, 14, 14

    def __init__(self, a, sections, r=3.6, lab_w=78, dark=False):
        super().__init__()
        self.a, self.sections, self.r, self.lab_w, self.dark = a, sections, r, lab_w, dark

    def wrap(self, aw, ah):
        self.width = aw
        self.h = self.TOP + self.ROW * len(self.sections) + self.AXIS
        return aw, self.h

    def draw(self):
        from report_engine.rules import LATE_FROM, QUESTIONS_PER_SECTION as NQ
        c, a = self.canv, self.a
        lab_w, r = self.lab_w, self.r
        step = (self.width - lab_w - 8) / NQ
        x0 = lab_w + step / 2

        def X(q):
            return x0 + (q - 1) * step
        top = self.h - self.TOP
        bottom = self.AXIS
        c.setFillColor(HexColor('#FEF1E4'))
        c.rect(X(LATE_FROM) - step / 2, bottom - 2, (NQ - LATE_FROM + 1) * step, top - bottom + 4, stroke=0, fill=1)
        c.setFont(F(), 8.5)
        c.setFillColor(HexColor(FAINT))
        c.drawCentredString((X(LATE_FROM) + X(NQ)) / 2, top + 3, 'last 8 questions')
        fill = {'right': '#2E9E5B', 'wrong': '#D9534F', 'blank': '#FFFFFF'}
        for i, (sec, _) in enumerate(self.sections):
            y = top - self.ROW * i - self.ROW / 2
            c.setFont(B(), 10.5 if lab_w >= 70 else 9)
            c.setFillColor(HexColor(INK))
            c.drawString(0, y - 3.5, SHORT[sec])
            for x in a['rows']:
                if x['section'] != sec:
                    continue
                c.setFillColor(HexColor(fill[x['res']]))
                c.setStrokeColor(HexColor('#8A92A6' if x['res'] == 'blank' else fill[x['res']]))
                c.setLineWidth(0.8)
                c.circle(X(int(x['question'])), y, r, stroke=1, fill=1)
        c.setFont(F(), 8.5)
        c.setFillColor(HexColor(FAINT))
        for q in (1, 5, 10, 15, 20, 25, 30, 35):
            c.drawCentredString(X(q), 2, str(q))


class CutoffChart(Flowable):
    """The student's total against the school cut-off tiers, with a compass on the student's mark."""

    def __init__(self, a, tiers):
        super().__init__()
        self.a, self.tiers = a, tiers

    def wrap(self, aw, ah):
        self.width = aw
        return aw, cut.chart_height()

    def draw(self):
        cut.draw(self.canv, 0, cut.chart_height(), self.width, self.a, self.tiers, F(), B())


class Header(Flowable):
    """Navy block: logo, centre name, report tag, then the student's details in four columns."""

    def __init__(self, a, inp):
        super().__init__()
        self.a, self.inp = a, inp

    def wrap(self, aw, ah):
        self.width = aw
        return aw, 112

    def draw(self):
        c, a, inp = self.canv, self.a, self.inp
        centre = inp['centre']
        w, h = self.width, 112
        c.setFillColor(HexColor(NAVY))
        c.roundRect(0, 0, w, h, 6, stroke=0, fill=1)
        logo = os.path.join(base.HERE, centre.get('logo', ''))
        x = 16
        if centre.get('logo') and os.path.exists(logo):
            c.setFillColor(white)
            c.roundRect(16, h - 50, 74, 36, 5, stroke=0, fill=1)
            c.drawImage(logo, 20, h - 47, 66, 30, preserveAspectRatio=True, mask='auto')
            x = 102
        c.setFillColor(white)
        c.setFont(B(), 13)
        c.drawString(x, h - 29, centre.get('centre_name', 'Strive to Thrive'))
        t = c.beginText(x, h - 42)
        t.setFont(F(), 7)
        t.setCharSpace(1.4)
        t.setFillColor(HexColor('#B9C0DA'))
        t.textLine((centre.get('tagline') or '').upper())
        c.drawText(t)
        _nospace(c)
        tag = f"{inp['mock']} PROGRESS REPORT".upper()
        from reportlab.pdfbase.pdfmetrics import stringWidth
        tw = stringWidth(tag, B(), 7.5) + 1.2 * len(tag) + 18
        c.setFillColor(HexColor(ORANGE))
        c.roundRect(w - 16 - tw, h - 38, tw, 16, 8, stroke=0, fill=1)
        t = c.beginText(w - 16 - tw + 9, h - 33)
        t.setFont(B(), 7.5)
        t.setCharSpace(1.2)
        t.setFillColor(HexColor(NAVY))
        t.textLine(tag)
        c.drawText(t)
        _nospace(c)
        c.setStrokeColor(HexColor('#3A4677'))
        c.setLineWidth(0.8)
        c.line(16, h - 62, w - 16, h - 62)
        cols = [('Student', a['name']), ('Year', a['year']), ('Test', centre.get('test_name', '')),
                ('Date', inp['mock_info']['date'])]
        cw = (w - 32) / 4
        for i, (lab, val) in enumerate(cols):
            xx = 16 + i * cw
            t = c.beginText(xx, h - 80)
            t.setFont(F(), 6.8)
            t.setCharSpace(1.3)
            t.setFillColor(HexColor('#9EA6C6'))
            t.textLine(lab.upper())
            c.drawText(t)
            _nospace(c)
            c.setFillColor(white)
            size = 10
            while stringWidth(val, B(), size) > cw - 8 and size > 7:
                size -= 0.5
            c.setFont(B(), size)
            c.drawString(xx, h - 96, val)


# ---------------------------------------------------------------- the report
def summary(a, inp, ar):
    first = esc(a['first'])
    secs = [(s, a['scores'][s]) for s, _ in inp['sections']]
    best, worst = max(secs, key=lambda t: t[1]), min(secs, key=lambda t: t[1])
    answered = sum(a['counts'][s]['answered'] for s, _ in inp['sections'])
    band = next((b for b in inp['bands'] if b['band'] == a['band']), {})
    text = (f"{first} scored {a['total']:.0f} out of {a['max_total']}. {first}'s strongest section was "
            f"{best[0]} ({best[1]:.0f}/100), and {worst[0]} ({worst[1]:.0f}/100) is where practice will help most. ")
    if weakest_section(a, inp):
        text = (f"{first} scored {a['total']:.0f} out of {a['max_total']}. <b>{worst[0]} ({worst[1]:.0f}/100) needs "
                f"the most attention</b>: it is well below {first}'s other sections and is where the most marks can "
                f"be gained, so two of the three priorities in this report come from it. {first}'s strongest "
                f"section was {best[0]} ({best[1]:.0f}/100). ")
    msg = (band.get('message') or '').replace('{first}', first).replace('page 3', 'this report')
    msg = msg.replace('on the next pages', 'in this report')
    total_q = 35 * len(secs)
    if answered < total_q:
        text += f"{first} answered {answered} of the {total_q} multiple-choice questions. "
    return text + msg


def section_sentence(a, inp, sec, ar):
    k = a['counts'][sec]
    out = f"{k['right']} of 35 right, {k['wrong']} wrong"
    return out + (f", {k['blank']} left blank." if k['blank'] else ".")


def writing_sentence(a):
    d = a['writing_detail'] or {}
    parts = []
    crit = [c for c in d.get('criteria', []) if c[1] is not None]
    if crit:
        parts.append(' · '.join(f"{esc(lab.split(' and ')[0])} {m:g}/{t:g}" for lab, m, t in crit))
    if d.get('strength'):
        parts.append(f"<b>Went well:</b> {esc(d['strength'])}")
    if d.get('next'):
        parts.append(f"<b>Next step:</b> {esc(d['next'])}")
    return '<br/>'.join(parts) or 'Marked by the tutor out of 100.'


SECTION_VIEW = {'Reading Comprehension': 'by skill', QR: 'by topic', 'Abstract Reasoning': 'by pattern'}


def cutoff_table(schools):
    """The published school cut-offs as a plain list, rounded. Deliberately no comparison with the mock
    total: the mock is marked out of 400, the official test is scaled (client 16 Dec)."""
    rows = [[Paragraph(esc(s_['school']), st(11, INK, 14)),
             Paragraph(f"{round(s_['cutoff'])}", st(11, INK, 14, align=TA_RIGHT))] for s_ in schools]
    half = (len(rows) + 1) // 2
    left, right = rows[:half], rows[half:] + [['', '']] * (half - len(rows[half:]))
    t = Table([l + [''] + r for l, r in zip(left, right)], colWidths=[(W - 20) / 2 - 40, 40, 20, (W - 20) / 2 - 40, 40])
    t.setStyle(TableStyle([('LINEBELOW', (0, 0), (1, -1), 0.5, HexColor(LINE)), ('LINEBELOW', (3, 0), (4, -1), 0.5, HexColor(LINE)),
                           ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    return t


def section_block(a, inp, sec, ar):
    """One subject: score, right / wrong / not answered, then every skill (topic, pattern) as a row."""
    first = esc(a['first'])
    k = a['counts'][sec]
    mine = sorted([g for g in ar if g['section'] == sec], key=lambda g: (-g['pct'], -g['n'], g['label']))
    head = [Paragraph(f"<b>{SECTION_VIEW[sec].replace('by ', '').upper()}</b>", st(8, FAINT, font=B())), Paragraph('', st()),
            Paragraph('RIGHT', st(8, FAINT, font=B(), align=TA_RIGHT)), Paragraph('', st())]
    body = []
    for g in mine:
        lv = level(g['pct'], g['n'])
        tag = Pill(*lv, size=7) if lv else Paragraph('Limited data', st(8.5, FAINT, 10.5, align=TA_RIGHT))
        body.append([Paragraph(esc(g['label']), st(12, INK, 15)),
                     Bar(g['pct'] / 100, 130, ORANGE if lv and lv[0] == 'NEEDS FOCUS' else NAVY),
                     Paragraph(f"{g['right']} / {g['n']}", st(12, INK, 15, align=TA_RIGHT)), tag])
    t = Table([head] + body, colWidths=[175, 140, 58, W - 373], repeatRows=1)
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('ALIGN', (3, 0), (3, -1), 'RIGHT'),
                           ('LINEBELOW', (0, 0), (-1, 0), 0.8, HexColor(NAVY)),
                           ('LINEBELOW', (0, 1), (-1, -1), 0.5, HexColor(LINE)),
                           ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    lv = section_level(a['scores'][sec])
    title = Table([[Paragraph(f"<b>{sec}</b> <font color='{FAINT}' size=11>{SECTION_VIEW[sec]}</font>", st(15, NAVY, 19)),
                    Paragraph(f"<b>{a['scores'][sec]:.0f}</b><font size=10 color='{FAINT}'> /100</font>",
                              st(20, NAVY, 23, align=TA_RIGHT))]], colWidths=[W - 110, 110])
    title.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'BOTTOM'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 2)]))
    counts = (f"{k['right']} of 35 right · {k['wrong']} wrong · {k['blank']} not answered")
    intro = [title, Paragraph(counts, st(12, MUTED, 15)), Spacer(1, 8)]
    if weakest_section(a, inp) == sec:
        intro += [Paragraph(f"<b>This is {first}'s priority section.</b> Two of the three priorities below come from it.",
                            st(12, ORANGE_TXT, 16)), Spacer(1, 6)]
    return [KeepTogether(intro + [t]), Spacer(1, 20)]


def story(a, inp):
    first = esc(a['first'])
    ar = areas(a, inp)
    judged = [g for g in ar if g['n'] >= MIN_Q]
    focus = pick_focus(a, inp, ar)
    strengths = [g for g in sorted(judged, key=lambda g: (-g['pct'], -g['n'])) if g['pct'] >= STRONG_FROM][:4]
    out = [Header(a, inp), Spacer(1, 16)]

    # ---- 1. overview
    out += [Label('Overview'), Spacer(1, 8)]
    ring = ScoreRing(a['total'], a['max_total'])
    ring.hAlign = 'CENTER'
    left = [ring, Spacer(1, 8), Paragraph(f"<b>{esc(a['band'])}</b>", st(11.5, ORANGE_TXT, 14, align=TA_CENTER))]
    t = Table([[left, Paragraph(summary(a, inp, ar), st(12, INK, 17))]], colWidths=[150, W - 150])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(NAVY_SOFT)), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                           ('LEFTPADDING', (0, 0), (-1, -1), 14), ('RIGHTPADDING', (0, 0), (-1, -1), 14),
                           ('TOPPADDING', (0, 0), (-1, -1), 12), ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
                           ('ROUNDEDCORNERS', [6, 6, 6, 6])]))
    out += [t, Spacer(1, 12), score_tiles(a, inp, W), Spacer(1, 18)]
    out += [KeepTogether([Label('Question by question'), Spacer(1, 4),
                          Paragraph("Green = right, red = wrong, white = not answered.", st(12, MUTED, 15)), Spacer(1, 6),
                          AnswerCircles(a, inp['sections'])]), Spacer(1, 18)]
    if a.get('show_cutoffs') and inp.get('schools'):
        out += [KeepTogether([Label('Published school cut-offs'), Spacer(1, 6), cutoff_table(inp['schools'])]),
                Spacer(1, 20)]

    # ---- 2-4. Reading by skill, Quantitative by topic, Abstract by pattern
    for sec, _ in inp['sections']:
        out += section_block(a, inp, sec, ar)

    # ---- 5. Writing rubric card (an imported Writing report gets its own two pages, before the closing)
    imported = (a.get('writing_detail') or {}).get('report')
    if not imported:
        out += writing_section(a, inp)

    # ---- 6. easy / medium / hard
    diff_rows = [[Paragraph('', st()), *[Paragraph(x, st(8.5, FAINT, font=B(), align=TA_RIGHT)) for x in ('EASY', 'MEDIUM', 'HARD')]]]
    for sec, _ in inp['sections']:
        cells = []
        for d in '123':
            qs = [x for x in a['rows'] if x['section'] == sec and x['difficulty'] == d]
            r = sum(x['res'] == 'right' for x in qs)
            cells.append(Paragraph(f"{r} / {len(qs)}" if qs else '–', st(12, INK, 15, align=TA_RIGHT)))
        diff_rows.append([Paragraph(sec, st(12, INK, 15)), *cells])
    t = Table(diff_rows, colWidths=[W - 240, 80, 80, 80])
    t.setStyle(TableStyle([('LINEBELOW', (0, 1), (-1, -1), 0.5, HexColor(LINE)), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                           ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    out += [KeepTogether([Label('Easy, medium and hard questions'), Spacer(1, 6), t]), Spacer(1, 20)]

    # ---- 7. strengths and the 3 priorities
    s_items = [f"<font color='#2E9E5B'>●</font>&nbsp;&nbsp;{esc(g['label'])} <font color='{MUTED}'>"
               f"({SHORT[g['section']]}, {g['right']}/{g['n']})</font>" for g in strengths] \
        or [f"Keep going: no area reached {STRONG_FROM}% yet."]
    st_box = Table([[[Paragraph('STRENGTHS', st(9, GREEN, font=B())), Spacer(1, 6),
                      Paragraph('&nbsp;&nbsp;&nbsp;&nbsp;'.join(s_items), st(12, INK, 17))]]], colWidths=[W])
    st_box.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(GREEN_SOFT)), ('LEFTPADDING', (0, 0), (-1, -1), 14),
                                ('RIGHTPADDING', (0, 0), (-1, -1), 14), ('TOPPADDING', (0, 0), (-1, -1), 11),
                                ('BOTTOMPADDING', (0, 0), (-1, -1), 11), ('ROUNDEDCORNERS', [6, 6, 6, 6])]))
    block = [Label(f"Strengths and {a['first']}'s 3 priorities"), Spacer(1, 8), st_box, Spacer(1, 10)]
    if focus:
        items = []
        for n, g in enumerate(focus, 1):
            wrong, blank = missed(a, g)
            txt = [f"<font color='{MUTED}'>{SHORT[g['section']]} · {g['right']} of {g['n']} right</font>"]
            if g['description']:
                txt.append(f"<font color='{MUTED}'>{esc(g['description'])}</font>")
            if g['tip']:
                txt.append(f"<b>How to practise:</b> {esc(g['tip'])}")
            qs = []
            if wrong:
                qs.append("<b>Wrong:</b> " + ', '.join(f'Q{q}' for q in wrong))
            if blank:
                qs.append("<b>Not answered:</b> " + ', '.join(f'Q{q}' for q in blank))
            if qs:
                txt.append(f"Questions to go over ({SHORT[g['section']]}): " + ' · '.join(qs))
            items.append([Number(n), [Paragraph(f"<b>{esc(g['label']).upper()}</b>", st(12, NAVY, 15)), Spacer(1, 3),
                                      Paragraph('<br/>'.join(txt), st(12, INK, 16.5))]])
        t = Table(items, colWidths=[28, W - 28])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LINEBELOW', (0, 0), (-1, -1), 0.5, HexColor(LINE)),
                               ('TOPPADDING', (0, 0), (-1, -1), 9), ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
        out += [CondPageBreak(260), *block, t, Spacer(1, 20)]
    else:
        out += [KeepTogether(block), Spacer(1, 10)]

    # ---- 8a. Mock 1: the client's Writing report, two whole pages, before the plan
    if imported:
        out += writing_report_pages(a, inp)

    # ---- 8. weekly plan: one task per priority, same order (+ the Writing task for an imported report)
    tasks = plan(a, inp, focus)
    if tasks:
        items = [[Number(n, filled=True), Paragraph(f"<b>{esc(t_)}.</b> {esc(body)}", st(12, INK, 16.5))]
                 for n, (t_, body) in enumerate(tasks, 1)]
        t = Table(items, colWidths=[28, W - 28])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 5),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 6), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
        out += [KeepTogether([Label(f"{a['first']}'s weekly plan"), Spacer(1, 6), t]), Spacer(1, 20)]

    # ---- 9. short STT closing
    out += about(a, inp)
    return out


def about(a, inp):
    """Short STT closing: why Strive to Thrive, an offer to talk, the signature. (No booklet: client 16 Dec.)"""
    centre = inp['centre']
    name = centre.get('centre_name', 'Strive to Thrive')
    out = [CondPageBreak(230)]
    inner = []
    if centre.get('why_text'):
        inner += [Paragraph(f"<b>Why {esc(centre.get('why_title') or name)}</b>", st(13, NAVY, 17)), Spacer(1, 3),
                  Paragraph(esc(centre['why_text']), st(12, INK, 16.5)), Spacer(1, 8)]
    if centre.get('call_title'):
        phone = esc(centre.get('phone', ''))
        call = esc(centre.get('call_text', '').replace('{first}', a['first']))
        inner += [Paragraph(f"<b>{esc(centre['call_title'].replace('{first}', a['first']))}</b>", st(12, ORANGE_TXT, 16)),
                  Spacer(1, 2), Paragraph(call.replace(phone, f"<link href='{tel(phone)}'><b>{phone}</b></link>") if phone else call,
                                            st(12, INK, 16.5))]
    if inner:
        box = Table([[inner]], colWidths=[W])
        box.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(ORANGE_SOFT)), ('ROUNDEDCORNERS', [6, 6, 6, 6]),
                                 ('LEFTPADDING', (0, 0), (-1, -1), 16), ('RIGHTPADDING', (0, 0), (-1, -1), 16),
                                 ('TOPPADDING', (0, 0), (-1, -1), 11), ('BOTTOMPADDING', (0, 0), (-1, -1), 12)]))
        out += [box, Spacer(1, 10)]
    return out + signature(centre)


def signature(centre):
    """The centre's email signature: team name, logo, address, phone, ATA line and the navy band."""
    text = [Paragraph(f"<b>{esc(centre.get('sign_name', ''))}</b>", st(12.5, NAVY, 16, after=3))]
    for k in ('sign_address', 'sign_where'):
        if centre.get(k):
            text.append(Paragraph(esc(centre[k]), st(11, INK, 14.5, after=1)))
    if centre.get('phone') or centre.get('email'):
        bits = []
        if centre.get('phone'):
            bits.append(f"Phone: <link href='{tel(centre['phone'])}'><b>{esc(centre['phone'])}</b></link>")
        if centre.get('email'):
            bits.append(f"Email: <link href='mailto:{esc(centre['email'])}'><b>{esc(centre['email'])}</b></link>")
        text.append(Paragraph('&nbsp;&nbsp;·&nbsp;&nbsp;'.join(bits), st(11, INK, 14.5, after=1)))
    if centre.get('sign_ata'):
        text.append(Paragraph(esc(centre['sign_ata']), st(10, MUTED, 13, after=0)))
    logo = os.path.join(base.HERE, centre.get('logo', ''))
    img = Image(logo, width=104, height=46, kind='proportional') if os.path.exists(logo) else ''
    top = Table([[img, text]], colWidths=[130, W - 130 - 32])
    top.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                             ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 0),
                             ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    url = centre.get('sign_url', '')
    band = Table([[Paragraph(f"<b>{esc(centre.get('sign_band', ''))}</b>", st(11.5, '#FFFFFF', 15)),
                   Paragraph(f"<link href='{esc(url)}' color='#FFFFFF'><u><b>{esc(url)}</b></u></link>",
                             st(11, '#FFFFFF', 15, align=TA_RIGHT))]], colWidths=[(W - 32) * 0.55, (W - 32) * 0.45])
    band.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                              ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    box = Table([[top], [band]], colWidths=[W])
    box.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.8, HexColor(LINE)), ('BACKGROUND', (0, 1), (-1, 1), HexColor(NAVY)),
                             ('LEFTPADDING', (0, 0), (-1, -1), 16), ('RIGHTPADDING', (0, 0), (-1, -1), 16),
                             ('TOPPADDING', (0, 0), (0, 0), 9), ('BOTTOMPADDING', (0, 0), (0, 0), 9),
                             ('TOPPADDING', (0, 1), (-1, 1), 7), ('BOTTOMPADDING', (0, 1), (-1, 1), 8)]))
    return [KeepTogether([box])]


def _footer(a, inp):
    centre = inp['centre']
    left = f"{centre.get('centre_name', 'Strive to Thrive')} · {centre.get('tagline', '')}".strip(' ·')
    right = f"{inp['mock']} Report · {a['name']}"

    def draw(canv, doc):
        canv.saveState()
        canv.setStrokeColor(HexColor(LINE))
        canv.setLineWidth(0.6)
        canv.line(MG, 34, A4[0] - MG, 34)
        canv.setFont(F(), 7.5)
        canv.setFillColor(HexColor(FAINT))
        canv.drawString(MG, 22, left)
        canv.drawRightString(A4[0] - MG, 22, right)
        canv.restoreState()
    return draw


def prepare(student_id, mock, responses_path, inp=None, show_cutoffs=None, **kw):
    """Inputs and analysis shared by every report template."""
    banks_dir = kw.get('banks_dir') or os.path.join(base.HERE, 'banks')
    config_dir = kw.get('config_dir') or os.path.join(base.HERE, 'config')
    inp = inp or base.load_inputs(mock, responses_path, banks_dir, config_dir)
    if 'qr_topics' not in inp:
        inp['qr_topics'] = load_topics(config_dir)
    if 'schools' not in inp:
        inp['schools'] = cut.load_schools(config_dir)
    a = base.analyse(student_id, inp)
    a['show_cutoffs'] = SHOW_CUTOFFS if show_cutoffs is None else bool(show_cutoffs)
    ar = areas(a, inp)
    judged = [g for g in ar if g['n'] >= MIN_Q]
    focus = pick_focus(a, inp, ar)
    strengths = [g for g in sorted(judged, key=lambda g: (-g['pct'], -g['n'])) if g['pct'] >= STRONG_FROM][:4]
    return a, inp, ar, focus, strengths


def email_summary(student_id, mock, inp):
    """What the results email shows: scores, one strength, the focus (from the same priorities as the report)."""
    a, inp, ar, focus, strengths = prepare(student_id, mock, None, inp)
    first = a['first']
    secs = sorted(((a['scores'][s_], s_) for s_, _ in inp['sections']), reverse=True)
    best = [secs[0][1]] + ([secs[1][1]] if secs[0][0] - secs[1][0] <= 10 and secs[1][0] >= 50 else [])
    weak = weakest_section(a, inp) or secs[-1][1]
    if len(best) == 2:
        a1, a2 = best
        both = (f"{a1.split()[0]} and {a2}" if a1.split()[-1] == a2.split()[-1] else f"{a1} and {a2}")
        strength = f"{first} demonstrated stronger performance in {both}."
    else:
        strength = f"{first}'s strongest section was {best[0]} ({a['scores'][best[0]]:.0f}/100)."
    skill = next((g for g in strengths if g['section'] in best), strengths[0] if strengths else None)
    if skill:
        strength = (strength[:-1] + f", especially {skill['label'][0].lower() + skill['label'][1:]} "
                    f"({skill['right']} of {skill['n']} right).")
    areas_ = [g['label'][0].lower() + g['label'][1:] for g in focus if g['section'] == weak][:2]
    focus_text = f"{weak} would benefit from targeted attention"
    focus_text += (", particularly " + " and ".join(areas_) + "." if areas_ else ".")
    rows = [(s_, a['scores'][s_]) for s_, _ in inp['sections']] + [('Writing', a['scores']['Writing'])]
    return {'name': a['name'], 'first': first, 'year': a['year'], 'mock': inp['mock'],
            'date': inp['mock_info']['date'], 'total': round(a['total']), 'max_total': a['max_total'],
            'sections': [(n, round(v)) for n, v in rows], 'strength': strength, 'focus': focus_text,
            'band': a['band'],
            'redo': [(s_, inp['redo'][s_]) for s_, _ in inp['sections'] if (inp.get('redo') or {}).get(s_)]}


def build_report(student_id, mock, responses_path, inp=None, path=None, show_cutoffs=None, **kw):
    a, inp, _, _, _ = prepare(student_id, mock, responses_path, inp, show_cutoffs, **kw)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=MG, rightMargin=MG, topMargin=40, bottomMargin=48,
                            title=f"{a['name']} - {mock} report", author=inp['centre'].get('centre_name', ''))
    foot = _footer(a, inp)
    doc.build(story(a, inp), onFirstPage=foot, onLaterPages=foot)
    return path


# ---------------------------------------------------------------- the full report's last page (canvas)
def page_four(p, a, inp, draw_header=None, page=5):
    """About the centre, the free tips booklet and how to reach us: the last page of the full report."""
    c, Wd, MGf = p.c, p.W, p.MG
    centre = inp['centre']
    draw_header(p, page, a, inp)
    first = a['first']
    name = centre.get('centre_name', 'Strive to Thrive')
    y = p.H - 100
    p.txt(f"From {name}", MGf, y, 17, NAVY, base.BOLD)
    y -= 16
    y -= p.para(f"Thank you for trusting us with {esc(first)}'s preparation. Here is a little about us, "
                "and something free to help at home.", MGf, y, Wd - 2 * MGf, 10.5, INK, 15) + 18
    url = centre.get('booklet_url', '')
    text = (centre.get('booklet_text') or '').replace('{first}', esc(first))
    th = p.para_h(text, Wd - 2 * MGf - 40, 10, 14)
    bh = 96 + th
    p.box(MGf, y - bh, Wd - 2 * MGf, bh, NAVY, NAVY, 12)
    p.txt('FREE FOR YOU', MGf + 20, y - 24, 8.5, '#F7B979', base.BOLD)
    p.txt(centre.get('booklet_title', 'Tips booklet'), MGf + 20, y - 42, 15, '#FFFFFF', base.BOLD)
    p.para(text, MGf + 20, y - 52, Wd - 2 * MGf - 40, 10, '#DDE1EF', 14)
    btn_y = y - bh + 14
    c.setFillColor(HexColor(ORANGE))
    c.roundRect(MGf + 20, btn_y, 170, 24, 12, stroke=0, fill=1)
    p.txt('Open the free booklet  →', MGf + 105, btn_y + 8, 10, NAVY, base.BOLD, 'c')
    if url:
        c.linkURL(url, (MGf + 20, btn_y, MGf + 190, btn_y + 24), relative=0)
    y -= bh + 28
    p.txt(f"About {name}", MGf, y, 11.5, NAVY, base.BOLD)
    y -= 16
    for k in ('about_1', 'about_2', 'about_3', 'about_4', 'about_5'):
        if centre.get(k):
            c.setFillColor(HexColor(ORANGE))
            c.circle(MGf + 5, y - 6, 3, stroke=0, fill=1)
            y -= p.para(esc(centre[k]), MGf + 16, y, Wd - 2 * MGf - 16, 10.5, INK, 15) + 8
    y -= 14
    rows = [r for r in (('Visit us', centre.get('address', '')), ('Call', centre.get('phone', '')),
                        ('Email', centre.get('email', '')), ('Website', centre.get('website', ''))) if r[1]]
    hh = 26 + 22 * len(rows)
    p.box(MGf, y - hh, Wd - 2 * MGf, hh, NAVY_SOFT, NAVY_SOFT, 10)
    yy = y - 22
    for lab, val in rows:
        p.txt(lab, MGf + 16, yy, 9.5, MUTED)
        p.txt(val, MGf + 90, yy, 10.5, INK, base.BOLD)
        if lab == 'Website':
            c.linkURL('https://' + val.replace('https://', ''), (MGf + 90, yy - 3, MGf + 300, yy + 11), relative=0)
        yy -= 22
    c.showPage()


# ---------------------------------------------------------------- imported Writing report (Mock 1)
PAGE_H = A4[1] - 40 - 48 - 6   # the frame height, less a little room


def _box(content, bg, pad=12, width=W):
    t = Table([[content]], colWidths=[width])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(bg)), ('LEFTPADDING', (0, 0), (-1, -1), pad),
                           ('RIGHTPADDING', (0, 0), (-1, -1), pad), ('TOPPADDING', (0, 0), (-1, -1), pad - 2),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), pad - 1), ('ROUNDEDCORNERS', [6, 6, 6, 6])]))
    return t


def _q(t):
    return '\u201c' + esc(t) + '\u201d'


def _page(flow):
    """One whole page: the content is shrunk (never split) so the Writing report is always 2 pages."""
    return KeepInFrame(W, PAGE_H, flow, mode='shrink', vAlign='TOP')


def writing_report_pages(a, inp):
    """Two pages built from the client's imported Writing report (all its sections except the transcript
    and the scanned pages)."""
    r = a['writing_detail']['report']
    first = esc(a['first'])
    band = (r.get('band') or '').strip()
    band = band[:1].upper() + band[1:]
    body, small = st(10.5, INK, 14.2), st(9.6, MUTED, 12.8)

    # ---------------- page 1: result, the three areas, the rubric with its evidence
    p1 = [Label('Writing report'), Spacer(1, 6),
          Paragraph(f"<b>{esc(inp['mock'])} · Communicating ideas in writing</b>"
                    + (f" <font color='{MUTED}'>· {first}'s title: <i>{esc(r['title'])}</i></font>" if r.get('title') else ''),
                    st(11, NAVY, 14)), Spacer(1, 8)]
    ring = ScoreRing(r['score'], 100, size=96)
    ring.hAlign = 'CENTER'
    left = [ring, Spacer(1, 6), Paragraph(f"<b>{esc(band)}</b>", st(10.5, ORANGE_TXT, 13, align=TA_CENTER)),
            Paragraph('Writing band', st(8.5, MUTED, 10, align=TA_CENTER))]
    right = [Paragraph(esc(r.get('summary', '')), st(10.8, INK, 15))]
    if r.get('prompt'):
        right += [Spacer(1, 6), Paragraph(f"<b>Prompt:</b> {esc(r['prompt'])}", small)]
    t = Table([[left, right]], colWidths=[130, W - 130])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(NAVY_SOFT)), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                           ('LEFTPADDING', (0, 0), (-1, -1), 12), ('RIGHTPADDING', (0, 0), (-1, -1), 12),
                           ('TOPPADDING', (0, 0), (-1, -1), 10), ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
                           ('ROUNDEDCORNERS', [6, 6, 6, 6])]))
    p1 += [t, Spacer(1, 10)]

    tw = (W - 16) / 3
    tiles = []
    for lab, mark, top in r['areas']:
        tiles.append([Paragraph(esc(lab), st(9.5, MUTED, 12)),
                      Paragraph(f"<b>{mark:g}</b><font size=10 color='{MUTED}'> / {top:g}</font>", st(17, NAVY, 20)),
                      Spacer(1, 3), Bar(mark / top if top else 0, tw - 24, NAVY, 5)])
    t = Table([tiles], colWidths=[tw + 16 / 3] * len(tiles))
    t.setStyle(TableStyle([('BOX', (0, 0), (0, 0), 0.6, HexColor(LINE)), ('BOX', (1, 0), (1, 0), 0.6, HexColor(LINE)),
                           ('BOX', (2, 0), (2, 0), 0.6, HexColor(LINE)), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                           ('LEFTPADDING', (0, 0), (-1, -1), 11), ('RIGHTPADDING', (0, 0), (-1, -1), 11),
                           ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 9)]))
    p1 = [KeepTogether(p1 + [t]), Spacer(1, 14), Label('How the writing was marked'), Spacer(1, 4)]

    def _rub(rows, styles):
        t = Table(rows, colWidths=[W - 70, 70])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 6),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 6), ('TOPPADDING', (0, 0), (-1, -1), 4),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 5), *styles]))
        return t
    groups = []
    for lab, mark, top in r['areas']:   # one block per area: its heading never sits apart from its rows
        rows = [[Paragraph(f"<b>{esc(lab).upper()}</b>", st(9, NAVY, 11)),
                 Paragraph(f"<b>{mark:g} / {top:g}</b>", st(9.5, NAVY, 11, align=TA_RIGHT))]]
        styles = [('BACKGROUND', (0, 0), (-1, 0), HexColor(NAVY_SOFT)), ('TOPPADDING', (0, 0), (-1, 0), 5)]
        for c in [c for c in r['criteria'] if c['area'] == lab]:
            rows.append([[Paragraph(f"<b>{esc(c['label'])}</b>", st(10.5, INK, 13.5)),
                          Paragraph(esc(c['comment']), small)],
                         Paragraph(f"<b>{c['mark']:g}</b> / {c['max']:g}", st(10.5, INK, 13.5, align=TA_RIGHT))])
            styles.append(('LINEBELOW', (0, len(rows) - 1), (-1, len(rows) - 1), 0.5, HexColor(LINE)))
        groups.append(KeepTogether(_rub(rows, styles)))
    total = _rub([[Paragraph('<b>Writing total</b>', st(11, NAVY, 14)),
                   Paragraph(f"<b>{r['score']:g} / 100</b>", st(11, NAVY, 14, align=TA_RIGHT))]],
                 [('LINEABOVE', (0, 0), (-1, 0), 0.9, HexColor(NAVY))])
    p1 += groups
    t = total
    p1 += [t, Spacer(1, 12)]
    if r.get('check'):
        p1 += [_box([Paragraph('WRITING DEVELOPMENT CHECK', st(8.5, AMBER, font=B())), Spacer(1, 3),
                     Paragraph(esc(r['check']), body)], AMBER_SOFT, 11), Spacer(1, 20)]

    # ---------------- page 2: priority, line by line, strengths, targets, challenge
    head = [Label(f"{first}'s writing: what to do next"), Spacer(1, 8)]
    if r.get('priority'):
        head += [_box([Paragraph('#1 PRIORITY', st(8.5, ORANGE_TXT, font=B())), Spacer(1, 3),
                       Paragraph(esc(r['priority']), st(11, INK, 15))], ORANGE_SOFT, 11)]
    p2 = [KeepTogether(head), Spacer(1, 12)]
    p2 += [Paragraph('<b>Line-by-line feedback</b>', st(11.5, NAVY, 14)),
           Paragraph(f"Sentences from {first}'s writing, why each could be stronger, and one way to improve it.",
                     st(9.5, MUTED, 12)), Spacer(1, 4)]
    items = []
    for n, l in enumerate(r['lines'], 1):
        cell = [Paragraph(f"<i>{_q(l['quote'])}</i>", st(10.2, INK, 13.4))]
        if l.get('why'):
            cell += [Spacer(1, 2), Paragraph(f"<b>Why improve:</b> {esc(l['why'])}", st(9.8, MUTED, 13))]
        if l.get('stronger'):
            cell += [Spacer(1, 3), _box(Paragraph(f"<b><font color='{GREEN}'>Stronger version:</font></b> "
                                                  f"{esc(l['stronger'])}", st(9.8, INK, 13)), GREEN_SOFT, 7, W - 28)]
        items.append([Number(n, filled=True), cell])
    t = Table(items, colWidths=[28, W - 28])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LINEBELOW', (0, 0), (-1, -2), 0.5, HexColor(LINE)),
                           ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    p2 += [t, Spacer(1, 10)]
    half = (W - 12) / 2
    work = [Paragraph('ALREADY WORKING', st(8.5, GREEN, font=B())), Spacer(1, 4)]
    for w_ in r.get('working', []):
        work += [Paragraph(f"<font color='#2E9E5B'>\u25cf</font>&nbsp; {esc(w_)}", st(9.8, INK, 13)), Spacer(1, 3)]
    targ = [Paragraph('NEXT LEARNING TARGETS', st(8.5, NAVY, font=B())), Spacer(1, 4)]
    for lab, txt in r.get('targets', []):
        targ += [Paragraph((f"<b>{esc(lab)}:</b> " if lab else '') + esc(txt), st(9.8, INK, 13)), Spacer(1, 3)]
    t = Table([[_box(work, GREEN_SOFT, 10, half), _box(targ, NAVY_SOFT, 10, half)]], colWidths=[half + 6, half + 6])
    t.keepWithNext = False
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (0, 0), 6), ('RIGHTPADDING', (1, 0), (1, 0), 0),
                           ('LEFTPADDING', (1, 0), (1, 0), 6), ('TOPPADDING', (0, 0), (-1, -1), 0),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    p2 += [t, Spacer(1, 10)]
    if r.get('challenge'):
        p2 += [KeepTogether([Paragraph('INDEPENDENT REWRITING CHALLENGE', st(8.5, ORANGE_TXT, font=B())), Spacer(1, 3),
                             Paragraph(esc(r['challenge']), body)])]
    # flows on from the priorities (no forced page breaks, so no half-empty pages)
    return [CondPageBreak(300), *p1, CondPageBreak(200), *p2, Spacer(1, 20)]
