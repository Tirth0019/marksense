"""Correction sheet PDF: every question a student got wrong (or left blank), with their answer,
the correct answer, the passage (the question bank's "unit") and the skill. One per student per mock."""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Flowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import marking
import settings
import storage

NAVY = colors.HexColor(settings.BRAND_COLOUR)
INK, MUTED, RULE = colors.HexColor("#1B2733"), colors.HexColor("#6B7785"), colors.HexColor("#E3E8EF")
PAGE_W = A4[0] - 30 * mm
BODY = ParagraphStyle("b", fontName="Helvetica", fontSize=8.5, leading=11, textColor=INK)
HEAD = ParagraphStyle("h", parent=BODY, fontName="Helvetica-Bold", fontSize=7.5, textColor=MUTED)
TITLE = ParagraphStyle("t", parent=BODY, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=NAVY)
SEC = ParagraphStyle("s", parent=BODY, fontName="Helvetica-Bold", fontSize=10, leading=14, textColor=NAVY)
# Ticked by the student when reviewing (her feedback: Careless / Knowledge gap / Reasoning)
MISTAKE_TYPES = ("Careless", "Knowledge gap", "Reasoning")


class TickBoxes(Flowable):
    """Three empty tick boxes, one per mistake type, stacked."""

    ROW = 11

    def wrap(self, avail_w, avail_h):
        self.width = avail_w
        return avail_w, self.ROW * len(MISTAKE_TYPES)

    def draw(self):
        c = self.canv
        for i, label in enumerate(MISTAKE_TYPES):
            y = (len(MISTAKE_TYPES) - 1 - i) * self.ROW + 1.5
            c.setStrokeColor(MUTED)
            c.setLineWidth(0.7)
            c.rect(0, y, 7.5, 7.5, stroke=1, fill=0)
            c.setFillColor(INK)
            c.setFont("Helvetica", 7.5)
            c.drawString(11, y + 1.2, label)


def _esc(text) -> str:
    return (str(text or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_corrections(result: dict, out_path: Path) -> Path:
    key = storage.load_key(result["test_id"])
    student = storage.load_students().get(result["student_id"], {})
    wrong = marking.wrong_answers(result, key)
    sc = marking.score(result, key)

    story = []
    if settings.LOGO_FILE.exists():
        logo = Image(str(settings.LOGO_FILE), width=14 * mm * settings.LOGO_ASPECT, height=14 * mm)
        logo.hAlign = "LEFT"
        story += [logo, Spacer(1, 4 * mm)]
    story += [Paragraph(f"Corrections · {_esc(key['title'])}", TITLE),
              Paragraph(f"{_esc(student.get('name', result['student_id']))} "
                        f"({_esc(result['student_id'])}) · {len(wrong)} question(s) to review", BODY),
              Paragraph("For each question, tick the mistake type once you have worked out why it was missed.", BODY),
              Spacer(1, 5 * mm)]
    if not wrong:
        story.append(Paragraph("Every question correct. Nothing to correct on this mock.", BODY))

    for sec in settings.SECTIONS:
        rows = [w for w in wrong if w["code"] == sec["code"]]
        s = sc["sections"][sec["code"]]
        if not rows:
            continue
        story += [Paragraph(f"{_esc(sec['label'])} <font color='#6B7785' size='8'>"
                            f"&nbsp;{s['text']} correct</font>", SEC), Spacer(1, 2 * mm)]
        ctx_label, ctx_field = sec.get("context", ("Passage", "unit"))
        data = [[Paragraph(h, HEAD) for h in ("Q", "Your answer", "Correct", ctx_label, "Skill", "Mistake type")]]
        for w in rows:
            given = ("two answers" if w["given"] == settings.MULTIPLE_MARK else w["given"]) if w["given"] else "blank"
            data.append([Paragraph(f"<b>{w['q']}</b>", BODY),
                         Paragraph(f"<font color='#C5221F'>{_esc(given)}</font>", BODY),
                         Paragraph(f"<font color='#1E8E3E'><b>{_esc(w['correct'])}</b></font>", BODY),
                         Paragraph(_esc(w.get(ctx_field)) or "-", BODY),
                         Paragraph(_esc(w["skill"]), BODY),
                         TickBoxes()])
        t = Table(data, colWidths=[8 * mm, 16 * mm, 14 * mm, PAGE_W - 136 * mm, 44 * mm, 54 * mm], repeatRows=1)
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, RULE),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3),
                               ("TOPPADDING", (0, 0), (-1, -1), 3),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        story += [t, Spacer(1, 5 * mm)]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=14 * mm, bottomMargin=14 * mm,
                      title=f"{key['title']} corrections", author=settings.CENTRE_NAME).build(story)
    return out_path
