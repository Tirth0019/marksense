"""Draw the branded A4 answer sheet from layout.py.

    python3 make_sheet.py                      # -> omr_sheet.pdf (blank, for printing)
    python3 make_sheet.py --fill p.json --out filled.pdf   # pre-filled, for testing

A fill file is {"id": "123456", "answers": {"RC1": "A", "QR7": "C", ...}}.
Print at 100% / Actual size, never "Fit to page".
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
    "Use a dark pencil. Fill the bubble completely.",
    "To change an answer, erase it fully.",
    "Write and bubble your 6-digit student ID.",
    "Do not fold or mark the four corner squares.",
]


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
    for i, line in enumerate(INSTRUCTIONS):
        c.drawString(22 * mm, _y(71 + i * 4.6), f"\u2022 {line}")

    # Writing mark: written in by the marker, typed in by a tutor (not read by the scanner).
    # Sits between the instructions (end ~85 mm) and the answer headings (from ~95 mm),
    # left of the ID grid; tests/test_reader.py checks no bubble is near it.
    if settings.WRITING:
        c.setFont("Helvetica-Bold", 8)
        c.drawString(22 * mm, _y(91), f"{settings.WRITING['label']} mark (marker only):")
        c.rect(70 * mm, _y(92.4), 14 * mm, 5 * mm)
        c.setFont("Helvetica", 8)
        c.drawString(85.5 * mm, _y(91), f"/ {settings.WRITING['marks']:g}")
        c.setFont("Helvetica", 9)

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
    c.drawCentredString(L.PAGE_W / 2 * mm, _y(L.PAGE_H - 12),
                        f"{settings.CENTRE_WEBSITE}  \u00b7  Print at 100% / Actual size")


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
