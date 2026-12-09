"""Parent PDF report, styled after the layout the client sent.

  Header        logo + "MOCK TEST REPORT" pill, navy strip: student / test / batch / date
  Overall       rating band (from settings.BANDS) + one factual sentence
  Snapshot      one row per section: band pill, score, strongest / weakest skill
  Progress      numbered list across mocks + line chart (gaps for missed mocks)
  Strengths / Focus areas   two coloured boxes from the skill analysis (min-question rule)
  Recurring focus areas     skills weak in several mocks (only when there are some)
  Skills to work on         numbered, with the practice tip for each
  Momentum      short factual paragraph about the trend
All wording is generated from numbers only - nothing is claimed that the marks don't show.
"""
import io
import math
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # no screen on the server
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

import marking
import settings
import storage

NAVY = colors.HexColor(settings.BRAND_COLOUR)
ORANGE = colors.HexColor(settings.ACCENT_COLOUR)
INK = colors.HexColor("#1B2733")
MUTED = colors.HexColor("#6B7785")
RULE = colors.HexColor("#E3E8EF")
SOFT = colors.HexColor("#EEF2F7")
PAGE_W = A4[0] - 40 * mm

F, FB = "Helvetica", "Helvetica-Bold"
BODY = ParagraphStyle("body", fontName=F, fontSize=9.5, leading=14, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=8, leading=10, textColor=MUTED)
LABEL = ParagraphStyle("label", parent=BODY, fontName=FB, fontSize=7, leading=9,
                       textColor=MUTED)
STRONG = ParagraphStyle("strong", parent=BODY, fontName=FB)
BIG = ParagraphStyle("big", parent=BODY, fontName=FB, fontSize=18, leading=22, textColor=NAVY)
WHITE_LABEL = ParagraphStyle("wl", parent=LABEL, textColor=colors.HexColor("#9FB3C8"))
WHITE = ParagraphStyle("w", parent=STRONG, textColor=colors.white, fontSize=10)


def _spaced(text: str) -> str:
    """Letter-spaced caps like the client's sample; wide gap between words."""
    return "&nbsp;&nbsp;&nbsp;".join(" ".join(w) for w in text.upper().split())


def _section_title(text: str) -> Table:
    t = Table([[Paragraph(f'<font color="{settings.ACCENT_COLOUR}">&bull;</font>&nbsp;&nbsp;'
                          f'<b>{_spaced(text)}</b>', ParagraphStyle(
                              "st", parent=LABEL, textColor=NAVY, fontSize=7.5))]],
              colWidths=[PAGE_W])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                           ("TOPPADDING", (0, 0), (-1, -1), 14)]))
    return t


def _pill(text: str, bg: str, fg: str = "#1B2733") -> Table:
    width = stringWidth(text.upper(), FB, 7) + 14
    t = Table([[Paragraph(f"<b>{text.upper()}</b>", ParagraphStyle(
        "pill", parent=LABEL, textColor=colors.HexColor(fg), fontSize=7))]],
        colWidths=[width])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                           ("ROUNDEDCORNERS", [6, 6, 6, 6]),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                           ("TOPPADDING", (0, 0), (-1, -1), 2),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    t.hAlign = "LEFT"
    return t


def _first_name(full: str) -> str:
    return (full or "Your child").split()[0]


# ---------------------------------------------------------------- blocks
def _header(student: dict, key: dict, result: dict) -> list:
    logo = (Image(str(settings.LOGO_FILE), width=18 * mm * settings.LOGO_ASPECT,
                  height=18 * mm) if settings.LOGO_FILE.exists()
            else Paragraph(settings.CENTRE_NAME, BIG))
    pill = _pill("Mock test report", settings.HIGHLIGHT_COLOUR, settings.BRAND_COLOUR)
    pill.hAlign = "RIGHT"
    top = Table([[logo, pill]], colWidths=[PAGE_W * 0.6, PAGE_W * 0.4])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    cells = [("Student", student.get("name", result["student_id"])),
             ("Test", key["title"]),
             ("Batch", student.get("batch") or "-"),
             ("Date", _fmt_date(key.get("date")))]
    strip = Table([[[Paragraph(_spaced(k), WHITE_LABEL), Spacer(1, 2), Paragraph(v, WHITE)]
                    for k, v in cells]],
                  colWidths=[PAGE_W * f for f in (0.34, 0.24, 0.18, 0.24)])
    strip.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY),
                               ("ROUNDEDCORNERS", [6, 6, 6, 6]),
                               ("TOPPADDING", (0, 0), (-1, -1), 9),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                               ("LEFTPADDING", (0, 0), (-1, -1), 10),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [top, Spacer(1, 4 * mm), strip]


def _overall(name: str, sc: dict) -> list:
    band, _ = settings.band_for(sc["total"], sc["max_total"])
    # rank sections by share of their marks, so a 50-mark section compares fairly
    secs = sorted((s for s in sc["sections"].values() if s["scaled"] is not None),
                  key=lambda s: s["scaled"] / s["marks"], reverse=True)
    text = f"{name} scored <b>{sc['total']:g} out of {sc['max_total']:g}</b> on this mock."
    if secs:
        text += f" The strongest section was {secs[0]['label']} ({secs[0]['text']} correct)"
        if secs[-1]["scaled"] / secs[-1]["marks"] < secs[0]["scaled"] / secs[0]["marks"]:
            text += f", and the most room to grow is in {secs[-1]['label']} ({secs[-1]['text']})."
        else:
            text += "."
    if not sc["complete"]:
        missing = [s["label"] for s in sc["sections"].values() if s["scaled"] is None]
        if sc["writing"] and sc["writing"]["mark"] is None:
            missing.append(sc["writing"]["label"])
        text += f" <font color='#C5221F'>Not included yet: {', '.join(missing)}.</font>"
    left = [Paragraph(_spaced("Overall rating"), LABEL), Spacer(1, 3), Paragraph(band, BIG)]
    box = Table([[left, Paragraph(text, BODY)]], colWidths=[45 * mm, PAGE_W - 45 * mm])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT),
                             ("ROUNDEDCORNERS", [8, 8, 8, 8]),
                             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("TOPPADDING", (0, 0), (-1, -1), 12),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                             ("LEFTPADDING", (0, 0), (-1, -1), 12)]))
    return [_section_title("Overall rating"), Spacer(1, 3 * mm), box]


def _snapshot(sc: dict) -> list:
    rows = []
    for s in sc["sections"].values():
        if s["scaled"] is None:
            rows.append([Paragraph(f"<b>{s['label']}</b>", STRONG), Paragraph("Not marked on this mock.", SMALL)])
            continue
        band, colour = settings.band_for(s["scaled"], s["marks"])
        detail = f"{s['text']} correct &middot; {s['scaled']:g} / {s['marks']:g}"
        lines = [_pill(band, colour), Spacer(1, 4), Paragraph(detail, STRONG)]
        notes = []
        if s.get("strongest"):
            notes.append(f"Strongest skill: {s['strongest']}.")
        if s.get("weakest"):
            notes.append(f"Most marks lost in: {s['weakest']}.")
        if notes:
            lines.append(Paragraph(" ".join(notes), BODY))
        rows.append([Paragraph(f"<b>{s['label']}</b>", STRONG), lines])
    if w := sc["writing"]:
        if w["mark"] is None:
            cell = Paragraph("Not entered yet.", SMALL)
        else:
            band, colour = settings.band_for(w["mark"], w["marks"])
            cell = [_pill(band, colour), Spacer(1, 4),
                    Paragraph(f"{w['mark']:g} / {w['marks']:g} &middot; marked by your tutor", STRONG)]
        rows.append([Paragraph(f"<b>{w['label']}</b>", STRONG), cell])
    t = Table(rows, colWidths=[45 * mm, PAGE_W - 45 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 0), (-1, -2), 0.6, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 9),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    return [_section_title("Section snapshot"), t]


def _progress(student_id: str, test_id: str) -> tuple[list, list]:
    prog = marking.progress(student_id, up_to_test=test_id)
    sat = [r for r in prog if r["total"] is not None]
    block = [_section_title("Progress across mocks")]
    if len(sat) < 2:
        block += [Spacer(1, 3 * mm),
                  Paragraph("Progress will appear here after the next mock.", BODY)]
        return block, prog
    rows = []
    for i, r in enumerate(prog, 1):
        num = Table([[Paragraph(f"<b>{i}</b>", ParagraphStyle(
            "n", parent=LABEL, textColor=colors.white, alignment=1, fontSize=7))]],
            colWidths=[6.5 * mm], rowHeights=[6.5 * mm])
        num.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY),
                                 ("ROUNDEDCORNERS", [9.2, 9.2, 9.2, 9.2]),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("TOPPADDING", (0, 0), (-1, -1), 0),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        title = [Paragraph(_spaced(_fmt_date(r.get("date"))), SMALL),
                 Paragraph(f"<b>{r['title']}</b>", STRONG)]
        if r["total"] is None:
            score, change = Paragraph("Not sat", SMALL), ""
        else:
            score = Paragraph(f"<b>{r['total']:g}</b> / {settings.max_total():g}", BODY)
            change = "" if r["change"] is None else r["change"]
            if change != "":
                col = "#1E8E3E" if change > 0 else ("#C5221F" if change < 0 else "#6B7785")
                change = Paragraph(f'<font color="{col}"><b>{change:+g}</b></font>',
                                   ParagraphStyle("c", parent=BODY, alignment=TA_RIGHT))
        rows.append([num, title, score, change])
    t = Table(rows, colWidths=[10 * mm, PAGE_W - 65 * mm, 30 * mm, 25 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("LINEBELOW", (0, 0), (-1, -2), 0.6, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    block += [t, Spacer(1, 3 * mm), _chart(prog)]
    return block, prog


def _chart(rows) -> Image:
    ys = [r["total"] if r["total"] is not None else math.nan for r in rows]  # nan = gap
    fig, ax = plt.subplots(figsize=(6.6, 2.2), dpi=170)
    ax.plot(range(len(rows)), ys, marker="o", color=settings.BRAND_COLOUR, linewidth=2)
    ax.set_xticks(range(len(rows)), [r["title"] for r in rows], fontsize=7,
                  rotation=0 if len(rows) <= 6 else 30)
    ax.set_ylim(0, settings.max_total())
    ax.tick_params(axis="y", labelsize=7)
    ax.grid(axis="y", alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return Image(buf, width=PAGE_W, height=PAGE_W * 2.2 / 6.6)


def _strengths_focus(sc: dict) -> list:
    skills = sc["skills"]  # sorted weakest first; strong/weak need SKILL_MIN_QUESTIONS questions
    strong = [s for s in reversed(skills) if s["strong"]][:4]
    weak = [s for s in skills if s["weak"]][:4]

    def box(title, items, fg, bg, border, empty):
        content = [Paragraph(f"<b>{_spaced(title)}</b>", ParagraphStyle(
            "bt", parent=LABEL, textColor=colors.HexColor(fg))), Spacer(1, 4)]
        for s in items:
            content.append(Paragraph(
                f'<font color="{fg}">&bull;</font>&nbsp; {s["skill"]} '
                f'<font color="#6B7785">{s["text"]}</font>', BODY))
        if not items:
            content.append(Paragraph(empty, BODY))
        return content, bg, border

    cells = [box("Strengths", strong, "#1E8E3E", "#EEFAF1", "#BFE8CB",
                 "Keep practising to turn more skills into strengths."),
             box("Focus areas", weak, "#C2410C", "#FFF6EC", "#F9D7B5",
                 "No major gaps on this mock.")]
    t = Table([[cells[0][0], "", cells[1][0]]],
              colWidths=[PAGE_W / 2 - 2 * mm, 4 * mm, PAGE_W / 2 - 2 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (0, 0), colors.HexColor(cells[0][1])),
                           ("BACKGROUND", (2, 0), (2, 0), colors.HexColor(cells[1][1])),
                           ("BOX", (0, 0), (0, 0), 0.8, colors.HexColor(cells[0][2])),
                           ("BOX", (2, 0), (2, 0), 0.8, colors.HexColor(cells[1][2])),
                           ("TOPPADDING", (0, 0), (-1, -1), 10),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10)]))
    return [KeepTogether([_section_title("Strengths & focus areas"), Spacer(1, 3 * mm), t])]


def _recurring(prog: list) -> list:
    rec = marking.recurring_weaknesses(prog)[:3]
    if not rec:
        return []
    lines = [Paragraph(f'<font color="#C2410C">&bull;</font>&nbsp; <b>{r["skill"]}</b> '
                       f'<font color="#6B7785">weaker in {r["weak_in"]} of {r["mocks"]} mocks '
                       f'&middot; {r["text"]} overall</font>', BODY) for r in rec]
    return [KeepTogether([_section_title("Recurring focus areas"), Spacer(1, 3 * mm), *lines])]


def _skills_to_work_on(sc: dict) -> list:
    tips = storage.parent_tips()
    weak = [s for s in sc["skills"] if s["weak"]][:3]
    out = [_section_title("Skills to work on")]
    if not weak:
        msg = ("Every question correct. Excellent work." if all(s["pct"] == 100 for s in sc["skills"])
               else f"No skill fell below {settings.SKILL_WEAK_PCT}% on this mock "
                    f"(skills with fewer than {settings.SKILL_MIN_QUESTIONS} questions are not judged).")
        return out + [Spacer(1, 3 * mm), Paragraph(msg, BODY)]
    rows = []
    for i, s in enumerate(weak, 1):
        num = Paragraph(f'<font color="#C5221F"><b>{i}</b></font>',
                        ParagraphStyle("rn", parent=BODY, alignment=1))
        body = [Paragraph(f"<b>{s['skill'].upper()}</b> "
                          f'<font color="#6B7785">{s["text"]}</font>', STRONG)]
        if tip := tips.get(s["skill"]):
            body.append(Paragraph(tip, BODY))
        rows.append([num, body])
    t = Table(rows, colWidths=[10 * mm, PAGE_W - 10 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.6, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 8),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    return out + [t]


def _momentum(name: str, prog: list, sc: dict) -> list:
    sat = [r for r in prog if r["total"] is not None]
    if len(sat) < 2:
        text = (f"This is {name}'s first mock with us, so it sets the baseline. "
                "Each new mock will be compared against it on this report.")
    else:
        first, last = sat[0], sat[-1]
        diff = last["total"] - first["total"]
        best = max(sat, key=lambda r: r["total"])
        direction = ("up" if diff > 0 else "down") if diff else "level"
        text = (f"Across {len(sat)} mocks, {name}'s total has moved from {first['total']:g} "
                f"to {last['total']:g} ({direction}"
                f"{'' if not diff else f' {abs(diff):g} marks'}). "
                f"The best result so far is {best['total']:g} on {best['title']}. ")
        if weak := [s for s in sc["skills"] if s["weak"]][:2]:
            text += ("Regular practice on " + " and ".join(s["skill"] for s in weak)
                     + " is the quickest way to lift the next score.")
    return [KeepTogether([_section_title("Overall momentum"), Spacer(1, 3 * mm),
                          Paragraph(text, BODY)])]


def _fmt_date(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        d = date.fromisoformat(iso)
        return f"{d.day} {d:%b %Y}"  # no %-d: it fails on Windows
    except ValueError:
        return iso


def _footer(title: str):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#F7F9FB"))
        canvas.rect(0, 0, A4[0], 14 * mm, stroke=0, fill=1)
        canvas.setFont(F, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 6 * mm,
                          f"{settings.CENTRE_NAME} · {settings.CENTRE_TAGLINE} · "
                          f"{settings.CENTRE_WEBSITE}")
        canvas.drawRightString(A4[0] - 20 * mm, 6 * mm, f"{title} · page {doc.page}")
        canvas.restoreState()
    return draw


# ---------------------------------------------------------------- entry point
def build_report(result: dict, out_path: Path) -> Path:
    key = storage.load_key(result["test_id"])
    student = storage.load_students().get(result["student_id"], {})
    sc = marking.score(result, key)
    name = _first_name(student.get("name", ""))

    progress_block, prog = _progress(result["student_id"], result["test_id"])
    story = (_header(student, key, result) + _overall(name, sc) + _snapshot(sc)
             + [CondPageBreak(70 * mm)] + progress_block
             + _strengths_focus(sc) + _recurring(prog)
             + [CondPageBreak(50 * mm)] + _skills_to_work_on(sc)
             + _momentum(name, prog, sc))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    title = f"{key['title']} report"
    SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                      topMargin=14 * mm, bottomMargin=20 * mm, title=title,
                      author=settings.CENTRE_NAME).build(
        story, onFirstPage=_footer(title), onLaterPages=_footer(title))
    return out_path
