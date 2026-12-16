"""Draw the branded A4 answer sheet from layout.py.

    python3 make_sheet.py                      # -> omr_sheet.pdf (blank, for printing)
    python3 make_sheet.py --fill p.json --out filled.pdf   # pre-filled, for testing

A fill file is {"id": "123", "answers": {"RC1": "A", "QR7": "C", ...}}.
Print at 100% / Actual size, never "Fit to page" (staff know this; it is no longer printed on the sheet).
"""
import argparse
import json
from pathlib import Path

from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

import layout as L
import settings

TITLE = "Mock Test Answer Sheet"
INSTRUCTIONS = [
    ("Use a BLACK PEN only.", " Fill the bubble completely."),
    ("Mark only ONE answer", " for each question. Two answers score zero."),
    ("Pen cannot be erased:", " check before you mark."),
    ("Write and bubble", f" your {settings.ID_DIGITS}-digit student ID."),
    ("Do not fold", " or mark the four corner squares."),
]
# "How to mark" examples, right of the Student ID grid. Kept well clear of every bubble the
# reader looks at (tests/test_reader.py checks the sheet still reads).
EX_LEFT, EX_TOP = 158.0, 41.0


def _y(y_mm: float) -> float:
    """layout uses top-left origin; reportlab uses bottom-left."""
    return (L.PAGE_H - y_mm) * mm


def draw(out, pages: list[dict] | None = None) -> None:
    """One page per entry. Entry: {"id": "123456", "name": "...", "answers": {...}}.
    No entries -> one blank sheet. `out` is a path or a binary file object."""
    c = canvas.Canvas(str(out) if isinstance(out, (str, Path)) else out,
                      pagesize=(L.PAGE_W * mm, L.PAGE_H * mm))
    c.setTitle(f"{settings.CENTRE_NAME} - {TITLE}")
    for page in pages or [{}]:
        _draw_page(c, page)
        c.showPage()
    c.save()


def _draw_page(c, fill: dict) -> None:
    filled_ids = fill.get("id", "")
    filled_ans = fill.get("answers", {})
    brand = HexColor(settings.BRAND_COLOUR)

    # Corner markers
    c.setFillColor(black)
    for cx, cy in L.marker_centres():
        s = L.MARKER_SIZE
        c.rect((cx - s / 2) * mm, _y(cy + s / 2), s * mm, s * mm, stroke=0, fill=1)

    # Header: the client's logo already carries name + tagline
    if settings.LOGO_FILE.exists():
        h = 20
        c.drawImage(str(settings.LOGO_FILE), 22 * mm, _y(22 + h), h * settings.LOGO_ASPECT * mm,
                    h * mm, preserveAspectRatio=True, mask="auto")
    else:
        c.setFillColor(brand)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(22 * mm, _y(28), settings.CENTRE_NAME)
    c.setFillColor(brand)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(22 * mm, _y(48), TITLE)

    # Name / date lines (+ printed name on personalised sheets)
    c.setFillColor(black)
    c.setFont("Helvetica", 9)
    if fill.get("name"):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(22 * mm, _y(57), f"Name: {fill['name']}   (ID {filled_ids})")
        c.setFont("Helvetica", 9)
    else:
        c.drawString(22 * mm, _y(57), "Name: ____________________________________")
    c.drawString(22 * mm, _y(64), "Test: ______________   Date: ______________")
    for i, (bold, rest) in enumerate(INSTRUCTIONS):
        y = _y(71 + i * 4.6)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(22 * mm, y, f"\u2022 {bold}")
        c.setFont("Helvetica", 9)
        c.drawString(22 * mm + c.stringWidth(f"\u2022 {bold}", "Helvetica-Bold", 9), y, rest)

    _how_to_mark(c)

    # Student ID grid
    c.setFont("Helvetica-Bold", 8)
    c.drawString(L.ID_LEFT * mm - 2 * mm, _y(L.ID_TOP - 9), "STUDENT ID")
    for col in range(settings.ID_DIGITS):
        bx = L.ID_LEFT + col * L.ID_COL_PITCH
        c.rect((bx - 2.6) * mm, _y(L.ID_TOP - 3.2), 5.2 * mm, 4.8 * mm)  # write-in box
        if col < len(filled_ids):
            c.setFont("Helvetica-Bold", 9)
            c.drawCentredString(bx * mm, _y(L.ID_TOP - 4.3), filled_ids[col])
    _bubbles(c, L.id_bubbles(), lambda b: filled_ids[int(b.group[2:])] == b.value
             if len(filled_ids) > int(b.group[2:]) else False)

    # Answer columns
    for s_idx, sec in enumerate(settings.SECTIONS):
        left = L.SECTION_LEFTS[s_idx]
        c.setFillColor(brand)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(left * mm, _y(L.ANS_TOP - 8), sec["label"].upper()[:26])
        c.setFillColor(black)
        c.setFont("Helvetica", 6)
        for o_idx, opt in enumerate(settings.OPTIONS):
            c.drawCentredString((left + L.QNUM_WIDTH + o_idx * L.OPT_PITCH) * mm,
                                _y(L.ANS_TOP - 4), opt)
        c.setFont("Helvetica", 7)
        for q in range(settings.QUESTIONS_PER_SECTION):
            c.drawRightString((left + L.QNUM_WIDTH - 3.5) * mm,
                              _y(L.ANS_TOP + q * L.ROW_PITCH + 1), str(q + 1))
    _bubbles(c, L.answer_bubbles(), lambda b: filled_ans.get(b.group) == b.value)

    c.setFillColor(black)
    c.setFont("Helvetica", 7)
    c.drawCentredString(L.PAGE_W / 2 * mm, _y(L.PAGE_H - 12), settings.CENTRE_WEBSITE)


def _how_to_mark(c) -> None:
    """One right way and four wrong ways to mark, drawn small (r 1.7 mm) so nothing reads them."""
    r = 1.7
    c.setStrokeColor(HexColor("#BBBBBB"))
    c.setLineWidth(0.6)
    c.roundRect((EX_LEFT - 3) * mm, _y(EX_TOP + 44), 47 * mm, 49 * mm, 2 * mm, stroke=1, fill=0)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(EX_LEFT * mm, _y(EX_TOP), "HOW TO MARK")
    rows = [("right", "Right: fill it in fully"), ("tick", "Wrong: tick"), ("cross", "Wrong: cross"),
            ("half", "Wrong: half filled"), ("two", "Wrong: two answers")]
    for i, (kind, text) in enumerate(rows):
        y = EX_TOP + 6 + i * 7.6
        good = kind == "right"
        for j in range(2 if kind == "two" else 1):
            cx = EX_LEFT + 2.2 + j * 4.6
            c.setLineWidth(0.5)
            c.setStrokeColor(black)
            c.setFillColor(black if good or kind == "two" else white)
            c.circle(cx * mm, _y(y), r * mm, stroke=1, fill=1)
            c.setLineWidth(1.1)
            if kind == "tick":
                p = c.beginPath()
                p.moveTo((cx - 1.2) * mm, _y(y)); p.lineTo((cx - 0.3) * mm, _y(y + 1.0))
                p.lineTo((cx + 1.4) * mm, _y(y - 1.3)); c.drawPath(p, stroke=1, fill=0)
            elif kind == "cross":
                c.line((cx - 1.1) * mm, _y(y - 1.1), (cx + 1.1) * mm, _y(y + 1.1))
                c.line((cx - 1.1) * mm, _y(y + 1.1), (cx + 1.1) * mm, _y(y - 1.1))
            elif kind == "half":
                c.setFillColor(black)
                c.wedge((cx - r) * mm, _y(y + r), (cx + r) * mm, _y(y - r), 90, 180, stroke=0, fill=1)
        label_x = EX_LEFT + (11.5 if kind == "two" else 7)
        mx, my = label_x + 1.0, y          # a drawn tick (right) or cross (wrong): no font needed
        c.setStrokeColor(HexColor("#1F7A45") if good else HexColor("#B3261E"))
        c.setLineWidth(1.3)
        if good:
            p = c.beginPath()
            p.moveTo((mx - 1.0) * mm, _y(my)); p.lineTo((mx - 0.2) * mm, _y(my + 0.9))
            p.lineTo((mx + 1.2) * mm, _y(my - 1.1)); c.drawPath(p, stroke=1, fill=0)
        else:
            c.line((mx - 0.9) * mm, _y(my - 0.9), (mx + 0.9) * mm, _y(my + 0.9))
            c.line((mx - 0.9) * mm, _y(my + 0.9), (mx + 0.9) * mm, _y(my - 0.9))
        c.setStrokeColor(black)
        c.setFillColor(black)
        c.setFont("Helvetica", 7.5)
        c.drawString((label_x + 3.2) * mm, _y(y + 1.0), text)
    c.setLineWidth(0.5)


def _bubbles(c, bubbles, is_filled) -> None:
    c.setLineWidth(0.5)
    for b in bubbles:
        filled = is_filled(b)
        c.setFillColor(black if filled else white)
        c.circle(b.x * mm, _y(b.y), L.BUBBLE_R * mm, stroke=1, fill=1)
        if not filled:
            c.setFillColor(HexColor("#C8C8C8"))
            c.setFont("Helvetica", 4.5)
            c.drawCentredString(b.x * mm, _y(b.y) - 1.6, b.value)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="omr_sheet.pdf")
    ap.add_argument("--fill", help="JSON fill pattern (testing only)")
    a = ap.parse_args()
    pages = [json.loads(Path(a.fill).read_text())] if a.fill else None
    draw(Path(a.out), pages)
    print(f"wrote {a.out}")
