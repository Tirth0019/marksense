"""School cut-offs on the parent report: the student's total against the published Year 7 entry cut-offs.

Drawn straight onto the PDF canvas (crisp, in the report's font), used by both report styles:
  config/school_cutoffs.csv      the tiers (lowest cut-off in each tier + the schools in it)
  config/school_cutoff_list.csv  one row per school, for "which schools this score reaches"
The student's total is marked with an orange line and a compass; the class average with a dashed line.
"""
import os

from reportlab.lib.colors import HexColor, white

NAVY, ORANGE, ORANGE_TXT = '#243162', '#F5953E', '#B85F12'
INK, MUTED, FAINT, TRACK = '#1F2433', '#5F6676', '#8A90A0', '#EEF0F5'
SHADES = ['#243162', '#4C5A8F', '#8C97C2', '#C9CFE6', '#DDE1EF']   # top tier darkest
CAVEAT = ('Cut-offs: 2027 Year 7 entry, WA Department of Education Round 1, shown as a guide. The real test is '
          'scaled, so a mock total is not a prediction of the real result.')


def load_schools(config_dir):
    path = os.path.join(config_dir, 'school_cutoff_list.csv')
    if not os.path.exists(path):
        return []
    import csv
    with open(path, newline='', encoding='utf-8') as f:
        return sorted(({'school': r['school'], 'cutoff': float(r['cutoff'])} for r in csv.DictReader(f)),
                      key=lambda r: -r['cutoff'])


def sentence(a, schools, esc=lambda s: s):
    """One plain sentence on where this total sits among the schools."""
    first, total = esc(a['first']), round(a['total'])
    reached = [s for s in schools if total >= s['cutoff']]
    above = [s for s in schools if total < s['cutoff']]
    if not schools:
        return ''
    if not above:
        return f"<b>{first} scored {total}</b>, above every cut-off shown, including {esc(schools[0]['school'])}."
    nxt = above[-1]
    gap = nxt['cutoff'] - total
    if reached:
        n = len(reached)
        return (f"<b>{first} scored {total}</b>, above the cut-off for {n} of the {len(schools)} schools shown. "
                f"The next one up is {esc(nxt['school'])} ({nxt['cutoff']:g}), <b>{gap:.0f} marks</b> away.")
    return (f"<b>{first} scored {total}</b>. The nearest cut-off shown is {esc(nxt['school'])} "
            f"({nxt['cutoff']:g}), <b>{gap:.0f} marks</b> away.")


def compass(c, x, y, r=8):
    """A small compass: white face, orange ring, orange north needle, navy south needle."""
    c.saveState()
    c.setFillColor(white)
    c.setStrokeColor(HexColor(ORANGE))
    c.setLineWidth(1.4)
    c.circle(x, y, r, stroke=1, fill=1)
    k = r * 0.72
    p = c.beginPath()
    p.moveTo(x - k * 0.45, y - k * 0.45)
    p.lineTo(x + k * 0.7, y + k * 0.7)
    p.lineTo(x + k * 0.05, y - k * 0.2)
    p.close()
    c.setFillColor(HexColor(ORANGE))
    c.drawPath(p, stroke=0, fill=1)
    p = c.beginPath()
    p.moveTo(x + k * 0.45, y + k * 0.45)
    p.lineTo(x - k * 0.7, y - k * 0.7)
    p.lineTo(x - k * 0.05, y + k * 0.2)
    p.close()
    c.setFillColor(HexColor(NAVY))
    c.drawPath(p, stroke=0, fill=1)
    c.setFillColor(white)
    c.circle(x, y, 1.3, stroke=0, fill=1)
    c.restoreState()


def chart_height():
    return 104


def draw(c, x, top, w, a, tiers, font, bold):
    """The band chart, from top down. Returns the height used (chart_height())."""
    tiers = sorted(tiers, key=lambda t: -float(t['min_total']))
    edges = [float(t['min_total']) for t in tiers]
    total = a['total']
    lo = min(edges[-1] - 25, total - 12)
    hi = max(edges[0] + 15, total + 12)
    lo, hi = max(0, 5 * int(lo // 5)), min(400, 5 * int(-(-hi // 5)))
    bar_y, bar_h = top - 62, 26

    def X(v):
        return x + (min(max(v, lo), hi) - lo) / (hi - lo) * w

    c.saveState()
    c.setFillColor(HexColor(TRACK))
    c.rect(x, bar_y, X(edges[-1]) - x, bar_h, stroke=0, fill=1)
    if X(edges[-1]) - x > 70:
        c.setFont(font, 9)
        c.setFillColor(HexColor(MUTED))
        c.drawCentredString((x + X(edges[-1])) / 2, bar_y + 10, 'below the cut-offs')
    tops = [hi] + edges[:-1]
    for i, (t, upper) in enumerate(zip(tiers, tops)):
        x0, x1 = X(float(t['min_total'])), X(upper)
        c.setFillColor(HexColor(SHADES[min(i, len(SHADES) - 1)]))
        c.rect(x0, bar_y, x1 - x0, bar_h, stroke=0, fill=1)
        label = f"{float(t['min_total']):g}+"
        if x1 - x0 > 38:
            c.setFont(bold, 9.5)
            c.setFillColor(white if i < 2 else HexColor(NAVY))
            c.drawCentredString((x0 + x1) / 2, bar_y + 9.5, label)
    # axis
    c.setFont(font, 8.5)
    c.setFillColor(HexColor(FAINT))
    step = 10 if hi - lo <= 120 else 25
    v = step * int(-(-lo // step))
    while v <= hi:
        c.drawCentredString(X(v), bar_y - 34, f'{v:g}')
        v += step
    # class average
    if a.get('class_total') is not None:
        cx = X(a['class_total'])
        c.setStrokeColor(HexColor(MUTED))
        c.setLineWidth(1)
        c.setDash(3, 2)
        c.line(cx, bar_y - 4, cx, bar_y + bar_h + 4)
        c.setDash()
        c.setFont(font, 9)
        c.setFillColor(HexColor(MUTED))
        c.drawCentredString(min(max(cx, x + 50), x + w - 50), bar_y - 16, f"Class average: {a['class_total']:.0f}")
    # the student
    sx = X(total)
    c.setStrokeColor(HexColor(ORANGE))
    c.setLineWidth(2.6)
    c.line(sx, bar_y - 5, sx, bar_y + bar_h + 6)
    label = f"{a['first']}: {total:.0f}"
    c.setFont(bold, 11.5)
    tw = c.stringWidth(label, bold, 11.5) + 22
    lx = min(max(sx - tw / 2, x), x + w - tw)
    compass(c, lx + 8, bar_y + bar_h + 21, 7.5)
    c.setFillColor(HexColor(ORANGE_TXT))
    c.drawString(lx + 20, bar_y + bar_h + 17.5, label)
    c.restoreState()
    return chart_height()


def legend_rows(tiers):
    """[(label, schools)] top tier first, for a two-column list under the chart."""
    return [(f"{float(t['min_total']):g}+", t['schools'])
            for t in sorted(tiers, key=lambda t: -float(t['min_total']))]
