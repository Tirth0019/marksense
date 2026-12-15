"""
Three more parent-report templates for the client to choose from (REPORT_STYLE = cards / letter / sidebar).
Same data and wording as the simple report (simple_report.prepare), same palette and font, different design:

  cards    "Dashboard": a navy hero with the total in a ring, four score tiles, everything else in rounded cards
  letter   "Letter": a personal letter to the parent on letterhead, with a short results appendix
  sidebar  "Scorecard": a navy sidebar with the student, total and contact details; a skills heat-grid beside it
"""
import math
import os

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, PageTemplate,
                                Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

try:
    from report_engine import cutoffs as cut
    from report_engine import generate_report as base
    from report_engine import simple_report as sr
    from report_engine.rules import MIN_Q
except ImportError:
    import cutoffs as cut
    import generate_report as base
    import simple_report as sr
    from rules import MIN_Q

NAVY, ORANGE, BLUE = base.NAVY, base.ORANGE, base.BLUE
INK, MUTED, FAINT, LINE = sr.INK, sr.MUTED, sr.FAINT, sr.LINE
SEC_COL = {'Reading Comprehension': NAVY, 'Quantitative Reasoning': BLUE, 'Abstract Reasoning': ORANGE,
           'Writing': '#7E89B8'}
SHORT, st, esc, F, B = sr.SHORT, sr.st, sr.esc, sr.F, sr.B
STYLES = ('cards', 'letter', 'sidebar')


def card(content, width, bg='#FFFFFF', border=LINE, pad=14, top_col=None):
    t = Table([[content]], colWidths=[width])
    style = [('BACKGROUND', (0, 0), (-1, -1), HexColor(bg)), ('BOX', (0, 0), (-1, -1), 0.8, HexColor(border)),
             ('ROUNDEDCORNERS', [8, 8, 8, 8]), ('LEFTPADDING', (0, 0), (-1, -1), pad),
             ('RIGHTPADDING', (0, 0), (-1, -1), pad), ('TOPPADDING', (0, 0), (-1, -1), pad),
             ('BOTTOMPADDING', (0, 0), (-1, -1), pad)]
    if top_col:
        style.append(('LINEABOVE', (0, 0), (-1, 0), 4, HexColor(top_col)))
    t.setStyle(TableStyle(style))
    return t


def title(text, size=14, col=NAVY):
    p = Paragraph(f"<b>{esc(text)}</b>", st(size, col, size * 1.3))
    p.keepWithNext = True
    return p


def two_cols(left, right, width, gap=12, ratio=0.5):
    lw = (width - gap) * ratio
    t = Table([[left, '', right]], colWidths=[lw, gap, width - gap - lw])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 0),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return t


def skill_list(a, ar, sec, width, size=11):
    """A section's skills (QR: topics) as name, x/n and a thin bar under each."""
    rows = []
    for g in sorted([g for g in ar if g['section'] == sec], key=lambda g: (-g['pct'], -g['n'], g['label'])):
        lv = sr.level(g['pct'], g['n'])
        col = ORANGE if lv and lv[0] == 'NEEDS FOCUS' else SEC_COL[sec]
        rows.append([Paragraph(esc(g['label']), st(size, INK, size * 1.25)),
                     Paragraph(f"{g['right']}/{g['n']}", st(size, MUTED, size * 1.25, align=TA_RIGHT))])
        rows.append([sr.Bar(g['pct'] / 100, width - 2, col, 4), ''])
    t = Table(rows, colWidths=[width - 40, 40])
    t.setStyle(TableStyle([('SPAN', (0, i), (1, i)) for i in range(1, len(rows), 2)] +
                          [('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('TOPPADDING', (0, 0), (-1, -1), 1), ('BOTTOMPADDING', (0, 0), (-1, -1), 1)] +
                          [('BOTTOMPADDING', (0, i), (-1, i), 3) for i in range(1, len(rows), 2)]))
    return t


def plan_rows(tasks, width, size=11.5, col=INK, num_filled=True):
    rows = [[sr.Number(n, filled=num_filled), Paragraph(f"<b>{esc(t)}.</b> {esc(body)}", st(size, col, size * 1.4))]
            for n, (t, body) in enumerate(tasks, 1)]
    t = Table(rows, colWidths=[26, width - 26])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 3),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    return t


def booklet_button(url, w=200):
    link = f"<link href='{esc(url)}' color='{NAVY}'><b>Open the free booklet  →</b></link>" if url else ''
    btn = Table([[Paragraph(link, st(11.5, NAVY, 14))]], colWidths=[w])
    btn.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), HexColor(ORANGE)), ('ROUNDEDCORNERS', [12, 12, 12, 12]),
                             ('LEFTPADDING', (0, 0), (-1, -1), 14), ('TOPPADDING', (0, 0), (-1, -1), 6),
                             ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
    btn.hAlign = 'LEFT'
    return btn


def contact_lines(centre, size=11, col=INK):
    out = []
    for lab, k in (('Visit', 'address'), ('Call', 'phone'), ('Email', 'email'), ('Web', 'website')):
        if centre.get(k):
            out.append(Paragraph(f"<font color='{FAINT}'>{lab.upper()}</font>&nbsp;&nbsp; <b>{esc(centre[k])}</b>",
                                 st(size, col, size * 1.45)))
    return out


def footer(a, inp, left_margin, right_margin):
    centre = inp['centre']
    left = f"{centre.get('centre_name', '')} · {centre.get('website', '')}".strip(' ·')
    right = f"{inp['mock']} · {a['name']}"

    def draw(canv, doc):
        canv.saveState()
        canv.setFont(F(), 8)
        canv.setFillColor(HexColor(FAINT))
        canv.drawString(left_margin, 22, left)
        canv.drawRightString(A4[0] - right_margin, 22, right)
        canv.restoreState()
    return draw


# =====================================================================================
#  CARDS ("Dashboard")
# =====================================================================================
class Hero(Flowable):
    """Navy band: logo, title and the student on the left, the total in an orange ring on the right."""

    def __init__(self, a, inp, height=150):
        super().__init__()
        self.a, self.inp, self.h = a, inp, height

    def wrap(self, aw, ah):
        self.width = aw
        return aw, self.h

    def draw(self):
        c, a, inp, w, h = self.canv, self.a, self.inp, self.width, self.h
        centre = inp['centre']
        c.setFillColor(HexColor(NAVY))
        c.roundRect(0, 0, w, h, 12, stroke=0, fill=1)
        logo = os.path.join(base.HERE, centre.get('logo', ''))
        if os.path.exists(logo):
            c.setFillColor(white)
            c.roundRect(20, h - 52, 82, 36, 6, stroke=0, fill=1)
            c.drawImage(logo, 24, h - 49, 74, 30, preserveAspectRatio=True, mask='auto')
        c.setFillColor(HexColor('#B9C0DA'))
        c.setFont(F(), 10)
        c.drawString(20, h - 74, f"{inp['mock']} report · {inp['mock_info']['date']}")
        c.setFillColor(white)
        c.setFont(B(), 26)
        c.drawString(20, h - 104, a['name'])
        c.setFont(F(), 12)
        c.setFillColor(HexColor('#DDE1EF'))
        c.drawString(20, h - 124, f"{a['year']} · {centre.get('test_name', '')}")
        # total ring
        cx, cy, r = w - 82, h / 2, 56
        c.setStrokeColor(HexColor('#3A4677'))
        c.setLineWidth(11)
        c.circle(cx, cy, r, stroke=1, fill=0)
        frac = max(0.0, min(1.0, a['total'] / a['max_total']))
        c.setStrokeColor(HexColor(ORANGE))
        c.setLineCap(1)
        p = c.beginPath()
        p.arc(cx - r, cy - r, cx + r, cy + r, startAng=90, extent=-360 * frac)
        c.drawPath(p, stroke=1, fill=0)
        c.setFillColor(white)
        c.setFont(B(), 30)
        c.drawCentredString(cx, cy - 4, f"{a['total']:.0f}")
        c.setFont(F(), 10)
        c.setFillColor(HexColor('#B9C0DA'))
        c.drawCentredString(cx, cy - 20, f"out of {a['max_total']}")


def cards_story(a, inp, ar, focus, strengths, W):
    first = esc(a['first'])
    centre = inp['centre']
    out = [Hero(a, inp), Spacer(1, 12)]
    band = Paragraph(f"<font color='{FAINT}'>BAND</font>&nbsp;&nbsp;<b>{esc(a['band'])}</b>", st(12.5, '#A8540F', 16))
    out += [card([band, Spacer(1, 4), Paragraph(sr.summary(a, inp, ar), st(12, INK, 16.5))], W, '#FFF7EE', '#FCE3C8'),
            Spacer(1, 12)]
    out += [sr.score_tiles(a, inp, W, counts=False), Spacer(1, 12)]
    if a['show_cutoffs'] and inp.get('cutoffs'):
        out += [card([title('Where this sits', 13), Spacer(1, 6), sr.CutoffChart(a, inp['cutoffs']), Spacer(1, 2),
                      Paragraph(cut.sentence(a, inp.get('schools') or [], esc), st(11.5, INK, 15)), Spacer(1, 3),
                      Paragraph(cut.CAVEAT, st(9, FAINT, 12))], W), Spacer(1, 12)]
    out += [card([title('Every answer', 13), Spacer(1, 2),
                  Paragraph('Green = right, red = wrong, white = left blank.', st(11, MUTED, 14)), Spacer(1, 6),
                  sr.AnswerCircles(a, inp['sections'])], W), Spacer(1, 12)]
    # skills: Reading and Abstract on the left, Quantitative topics on the right
    colw = (W - 12) / 2

    def skill_card(sec):
        return card([Paragraph(f"<b>{sec}</b>", st(11.5, SEC_COL[sec] if sec != 'Abstract Reasoning' else '#A8540F', 14)),
                     Paragraph('by topic' if sec == sr.QR else 'by skill', st(9, FAINT, 12)), Spacer(1, 6),
                     skill_list(a, ar, sec, colw - 24, 11)], colw, pad=12)
    secs = [s for s, _ in inp['sections']]
    left = [skill_card(s) for s in secs if s != sr.QR]
    left = [left[0], Spacer(1, 12), *left[1:]]
    head = Paragraph('<b>Skills and topics</b>', st(15, NAVY, 19, after=8))
    head.keepWithNext = True
    out += [head, two_cols(left, skill_card(sr.QR), W), Spacer(1, 12)]
    # strengths / focus
    s_items = [Paragraph(f"<font color='#2E9E5B'>●</font>&nbsp; {esc(g['label'])} "
                         f"<font color='{MUTED}'>{g['right']}/{g['n']}</font>", st(11.5, INK, 16)) for g in strengths] \
        or [Paragraph('Building up: no area at 70% yet.', st(11.5, MUTED))]
    f_items = [Paragraph(f"<font color='{ORANGE}'>●</font>&nbsp; {esc(g['label'])} "
                         f"<font color='{MUTED}'>{g['right']}/{g['n']}</font>", st(11.5, INK, 16)) for g in focus]
    cw = (W - 12) / 2
    out += [two_cols(card([title('Strengths', 13, '#1F7A45'), Spacer(1, 6), *s_items], cw, '#F1FAF4', '#CDEBD8'),
                     card([title('Focus areas', 13, '#A8540F'), Spacer(1, 6), *f_items], cw, '#FFF7EE', '#FCE3C8'), W),
            Spacer(1, 12)]
    # writing
    d = a['writing_detail'] or {}
    crit = [x for x in d.get('criteria', []) if x[1] is not None]
    if crit:
        right = [Paragraph(f"<b>{a['scores']['Writing']:g}</b><font size=11 color='{FAINT}'> / 100</font>", st(26, NAVY, 30)),
                 Spacer(1, 6)]
        for lab, k in (('What went well', 'strength'), ('Next step', 'next')):
            if d.get(k):
                right += [Paragraph(f"<b>{lab}</b>", st(11, NAVY, 14)), Paragraph(esc(d[k]), st(11.5, INK, 15.5)), Spacer(1, 6)]
        out += [KeepTogether(card([title('Writing', 13), two_cols(sr.radar_image(crit, 220), right, W - 28, 10, 0.55)], W)),
                Spacer(1, 12)]
    # focus details + plan
    if focus:
        items = []
        for n, g in enumerate(focus, 1):
            txt = [f"<b>{esc(g['label'])}</b> <font color='{MUTED}'>· {SHORT[g['section']]} · {g['right']} of {g['n']} right</font>"]
            if g['description']:
                txt.append(f"<font color='{MUTED}'>{esc(g['description'])}</font>")
            if g['tip']:
                txt.append(f"<b>How to practise:</b> {esc(g['tip'])}")
            items.append([sr.Number(n), Paragraph('<br/>'.join(txt), st(11.5, INK, 16))])
        t = Table(items, colWidths=[26, W - 54])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 8), ('LINEBELOW', (0, 0), (-1, -2), 0.5, HexColor(LINE))]))
        out += [KeepTogether(card([title(f"What {a['first']} should work on", 13), Spacer(1, 6), t], W)), Spacer(1, 12)]
    tasks = sr.plan(a, inp, focus)
    if tasks:
        out += [KeepTogether(card([Paragraph(f"<b>{first}'s plan for this week</b>", st(13, '#FFFFFF', 17)), Spacer(1, 8),
                                   plan_rows(tasks, W - 28, 11.5, '#E8EBF5')], W, NAVY, NAVY)), Spacer(1, 12)]
    # booklet + about
    text = (centre.get('booklet_text') or '').replace('{first}', first)
    about = [Paragraph(f"<font color='{ORANGE}'>●</font>&nbsp; {esc(centre[k])}", st(11, INK, 15, after=3))
             for k in ('about_1', 'about_2', 'about_3', 'about_4', 'about_5') if centre.get(k)]
    out += [KeepTogether([two_cols(
        card([Paragraph('FREE FOR YOU', st(8.5, '#A8540F', font=B())), Spacer(1, 2),
              Paragraph(f"<b>{esc(centre.get('booklet_title', 'Tips booklet'))}</b>", st(14, NAVY, 18)), Spacer(1, 4),
              Paragraph(text, st(11, INK, 15)), Spacer(1, 8), booklet_button(centre.get('booklet_url', ''), 190)],
             (W - 12) * 0.45, '#FFF7EE', '#FCE3C8'),
        card([title(f"About {centre.get('centre_name', '')}", 13), Spacer(1, 6), *about, Spacer(1, 6),
              *contact_lines(centre, 10)], (W - 12) * 0.55), W, 12, 0.45)])]
    return out


# =====================================================================================
#  LETTER
# =====================================================================================
def letterhead(a, inp):
    centre = inp['centre']
    logo = os.path.join(base.HERE, centre.get('logo', ''))
    from reportlab.platypus import Image
    img = Image(logo, width=110, height=50, kind='proportional') if os.path.exists(logo) else ''
    right = [Paragraph(f"<b>{esc(centre.get('centre_name', ''))}</b>", st(13, NAVY, 16, align=TA_RIGHT)),
             Paragraph(esc(centre.get('address', '').split(' · ')[0]), st(10, MUTED, 13, align=TA_RIGHT)),
             Paragraph(f"{esc(centre.get('phone', ''))} · {esc(centre.get('email', ''))}", st(10, MUTED, 13, align=TA_RIGHT)),
             Paragraph(esc(centre.get('website', '')), st(10, MUTED, 13, align=TA_RIGHT))]
    return img, right


def letter_story(a, inp, ar, focus, strengths, W):
    first, centre = esc(a['first']), inp['centre']
    img, right = letterhead(a, inp)
    t = Table([[img, right]], colWidths=[W * 0.4, W * 0.6])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('LINEBELOW', (0, 0), (-1, 0), 2, HexColor(ORANGE)),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 12)]))
    body = st(12, INK, 18, after=10)
    out = [t, Spacer(1, 22),
           Paragraph(esc(inp['mock_info']['date']), st(11.5, MUTED, 15)), Spacer(1, 12),
           Paragraph(f"<b>{esc(a['name'])} · {esc(a['year'])} · {esc(inp['mock'])} results</b>", st(13, NAVY, 17)),
           Spacer(1, 14), Paragraph(f"Dear parent of {first},", body)]
    secs = [(s, a['scores'][s]) for s, _ in inp['sections']]
    best, worst = max(secs, key=lambda t: t[1]), min(secs, key=lambda t: t[1])
    out.append(Paragraph(
        f"Thank you for bringing {first} to {esc(inp['mock'])}. {first} scored <b>{a['total']:.0f} out of "
        f"{a['max_total']}</b>, which puts {first} in our <b>{esc(a['band'])}</b> band. The strongest section was "
        f"{best[0]} and the one with most to gain is {worst[0]}.", body))
    # results table
    rows = [[Paragraph(x, st(9, FAINT, font=B(), align=al)) for x, al in
             (('SECTION', 0), ('RIGHT', TA_RIGHT), ('WRONG', TA_RIGHT), ('BLANK', TA_RIGHT), ('SCORE', TA_RIGHT))]]
    for sec, _ in inp['sections']:
        k = a['counts'][sec]
        rows.append([Paragraph(sec, st(12, INK, 15)), *[Paragraph(str(k[x]), st(12, INK, 15, align=TA_RIGHT))
                                                        for x in ('right', 'wrong', 'blank')],
                     Paragraph(f"<b>{a['scores'][sec]:.0f}</b> / 100", st(12, NAVY, 15, align=TA_RIGHT))])
    rows.append([Paragraph('Writing', st(12, INK, 15)), '', '', '',
                 Paragraph(f"<b>{a['scores']['Writing']:g}</b> / 100", st(12, NAVY, 15, align=TA_RIGHT))])
    rows.append([Paragraph('<b>Total</b>', st(12, NAVY, 15)), '', '', '',
                 Paragraph(f"<b>{a['total']:.0f}</b> / {a['max_total']}", st(12, NAVY, 15, align=TA_RIGHT))])
    rt = Table(rows, colWidths=[W - 280, 60, 60, 60, 100])
    rt.setStyle(TableStyle([('LINEBELOW', (0, 0), (-1, 0), 0.9, HexColor(NAVY)), ('LINEBELOW', (0, 1), (-1, -3), 0.5, HexColor(LINE)),
                            ('LINEABOVE', (0, -1), (-1, -1), 0.9, HexColor(NAVY)), ('BACKGROUND', (0, -1), (-1, -1), HexColor('#F3F4F9')),
                            ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                            ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4)]))
    out += [rt, Spacer(1, 16)]
    if a['show_cutoffs'] and inp.get('cutoffs'):
        out += [Paragraph(cut.sentence(a, inp.get('schools') or [], esc) + ' The chart shows where this sits against '
                          'the published school cut-offs.', body),
                sr.CutoffChart(a, inp['cutoffs']), Spacer(1, 2), Paragraph(cut.CAVEAT, st(9, FAINT, 12)), Spacer(1, 14)]
    if strengths:
        names = [f"{esc(g['label'])} ({g['right']}/{g['n']})" for g in strengths]
        joined = ', '.join(names[:-1]) + (' and ' if len(names) > 1 else '') + names[-1]
        out.append(Paragraph(f"<b>What {first} did well.</b> {first} was strongest in {joined}.", body))
    if focus:
        out.append(Paragraph(f"<b>Where {first} can gain the most.</b> Three areas stood out:", body))
        for n, g in enumerate(focus, 1):
            txt = f"<b>{esc(g['label'])}</b> ({SHORT[g['section']]}, {g['right']} of {g['n']} right). "
            if g['description']:
                txt += f"{esc(g['description'])} "
            if g['tip']:
                txt += f"<i>At home:</i> {esc(g['tip'])}"
            out.append(Table([[sr.Number(n), Paragraph(txt, st(12, INK, 17))]], colWidths=[26, W - 26],
                             style=[('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                    ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]))
        out.append(Spacer(1, 6))
    d = a['writing_detail'] or {}
    crit = [x for x in d.get('criteria', []) if x[1] is not None]
    if crit:
        marks = ', '.join(f"{esc(lab.split(' and ')[0].lower())} {m:g}/{t:g}" for lab, m, t in crit)
        txt = f"<b>Writing.</b> {first}'s writing scored {a['scores']['Writing']:g} out of 100 ({marks})."
        if d.get('strength'):
            txt += f" What went well: {esc(d['strength'])}"
        if d.get('next'):
            txt += f" Next step: {esc(d['next'])}"
        out.append(Paragraph(txt, body))
    tasks = sr.plan(a, inp, focus)
    if tasks:
        out += [Paragraph(f"<b>This week, please try:</b>", body), plan_rows(tasks, W, 12, INK), Spacer(1, 8)]
    url = centre.get('booklet_url', '')
    out += [Paragraph(f"If you have any questions about {first}'s results, please call us on {esc(centre.get('phone', ''))} "
                      f"or reply to this email. We are always happy to talk it through.", body),
            Spacer(1, 6), Paragraph('Warm regards,', body),
            Paragraph(f"<b>The {esc(centre.get('centre_name', ''))} team</b>", st(12, NAVY, 16)), Spacer(1, 18)]
    ps = card([Paragraph(f"<b>P.S.</b> We have put together a free <b>{esc(centre.get('booklet_title', 'tips booklet'))}</b> "
                         f"for {first}. " + (centre.get('booklet_text') or '').replace('{first}', first), st(12, INK, 17)),
               Spacer(1, 8), booklet_button(url, 190)], W, '#FFF7EE', '#FCE3C8')
    out += [KeepTogether(ps)]
    # appendix
    out += [CondPageBreak(400), Spacer(1, 18), sr.Label('Appendix: detailed results'), Spacer(1, 8),
            Paragraph('Every answer: green = right, red = wrong, white = left blank.', st(11, MUTED, 14)), Spacer(1, 4),
            sr.AnswerCircles(a, inp['sections']), Spacer(1, 14)]
    colw = (W - 24) / 3
    cols = [[Paragraph(f"<b>{sec}</b>", st(11, NAVY, 14)), Spacer(1, 6), skill_list(a, ar, sec, colw, 10.5)]
            for sec, _ in inp['sections']]
    t = Table([cols], colWidths=[colw + 12, colw + 12, colw])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    out += [t]
    return out


# =====================================================================================
#  SIDEBAR ("Scorecard")
# =====================================================================================
SIDE = 178


def sidebar_page(a, inp):
    centre = inp['centre']

    def draw(canv, doc):
        c = canv
        H = A4[1]
        c.saveState()
        c.setFillColor(HexColor(NAVY))
        c.rect(0, 0, SIDE, H, stroke=0, fill=1)
        logo = os.path.join(base.HERE, centre.get('logo', ''))
        if os.path.exists(logo):
            c.setFillColor(white)
            c.roundRect(20, H - 74, 138, 52, 8, stroke=0, fill=1)
            c.drawImage(logo, 26, H - 70, 126, 44, preserveAspectRatio=True, mask='auto')
        x = 22

        def lab(text, y):
            t = c.beginText(x, y)
            t.setFont(F(), 7.5)
            t.setCharSpace(1.4)
            t.setFillColor(HexColor('#9EA6C6'))
            t.textLine(text.upper())
            c.drawText(t)
            sr._nospace(c)
        if doc.page == 1:
            lab('Student', H - 112)
            c.setFillColor(white)
            name = a['name']
            size = 16
            while c.stringWidth(name, B(), size) > SIDE - 40 and size > 10:
                size -= 0.5
            c.setFont(B(), size)
            c.drawString(x, H - 130, name)
            c.setFont(F(), 11)
            c.setFillColor(HexColor('#DDE1EF'))
            c.drawString(x, H - 146, f"{a['year']} · {inp['mock']}")
            c.drawString(x, H - 161, inp['mock_info']['date'])
            lab('Total', H - 196)
            c.setFillColor(white)
            c.setFont(B(), 40)
            c.drawString(x, H - 236, f"{a['total']:.0f}")
            c.setFont(F(), 12)
            c.setFillColor(HexColor('#B9C0DA'))
            c.drawString(x + c.stringWidth(f"{a['total']:.0f}", B(), 40) + 4, H - 236, f"/ {a['max_total']}")
            p = sr.Paragraph(f"<b>{esc(a['band'])}</b>", st(11, NAVY, 13.5))
            w_, h_ = p.wrap(SIDE - 60, 100)
            c.setFillColor(HexColor(ORANGE))
            c.roundRect(x, H - 262 - h_, SIDE - 44, h_ + 12, 6, stroke=0, fill=1)
            p.drawOn(c, x + 8, H - 256 - h_)
            y = H - 300 - h_
            lab('Sections', y)
            y -= 18
            for sec in [s for s, _ in inp['sections']] + ['Writing']:
                c.setFont(F(), 10.5)
                c.setFillColor(HexColor('#DDE1EF'))
                c.drawString(x, y, SHORT[sec])
                c.setFont(B(), 12)
                c.setFillColor(white)
                c.drawRightString(SIDE - 22, y, f"{a['scores'][sec]:.0f}")
                c.setFillColor(HexColor('#3A4677'))
                c.roundRect(x, y - 9, SIDE - 44, 4, 2, stroke=0, fill=1)
                c.setFillColor(HexColor(ORANGE if sec == 'Writing' else '#8FA2E8' if sec == sr.QR else '#C9D0EC'))
                c.roundRect(x, y - 9, max(4, (SIDE - 44) * a['scores'][sec] / 100), 4, 2, stroke=0, fill=1)
                y -= 32
            lab('Contact us', 150)
            yy = 132
            for k in ('phone', 'email', 'website'):
                if centre.get(k):
                    c.setFont(F(), 9.5)
                    c.setFillColor(HexColor('#DDE1EF'))
                    c.drawString(x, yy, centre[k])
                    yy -= 15
            addr = centre.get('address', '').split(' · ')[0]
            pa = sr.Paragraph(esc(addr), st(9, '#B9C0DA', 12))
            _, ha = pa.wrap(SIDE - 40, 100)
            pa.drawOn(c, x, yy - ha + 6)
        else:
            lab('Student', H - 112)
            c.setFillColor(white)
            c.setFont(B(), 13)
            c.drawString(x, H - 130, a['name'])
            c.setFont(F(), 10.5)
            c.setFillColor(HexColor('#DDE1EF'))
            c.drawString(x, H - 146, f"{inp['mock']} · {a['total']:.0f} / {a['max_total']}")
        c.setFont(F(), 8)
        c.setFillColor(HexColor(FAINT))
        c.drawRightString(A4[0] - 34, 22, f"{inp['mock']} report · {a['name']} · page {doc.page}")
        c.restoreState()
    return draw


class HeatGrid(Flowable):
    """Every skill (QR: topic) as a tile coloured by how much was right. One per section, so pages can break between."""

    def __init__(self, ar, sections, cols=3, tile_h=40):
        super().__init__()
        self.ar, self.sections, self.cols, self.th = ar, sections, cols, tile_h

    def _rows(self):
        out = []
        for sec, _ in self.sections:
            items = sorted([g for g in self.ar if g['section'] == sec], key=lambda g: (-g['pct'], g['label']))
            out.append((sec, items))
        return out

    def wrap(self, aw, ah):
        self.width = aw
        h = 0
        for _, items in self._rows():
            h += 18 + math.ceil(len(items) / self.cols) * (self.th + 5) + 8
        self.h = h
        return aw, h

    def draw(self):
        c = self.canv
        y = self.h
        gap = 5
        tw = (self.width - gap * (self.cols - 1)) / self.cols
        for sec, items in self._rows():
            y -= 13
            c.setFont(B(), 10.5)
            c.setFillColor(HexColor(NAVY))
            c.drawString(0, y, sec + ('  · by topic' if sec == sr.QR else ''))
            y -= 5
            for i, g in enumerate(items):
                col, row = i % self.cols, i // self.cols
                x0 = col * (tw + gap)
                y0 = y - (row + 1) * (self.th + gap) + gap
                lv = sr.level(g['pct'], g['n'])
                bg, fg = ('#F1F2F6', MUTED) if lv is None else \
                    {'STRONG': ('#DFF2E6', '#1F7A45'), 'BUILDING': ('#FDF3D7', '#8A5A00'),
                     'NEEDS FOCUS': ('#FDE6D3', '#A8540F')}[lv[0]]
                c.setFillColor(HexColor(bg))
                c.roundRect(x0, y0, tw, self.th, 6, stroke=0, fill=1)
                name = g['label']
                c.setFont(B(), 9.5)
                while c.stringWidth(name, B(), 9.5) > tw - 12 and len(name) > 4:
                    name = name[:-2].rstrip() + '…' if not name.endswith('…') else name[:-3].rstrip() + '…'
                c.setFillColor(HexColor(INK))
                c.drawString(x0 + 7, y0 + self.th - 15, name)
                c.setFont(B(), 12)
                c.setFillColor(HexColor(fg))
                c.drawString(x0 + 7, y0 + 7, f"{g['right']}/{g['n']}")
                c.setFont(F(), 8)
                c.drawRightString(x0 + tw - 7, y0 + 8, (lv[0].title() if lv else 'few questions'))
            y -= math.ceil(len(items) / self.cols) * (self.th + gap) + 8


def sidebar_story(a, inp, ar, focus, strengths, W):
    first, centre = esc(a['first']), inp['centre']
    out = [Paragraph(f"<b>{esc(inp['mock'])} scorecard</b>", st(22, NAVY, 26)), Spacer(1, 4),
           Paragraph(sr.summary(a, inp, ar), st(11.5, INK, 16)), Spacer(1, 14)]
    if a['show_cutoffs'] and inp.get('cutoffs'):
        out += [sr.Label('Where this sits'), Spacer(1, 4), sr.CutoffChart(a, inp['cutoffs']), Spacer(1, 2),
                Paragraph(cut.sentence(a, inp.get('schools') or [], esc), st(11, INK, 15)), Spacer(1, 2),
                Paragraph(cut.CAVEAT, st(8.5, FAINT, 11)), Spacer(1, 12)]
    out += [KeepTogether([sr.Label('Question by question'), Spacer(1, 6),
                          sr.AnswerCircles(a, inp['sections'], r=3.0, lab_w=64)]), Spacer(1, 12)]
    out += [sr.Label('Skills at a glance'), Spacer(1, 4),
            sr.KeepNextPara('Green = strong (70%+), yellow = building, orange = needs focus, grey = too few questions to judge.',
                            st(10, MUTED, 13)), sr.KeepNext(6),
            *[HeatGrid(ar, [s_]) for s_ in inp['sections']], Spacer(1, 10)]
    d = a['writing_detail'] or {}
    crit = [x for x in d.get('criteria', []) if x[1] is not None]
    if crit:
        right = []
        for lab, m, t in crit:
            right.append(Paragraph(f"{esc(lab)} <b>{m:g}</b><font color='{FAINT}'>/{t:g}</font>", st(10.5, INK, 14)))
        for lab, k in (('Went well', 'strength'), ('Next step', 'next')):
            if d.get(k):
                right += [Spacer(1, 4), Paragraph(f"<b>{lab}:</b> {esc(d[k])}", st(10.5, INK, 14))]
        out += [KeepTogether([sr.Label(f"Writing · {a['scores']['Writing']:g} / 100"), Spacer(1, 4),
                              two_cols(sr.radar_image(crit, 170), right, W, 8, 0.48)]), Spacer(1, 12)]
    if focus:
        rows = []
        for n, g in enumerate(focus, 1):
            txt = f"<b>{esc(g['label'])}</b> <font color='{MUTED}'>({SHORT[g['section']]}, {g['right']}/{g['n']})</font>"
            if g['tip']:
                txt += f"<br/>{esc(g['tip'])}"
            rows.append([sr.Number(n), Paragraph(txt, st(11, INK, 15))])
        t = Table(rows, colWidths=[24, W - 24])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
        out += [KeepTogether([sr.Label('Work on next'), Spacer(1, 6), t]), Spacer(1, 8)]
    tasks = sr.plan(a, inp, focus)
    if tasks:
        out += [KeepTogether([sr.Label("This week's plan"), Spacer(1, 6), plan_rows(tasks, W, 11)]), Spacer(1, 10)]
    text = (centre.get('booklet_text') or '').replace('{first}', first)
    about = [Paragraph(f"<font color='{ORANGE}'>●</font>&nbsp; {esc(centre[k])}", st(10.5, INK, 14, after=2))
             for k in ('about_1', 'about_2', 'about_3', 'about_4', 'about_5') if centre.get(k)]
    out += [KeepTogether([card([Paragraph('FREE FOR YOU', st(8.5, '#F7B979', font=B())),
                                Paragraph(f"<b>{esc(centre.get('booklet_title', 'Tips booklet'))}</b>", st(14, '#FFFFFF', 18)),
                                Spacer(1, 3), Paragraph(text, st(10.5, '#DDE1EF', 14.5)), Spacer(1, 8),
                                booklet_button(centre.get('booklet_url', ''), 180)], W, NAVY, NAVY),
                          Spacer(1, 10), sr.Label(f"About {centre.get('centre_name', '')}"), Spacer(1, 6), *about])]
    return out


# =====================================================================================
#  ENTRY POINT
# =====================================================================================
def build_report(student_id, mock, responses_path, inp=None, path=None, show_cutoffs=None, style='cards', **kw):
    a, inp, ar, focus, strengths = sr.prepare(student_id, mock, responses_path, inp, show_cutoffs, **kw)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    meta = dict(title=f"{a['name']} - {mock} report", author=inp['centre'].get('centre_name', ''))
    if style == 'sidebar':
        left, right = SIDE + 26, 34
        doc = BaseDocTemplate(path, pagesize=A4, leftMargin=left, rightMargin=right, topMargin=36, bottomMargin=40, **meta)
        frame = Frame(left, 40, A4[0] - left - right, A4[1] - 76, id='main', leftPadding=0, rightPadding=0,
                      topPadding=0, bottomPadding=0)
        doc.addPageTemplates([PageTemplate(id='side', frames=[frame], onPage=sidebar_page(a, inp))])
        doc.build(sidebar_story(a, inp, ar, focus, strengths, A4[0] - left - right))
        return path
    mg = 40 if style == 'cards' else 56
    W = A4[0] - 2 * mg
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=mg, rightMargin=mg, topMargin=36 if style == 'cards' else 44,
                            bottomMargin=40, **meta)
    story = cards_story if style == 'cards' else letter_story
    foot = footer(a, inp, mg, mg)
    doc.build(story(a, inp, ar, focus, strengths, W), onFirstPage=foot, onLaterPages=foot)
    return path
