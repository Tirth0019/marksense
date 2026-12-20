"""Uploading the centre's Writing reports (Word or PDF) on the website."""
import io
import unittest

import support
from support import call
import app
import marking
import storage
import writing_import

CRIT = [("Ideas and content", 42, 60, [("Prompt relevance", 13, 15), ("Development and depth of ideas", 12, 20),
                                      ("Originality and creativity", 11, 15), ("Meaning, purpose and impact", 6, 10)]),
        ("Organisation and structure", 12, 20, [("Logical sequencing and paragraphing", 5, 8),
                                               ("Shape, progression and resolution", 7, 12)]),
        ("Voice and language", 14, 20, [("Voice and tone", 6, 8), ("Clarity, vocabulary and expression", 8, 12)])]


def make_docx(name="Ava Lee", score=68) -> bytes:
    import docx
    d = docx.Document()
    d.add_paragraph("STRIVE TO THRIVE EDUCATION CENTRE")
    d.add_heading(f"{name} | GATE Mock 1 writing report", 0)
    d.add_paragraph("Year 5  \u2022  20 December 2026")
    d.add_paragraph("Supplied prompt: An old television beside a tree.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = f"{score}/100", "STT Band: developing"
    d.add_paragraph("Ava writes a thoughtful piece about the old television and what it remembers, with a clear voice "
                    "and a reflective ending that could be sharper.")
    d.add_heading(f"What {name.split()[0]} wrote", 1)
    d.add_heading("Rubric assessment", 1)
    for area, m, top, crit in CRIT:
        d.add_heading(f"{area} \u2014 {m}/{top}", 2)
        for lab, cm, ct in crit:
            d.add_paragraph(f"{lab}   {cm}/{ct}")
            d.add_paragraph(f"Evidence for {lab.lower()}.")
    d.add_heading("Writing development check", 1)
    d.add_paragraph("Status: Developing. Next action: add one vivid moment.")
    d.add_heading("Line-by-line feedback", 1)
    for i in range(1, 5):
        d.add_paragraph(f"{i}.  \u201cSentence number {i} from the story.\u201d")
        d.add_paragraph(f"Why improve  Reason {i}.")
        d.add_paragraph(f"Stronger version  Better sentence {i}.")
    d.add_heading("What is already working", 1)
    for x in ("A clear central idea.", "A warm voice."):
        d.add_paragraph(x, style="List Bullet")
    d.add_heading("#1 Priority", 1)
    d.add_paragraph("Make the ending earn its insight.")
    d.add_heading("Next learning targets", 1)
    for x in ("Prompt \u2014 Keep the television central.", "Ideas \u2014 Add one detail.", "Structure \u2014 End with a choice."):
        d.add_paragraph(x, style="List Bullet")
    d.add_heading("Independent rewriting challenge", 2)
    d.add_paragraph("Rewrite the ending in 5 sentences.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_pdf(name="Ava Lee", score=68) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = [800]

    def line(text, font="Helvetica", size=10, gap=16):
        c.setFont(font, size)
        c.drawString(50, y[0], text)
        y[0] -= gap
        if y[0] < 60:
            c.showPage()
            y[0] = 800
    line(f"{name} | GATE Mock 1 writing report", "Helvetica-Bold", 20, 28)
    line(f"{score}/100    STT Band: developing")
    line("Ava writes a thoughtful piece about the old television and what it remembers, with a clear voice.", gap=24)
    line("Rubric assessment", "Helvetica-Bold", 14, 22)
    for area, m, top, crit in CRIT:
        line(f"{area} \u2014 {m}/{top}", "Helvetica-Bold", 11, 18)
        for lab, cm, ct in crit:
            line(f"{lab}   {cm}/{ct}", "Helvetica-Bold", 10, 14)
            line(f"Evidence for {lab.lower()}.", gap=22)
    line("Line-by-line feedback", "Helvetica-Bold", 14, 22)
    for i in range(1, 5):
        line(f"{i}.  \u201cSentence number {i} from the story.\u201d", gap=22)
        line(f"Why improve  Reason {i}.", gap=22)
        line(f"Stronger version  Better sentence {i}.", gap=22)
    line("#1 Priority", "Helvetica-Bold", 14, 22)
    line("Make the ending earn its insight.", gap=22)
    c.save()
    return buf.getvalue()


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class WritingUploadTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20")
        support.add_student("201", "Ava Lee")
        support.add_student("202", "Ben Ong")
        support.make_result("mock_test_1", "u1", "201", status="Verified")
        support.make_result("mock_test_1", "u2", "202", status="Approved", writing=50)

    def test_reads_word_and_pdf_alike(self):
        w = writing_import.parse_file("a.docx", make_docx())
        p = writing_import.parse_file("a.pdf", make_pdf())
        for rep in (w, p):
            self.assertEqual(rep["score"], 68)
            self.assertEqual([c["mark"] for c in rep["criteria"]], [13, 12, 11, 6, 5, 7, 6, 8])
            self.assertEqual(len(rep["lines"]), 4)
            self.assertEqual(rep["lines"][1], {"quote": "Sentence number 2 from the story.", "why": "Reason 2.",
                                               "stronger": "Better sentence 2."})
            self.assertEqual(rep["warnings"], [])
        self.assertEqual(w["targets"][0], ["Prompt", "Keep the television central."])
        with self.assertRaises(ValueError):
            writing_import.parse_file("a.txt", b"hello")

    def test_bulk_upload_check_then_save(self):
        res = call(app.app, "POST", "/reports/mock_test_1/writing",
                   files={"files": [("Ava_report.docx", make_docx(), DOCX),
                                    ("Ben.pdf", make_pdf("Ben Ong", 55), "application/pdf"),
                                    ("notes.txt", b"x", "text/plain")]})
        self.assertEqual(res.status, 200, res.text[:300])
        self.assertIn("Check what was found", res.text)
        self.assertIn("Can't read", res.text)                       # the .txt
        self.assertIsNone(writing_import.load("mock_test_1", "201"))  # nothing saved yet
        token = res.text.split('name="token" value="')[1].split('"')[0]
        self.assertIn('value="201" selected', res.text)
        self.assertIn('value="202" selected', res.text)
        res = call(app.app, "POST", "/reports/mock_test_1/writing/save",
                   {"token": token, "student_0": "201", "student_1": "202", "student_2": ""})
        self.assertEqual((res.status, res.location), (303, "/reports/mock_test_1/writing?saved=2"))
        self.assertEqual(marking.writing_mark(storage.load_result("mock_test_1", "u1")), 68)
        ben = storage.load_result("mock_test_1", "u2")
        self.assertEqual(marking.writing_mark(ben), 55)
        self.assertEqual(ben["status"], "Verified")                 # approval undone: Writing changed
        page = call(app.app, "GET", "/reports/mock_test_1/writing").text
        self.assertIn("Ava_report.docx", page)
        self.assertEqual(call(app.app, "GET", "/reports/mock_test_1/writing/201/original").body[:2], b"PK")
        self.assertIn('class="tag"', call(app.app, "GET", "/reports?test=mock_test_1").text)

    def test_same_student_twice_is_refused(self):
        res = call(app.app, "POST", "/reports/mock_test_1/writing",
                   files={"files": [("a.docx", make_docx(), DOCX), ("b.docx", make_docx(), DOCX)]})
        self.assertIn("two files matched this student", res.text)
        token = res.text.split('name="token" value="')[1].split('"')[0]
        res = call(app.app, "POST", "/reports/mock_test_1/writing/save",
                   {"token": token, "student_0": "201", "student_1": "201"})
        self.assertEqual(res.status, 400)
        self.assertIn("chosen for two files", res.text)
        self.assertIsNone(writing_import.load("mock_test_1", "201"))

    def test_unknown_name_must_be_chosen(self):
        res = call(app.app, "POST", "/reports/mock_test_1/writing",
                   files={"files": [("x.docx", make_docx("Zed Quill"), DOCX)]})
        self.assertIn("no student called", res.text)

    def test_check_page_upload_and_remove(self):
        res = call(app.app, "POST", "/review/mock_test_1/u1/writing-report",
                   files={"file": ("Ava.docx", make_docx(score=70), DOCX)})
        self.assertEqual(res.status, 303)
        self.assertNotIn("error", res.location)
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual(marking.writing_mark(r), 70)
        self.assertIn("Writing report: 70 / 100", call(app.app, "GET", "/review/mock_test_1/u1").text)
        res = call(app.app, "POST", "/reports/mock_test_1/writing/201/remove?next=/review/mock_test_1/u1")
        self.assertEqual(res.location, "/review/mock_test_1/u1")
        self.assertIsNone(writing_import.load("mock_test_1", "201"))
        self.assertIsNone(marking.writing_mark(storage.load_result("mock_test_1", "u1")))

    def test_wrong_name_on_check_page_warns(self):
        res = call(app.app, "POST", "/review/mock_test_1/u1/writing-report",
                   files={"file": ("x.docx", make_docx("Ben Ong"), DOCX)})
        self.assertIn("Check+it+is+the+right+file", res.location)

    def test_sent_report_cannot_change(self):
        support.make_result("mock_test_1", "u3", "203", status="Sent", writing=40)
        support.add_student("203", "Cara Doe")
        res = call(app.app, "POST", "/reports/mock_test_1/writing",
                   files={"files": [("c.docx", make_docx("Cara Doe"), DOCX)]})
        token = res.text.split('name="token" value="')[1].split('"')[0]
        res = call(app.app, "POST", "/reports/mock_test_1/writing/save", {"token": token, "student_0": "203"})
        self.assertEqual(res.status, 400)
        self.assertIn("already emailed", res.text)


if __name__ == "__main__":
    unittest.main()
