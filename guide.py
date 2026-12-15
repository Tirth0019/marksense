"""The one-page mock-day guide for the centre's staff (served at /guide.pdf).

Built from settings, so the site address, phone and support contact are always current.
"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import settings

NAVY = colors.HexColor(settings.BRAND_COLOUR)
ORANGE = colors.HexColor(settings.ACCENT_COLOUR)
INK, MUTED, RULE, TINT = (colors.HexColor(c) for c in ("#1B2733", "#5B6775", "#E3E8EF", "#F4F7FA"))
PAGE_W = A4[0] - 24 * mm
BODY = ParagraphStyle("b", fontName="Helvetica", fontSize=8.6, leading=11.4, textColor=INK)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=7.8, leading=10, textColor=MUTED)
TITLE = ParagraphStyle("t", parent=BODY, fontName="Helvetica-Bold", fontSize=16, leading=19, textColor=NAVY)
H = ParagraphStyle("h", parent=BODY, fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=NAVY,
                   spaceBefore=4, spaceAfter=2)
NUM = ParagraphStyle("n", parent=BODY, fontName="Helvetica-Bold", fontSize=10, textColor=ORANGE, alignment=1)

STATUSES = [
    ("Needs review", "The reader wasn't sure about something (an unclear bubble, the student ID, a duplicate). "
                     "Press <b>Fix</b> and sort it out."),
    ("Uploaded", "Read cleanly. A person still has to compare it with the photo: press <b>Check</b>."),
    ("Verified", "A person checked every answer. Add the 5 Writing marks; the reports are built when the whole mock is ready."),
    ("Approved", "Report previewed and approved. It goes when you press Send or <b>Email approved</b>."),
    ("Sent", "Emailed to the parents. Changes now need a resend."),
    ("Retake photo", "The photo couldn't be read (corners missing, blurry, dark). Photograph the sheet again."),
]


def _bullets(items: list[str]) -> list:
    return [Paragraph(f"•&nbsp;&nbsp;{t}", BODY) for t in items]


def build_guide(out) -> None:
    """`out`: a path or a binary file object."""
    site = settings.PUBLIC_HOST or "the MarkSense website"
    support = settings.SERVICE_CONTACT or "your MarkSense provider"
    doc = SimpleDocTemplate(str(out) if isinstance(out, (str, Path)) else out, pagesize=A4,
                            leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm, bottomMargin=9 * mm,
                            title=f"{settings.CENTRE_NAME} - Mock-day guide")
    story = []
    head = [Paragraph("Mock-day guide", TITLE),
            Paragraph(f"MarkSense · {settings.CENTRE_NAME} · {site}", SMALL)]
    if settings.LOGO_FILE.exists():
        logo = Image(str(settings.LOGO_FILE), width=11 * mm * settings.LOGO_ASPECT, height=11 * mm)
        t = Table([[head, logo]], colWidths=[PAGE_W - 11 * mm * settings.LOGO_ASPECT, None])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(t)
    else:
        story += head
    story.append(Spacer(1, 2 * mm))

    left = [Paragraph("1. Printing the sheets", H)] + _bullets([
        "Named sheets: <b>Students › a student › Print sheet</b> (name printed, ID already bubbled). "
        "Walk-ins: <b>Dashboard › Print blank sheets</b>, print as many copies as needed.",
        "Print at <b>100% / Actual size</b> on A4, one-sided. Never \"Fit to page\" or \"Shrink\".",
        "Check all <b>four black corner squares</b> printed. Don't photocopy a photocopy.",
    ]) + [Paragraph("2. Photographing the sheets", H)] + _bullets([
        "Sheet <b>flat on a desk</b>, in even daylight, no shadow from you or the phone.",
        "Phone held <b>straight above</b> the sheet. <b>All four corner squares</b> in the photo, no fingers on the sheet.",
        "One sheet per photo. Check it is sharp before moving on.",
        "Upload in batches of 10-20 on <b>Scan</b>, choosing the right mock first.",
    ])

    steps = [
        ("Upload", "<b>Scan</b> › choose the mock › add photos."),
        ("Check", "The <b>Dashboard</b> says what to do next. Open each sheet: answer the questions under "
                  "<b>Decide these first</b>, compare the rest with the photo, then <b>Save and mark verified</b>."),
        ("Writing marks", "On the same check page, type the <b>5 Writing marks</b> (each out of 20: ideas, organisation, "
                          "vocabulary, grammar, task). Strength and Next improvement are optional and print on the "
                          "report. No report is built until all 5 are in."),
        ("Approve", "Once <b>every</b> sheet of the mock is checked and has its Writing mark, <b>Reports</b> "
                    "builds all the reports together (about a second each, refresh). Open each report, read it › <b>Approve</b>."),
        ("Email", "<b>Email approved</b> sends only approved reports, to both parents. "
                  "Or <b>Download all (ZIP)</b>: every report, plus correction sheets for staff."),
    ]
    rows = [[Paragraph(str(i), NUM), Paragraph(f"<b>{name}</b><br/>{text}", BODY)]
            for i, (name, text) in enumerate(steps, 1)]
    st = Table(rows, colWidths=[7 * mm, PAGE_W / 2 - 11 * mm])
    st.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                            ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
                            ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE)]))
    right = [Paragraph("3. After the mock", H), st,
             Paragraph("Nothing is ever emailed automatically. Keep the paper sheets for 4 weeks.", SMALL)]

    cols = Table([[left, right]], colWidths=[PAGE_W / 2, PAGE_W / 2])
    cols.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (0, 0), 5 * mm), ("RIGHTPADDING", (1, 0), (1, 0), 0)]))
    story.append(cols)

    story.append(Paragraph("4. What each status means", H))
    srows = [[Paragraph(f"<b>{s}</b>", BODY), Paragraph(t, BODY)] for s, t in STATUSES]
    stt = Table(srows, colWidths=[26 * mm, PAGE_W - 26 * mm])
    stt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 0), (-1, -1), [TINT, colors.white]),
                             ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2)]))
    story.append(stt)

    story.append(Paragraph("5. If email fails", H))
    story += _bullets([
        "A failed email shows in <b>red</b> on Reports. Press <b>Resend</b> once for that family.",
        "Still failing? On <b>Reports</b>, press <b>Download all (ZIP)</b>. It holds every report and correction "
        "sheet, named by student. Email each family their report (not the correction sheet) from the centre's "
        "normal email account.",
        "Nothing is lost: results and reports stay on the website, and you can press Send again later.",
    ])

    box = Table([[Paragraph("6. Who to contact", H)],
                 [Paragraph(f"<b>Website, scanning or email problems:</b> {support}", BODY)],
                 [Paragraph(f"<b>Questions from parents about marks:</b> {settings.CENTRE_NAME}, "
                            f"{settings.CENTRE_PHONE}. Open the student's sheet: the photo and every answer are kept.", BODY)],
                 [Paragraph(f"Website: <b>{site}</b> · log in with your own name and password.", BODY)]],
                colWidths=[PAGE_W])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, NAVY), ("BACKGROUND", (0, 0), (-1, -1), TINT),
                             ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    story += [Spacer(1, 3 * mm), KeepTogether(box)]
    doc.build(story)
