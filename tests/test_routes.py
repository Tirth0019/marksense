"""Web routes: student add/edit/remove, printable sheets, and the Approved flow."""
import csv
import json
import unittest
from unittest import mock

import support
from support import call

import app
import marking
import parent_reports
import settings
import storage


class StudentRoutesTest(unittest.TestCase):
    def setUp(self):
        support.reset()

    def add(self, **over):
        data = {"student_id": "201", "name": "Ava Lee", "parent_email": "mum@x.com",
                "parent_email_2": "", "batch": "Sat AM", "year": "Year 5", **over}
        return call(app.app, "POST", "/students/new", data)

    def test_new_form_suggests_101_on_an_empty_list(self):
        res = call(app.app, "GET", "/students/new")
        self.assertEqual(res.status, 200)
        self.assertIn('value="101"', res.text)

    def test_add_student_with_two_parent_emails(self):
        res = self.add(name="  Zoë   O'Brien ", parent_email="Mum@X.com", parent_email_2="dad@x.com")
        self.assertEqual((res.status, res.location), (303, "/students/201?saved=1"))
        s = storage.load_students()["201"]
        self.assertEqual(s["name"], "Zoë O'Brien")                       # trimmed, unicode kept
        self.assertEqual(storage.parent_emails(s), ["mum@x.com", "dad@x.com"])
        page = call(app.app, "GET", "/students/201").text
        self.assertIn("dad@x.com", page)
        self.assertIn("/students/201/sheet.pdf", page)

    def test_validation_errors(self):
        self.add()
        cases = {
            "duplicate id": ({"name": "Other"}, "already belongs to Ava Lee"),
            "bad id": ({"student_id": "12ab"}, "exactly 3 digits"),
            "no name": ({"student_id": "202", "name": " "}, "Enter the student"),
            "bad email": ({"student_id": "202", "parent_email": "nope"}, "valid email"),
            "bad 2nd email": ({"student_id": "202", "parent_email_2": "nope"}, "or leave this empty"),
            "same 2nd email": ({"student_id": "202", "parent_email_2": "mum@x.com"}, "same as the first"),
            "excel formula": ({"student_id": "202", "name": "=HYPERLINK(1)"}, "start with"),
            "no year": ({"student_id": "202", "year": ""}, "Choose Year 4, Year 5 or Year 6"),
            "year 7": ({"student_id": "202", "year": "Year 7"}, "Choose Year 4, Year 5 or Year 6"),
        }
        for label, (over, message) in cases.items():
            with self.subTest(label):
                res = self.add(**over)
                self.assertEqual(res.status, 400)
                self.assertIn(message, res.text.replace("&#39;", "'"))
        self.assertEqual(list(storage.load_students()), ["201"])

    def test_edit_keeps_id_and_clears_second_email(self):
        self.add(parent_email_2="dad@x.com")
        res = call(app.app, "POST", "/students/201/edit",
                   {"student_id": "999", "name": "Ava Lee", "parent_email": "mum@x.com",
                    "parent_email_2": "", "batch": "Sun PM", "opt_out": "yes", "year": "Year 4"})
        self.assertEqual(res.status, 303)
        s = storage.load_students()
        self.assertEqual(list(s), ["201"])                              # ID can't change
        self.assertEqual((s["201"]["batch"], s["201"]["opt_out"], s["201"]["parent_email_2"],
                          s["201"]["year"]), ("Sun PM", "yes", "", "Year 4"))

    def test_remove_keeps_backup_and_is_audited(self):
        self.add()
        res = call(app.app, "POST", "/students/201/delete")
        self.assertEqual((res.status, res.location), (303, "/students?removed=201"))
        self.assertEqual(storage.load_students(), {})
        self.assertTrue(list((settings.DATA_DIR / "student_backups").glob("students-*.csv")))
        self.assertIn('"student-remove"', settings.LOG_FILE.read_text())
        self.assertEqual(call(app.app, "POST", "/students/201/delete").status, 404)

    def test_cross_site_post_is_refused(self):
        self.add()
        res = call(app.app, "POST", "/students/201/delete", origin="https://evil.example")
        self.assertEqual(res.status, 403)
        self.assertIn("201", storage.load_students())

    def test_next_link_only_returns_to_this_site(self):
        ok = self.add(next="/review/t/u")
        self.assertEqual(ok.location, "/review/t/u")
        evil = self.add(student_id="202", next="//evil.example")
        self.assertEqual(evil.location, "/students/202?saved=1")

    def test_old_csv_without_second_email_column_still_loads(self):
        settings.STUDENTS_CSV.write_text("student_id,name,parent_email,batch,opt_out\n209,Old Row,o@x.com,,\n")
        self.assertEqual(storage.load_students()["209"]["parent_email_2"], "")
        self.add(student_id="210")                                     # re-save adds the column
        with open(settings.STUDENTS_CSV, encoding="utf-8-sig") as f:
            self.assertIn("parent_email_2", next(csv.reader(f)))


class SheetRoutesTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.add_student("201", "Ava Lee")

    def test_blank_and_personalised_sheets_are_pdfs(self):
        for url in ("/sheets/blank.pdf", "/students/201/sheet.pdf"):
            with self.subTest(url):
                res = call(app.app, "GET", url)
                self.assertEqual(res.status, 200)
                self.assertEqual(res.headers["content-type"], "application/pdf")
                self.assertTrue(res.body.startswith(b"%PDF"))
        self.assertIn("answer-sheet-201.pdf", call(app.app, "GET", "/students/201/sheet.pdf").headers["content-disposition"])
        self.assertEqual(call(app.app, "GET", "/students/999/sheet.pdf").status, 404)


class UploadTypeTest(unittest.TestCase):
    """Only JPEG and PNG photos, checked by content as well as name; one bad file refuses the batch."""
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")

    @staticmethod
    def image(fmt: str) -> bytes:
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (60, 40), "white").save(buf, fmt)
        return buf.getvalue()

    def post(self, photos):
        return call(app.app, "POST", "/scan", {"test_id": "mock_test_1"}, files={"photos": photos})

    def test_jpeg_and_png_are_accepted(self):
        for name, fmt, ctype in (("a.jpg", "JPEG", "image/jpeg"), ("b.JPEG", "JPEG", "image/jpeg"),
                                 ("c.png", "PNG", "image/png")):
            with self.subTest(name):
                self.assertEqual(self.post((name, self.image(fmt), ctype)).status, 303)
        self.assertEqual(len(storage.list_results("mock_test_1")), 3)  # saved (as "Retake photo": no sheet in them)

    def test_other_types_are_refused(self):
        cases = [("a.gif", self.image("GIF"), "image/gif"),
                 ("b.webp", self.image("WEBP"), "image/webp"),
                 ("c.heic", b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40, "image/heic"),
                 ("d.pdf", b"%PDF-1.4 not a photo", "application/pdf"),
                 ("e.jpg", self.image("GIF"), "image/jpeg"),         # renamed: content is GIF
                 ("f.png", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/png"),
                 ("g.html", self.image("JPEG"), "image/jpeg")]       # real JPEG, wrong name
        for case in cases:
            with self.subTest(case[0]):
                res = self.post(case)
                self.assertEqual(res.status, 415)
                self.assertIn("Only JPEG and PNG", res.body.decode())
        self.assertEqual(storage.list_results("mock_test_1"), [])
        self.assertFalse(any((settings.UPLOAD_DIR / "mock_test_1").glob("*")))

    def test_one_bad_file_refuses_the_whole_batch(self):
        res = self.post([("ok.jpg", self.image("JPEG"), "image/jpeg"),
                              ("bad.gif", self.image("GIF"), "image/gif")])
        self.assertEqual(res.status, 415)
        self.assertIn("bad.gif", res.body.decode())
        self.assertNotIn("ok.jpg", res.body.decode())
        self.assertEqual(storage.list_results("mock_test_1"), [])

    def test_scan_page_asks_for_jpeg_or_png(self):
        html = call(app.app, "GET", "/scan?test=mock_test_1").body.decode()
        self.assertIn('accept="image/jpeg,image/png,.jpg,.jpeg,.png"', html)


class ApprovedFlowTest(unittest.TestCase):
    """Uploaded -> Verified (a person) -> Approved (needs Writing) -> Sent. Only Approved is emailed."""

    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2027-01-10")
        support.make_key("mock_test_2", "2027-01-24")
        support.add_student("201", "Ava Lee", "a@x.com", parent_email_2="a2@x.com")
        support.add_student("202", "Ben Kim", "b@x.com")
        support.add_student("203", "Cy Opt", "c@x.com", opt_out="yes")
        for uid, sid in (("u1", "201"), ("u2", "202"), ("u3", "203")):
            support.make_result("mock_test_1", uid, sid, status="Verified", writing=60)
        self.sent = []
        patches = [mock.patch.object(app.mailer, "send_report", side_effect=self._fake_send),
                   mock.patch.object(settings, "SMTP_USERNAME", "relay-user"),
                   mock.patch.object(settings, "SMTP_PASSWORD", "relay-key")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _fake_send(self, to, summary, pdf, parent_name="", report_url="", filename=None):
        self.sent.append({"to": to, "name": summary["name"], "summary": summary, "parent": parent_name,
                          "url": report_url, "pdf": pdf.read_bytes()[:4], "bytes": pdf.read_bytes(),
                          "filename": filename, "path": pdf})
        return ", ".join(to)

    def build(self):
        return parent_reports.build("mock_test_1")

    def status(self, uid):
        return storage.load_result("mock_test_1", uid)["status"]

    def post(self, url, data=None):
        return call(app.app, "POST", url, data)

    def test_verified_report_cannot_be_sent_until_approved(self):
        self.assertEqual(self.post("/reports/mock_test_1/u1/send").status, 400)
        self.assertEqual(self.sent, [])

    def test_unverified_report_cannot_be_approved(self):
        support.make_result("mock_test_1", "u5", "202", status="Uploaded", writing=60)
        self.assertEqual(self.post("/reports/mock_test_1/u5/approve").status, 409)
        self.assertEqual(self.status("u5"), "Uploaded")

    def test_approve_is_blocked_until_writing_is_entered(self):
        support.make_result("mock_test_1", "u1", "201", status="Verified")      # no writing
        res = self.post("/reports/mock_test_1/u1/approve")
        self.assertEqual(res.status, 409)
        self.assertIn("Writing", res.text)
        self.assertEqual(self.post("/results/mock_test_1/u1/writing", {**support.writing_form(70), "w_ideas": "21"}).status, 400)
        self.assertEqual(self.post("/results/mock_test_1/u1/writing", support.writing_form(71.5)).status, 303)
        self.assertEqual(self.post("/reports/mock_test_1/u1/approve").status, 303)
        self.assertEqual(self.status("u1"), "Approved")

    def test_changing_writing_after_approval_needs_fresh_approval(self):
        self.post("/reports/mock_test_1/u1/approve")
        self.post("/results/mock_test_1/u1/writing", support.writing_form(61))
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual((r["status"], r["writing"]), ("Verified", 61))
        self.assertIn('"writing"', settings.LOG_FILE.read_text())

    def test_preview_then_approve_then_send(self):
        waiting = call(app.app, "GET", "/reports/mock_test_1/u1/pdf")     # not built yet: no stale PDF
        self.assertEqual(waiting.status, 503)
        self.assertIn("being built", waiting.text)
        self.build()
        pdf = call(app.app, "GET", "/reports/mock_test_1/u1/pdf")
        self.assertEqual((pdf.status, pdf.body[:4]), (200, b"%PDF"))
        self.assertEqual(pdf.body, (settings.REPORT_DIR / "mock_test_1" / "parent" / "201.pdf").read_bytes())
        email = call(app.app, "GET", "/reports/mock_test_1/u1/email")
        self.assertIn("Ava", email.text)
        self.assertIn("Dear Parent,", email.text)
        # the check bar above the preview: who it goes to and the subject (client 19 Dec)
        self.assertIn("CHECK BEFORE SENDING", email.text)
        self.assertIn("STT GATE Mock Test", email.text)
        self.assertIn("Test mode:", email.text)
        to = storage.parent_emails(storage.load_students()["201"])
        self.assertTrue(to and all(a in email.text for a in to))       # the parent address(es) it goes to
        self.assertIn("PROGRESS REPORT", email.text)

        self.assertEqual(self.post("/reports/mock_test_1/u1/approve").status, 303)
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual((r["status"], r["approved_by"]), ("Approved", "tutor"))

        self.assertEqual(self.post("/reports/mock_test_1/u1/send").status, 303)
        self.assertEqual(self.status("u1"), "Sent")
        self.assertEqual(self.sent[0]["to"], ["a@x.com", "a2@x.com"])     # both parents
        self.assertEqual(self.sent[0]["pdf"], b"%PDF")
        self.assertEqual(self.sent[0]["summary"]["total"], round(self.sent[0]["summary"]["total"]))
        self.assertEqual(len(self.sent[0]["summary"]["sections"]), 4)
        # the button in the email opens exactly the PDF that was sent, with no login
        url = self.sent[0]["url"]
        self.assertTrue(url.startswith(settings.PUBLIC_URL + "/r/"))
        link = call(app.app, "GET", url[len(settings.PUBLIC_URL):], user="")
        self.assertEqual((link.status, link.body), (200, self.sent[0]["bytes"]))
        self.assertEqual(call(app.app, "GET", "/r/" + "x" * 32, user="").status, 404)
        self.assertEqual(self.sent[0]["bytes"], pdf.body)                   # her report, as previewed
        self.assertEqual(self.sent[0]["filename"], "Ava Lee - Mock Test 1 Progress Report.pdf")
        kept = settings.DATA_DIR / storage.load_result("mock_test_1", "u1")["sent_pdf"]
        self.assertEqual(kept.read_bytes(), pdf.body)                       # a copy of what was sent

    def test_nothing_is_sent_from_an_out_of_date_build(self):
        self.build()
        self.post("/reports/mock_test_1/u1/approve")
        self.post("/results/mock_test_1/u2/writing", support.writing_form(70))    # Ben's mark: class average moves
        self.assertEqual(parent_reports.status("mock_test_1")["state"], "stale")
        self.assertEqual(self.post("/reports/mock_test_1/u1/send").status, 503)
        self.assertEqual(call(app.app, "GET", "/reports/mock_test_1/download.zip").status, 503)
        self.assertEqual(self.sent, [])
        self.post("/reports/mock_test_1/build")                             # the Rebuild button
        self.assertEqual(parent_reports.status("mock_test_1")["state"], "ready")
        self.assertEqual(self.post("/reports/mock_test_1/u1/send").status, 303)

    def test_undo_approval_goes_back_to_verified(self):
        self.post("/reports/mock_test_1/u1/approve")
        self.post("/reports/mock_test_1/u1/approve", {"undo": "1"})
        self.assertEqual(self.status("u1"), "Verified")
        self.assertEqual(self.post("/reports/mock_test_1/u1/approve", {"undo": "1"}).status, 409)

    def test_answer_correction_after_approval_voids_the_checks(self):
        self.post("/reports/mock_test_1/u1/approve")
        self.post("/review/mock_test_1/u1", {"student_id": "201"})    # nothing changed
        self.assertEqual(self.status("u1"), "Approved")
        self.post("/review/mock_test_1/u1", {"student_id": "201", "q_RC1": "B"})
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual((r["status"], r["overrides"], r["writing"]), ("Uploaded", {"RC1": "B"}, 60))
        self.assertNotIn("approved_at", r)
        self.assertNotIn("verified_at", r)

    def test_approve_all_then_email_all_sends_only_approved(self):
        support.make_result("mock_test_1", "u4", "202", status="Needs review", flagged=("RC1",))
        support.make_result("mock_test_1", "u6", "202", status="Verified")       # no writing
        res = self.post("/reports/mock_test_1/approve-all")
        self.assertEqual(res.location, "/reports?test=mock_test_1&approved=3&skipped=1")
        self.assertEqual((self.status("u4"), self.status("u6")), ("Needs review", "Verified"))
        self.post("/reports/mock_test_1/u2/approve", {"undo": "1"})       # Ben back to Verified

        self.assertEqual(self.post("/reports/mock_test_1/send-all").status, 409)   # 2 sheets not ready
        self.post("/review/mock_test_1/u4/discard")
        self.post("/review/mock_test_1/u6/discard")
        self.build()
        res = self.post("/reports/mock_test_1/send-all")
        self.assertEqual(res.location, "/reports?test=mock_test_1&sending=1")
        self.assertEqual([s["name"] for s in self.sent], ["Ava Lee"])      # Ben not approved, Cy opted out
        self.assertEqual([self.status(u) for u in ("u1", "u2", "u3")], ["Sent", "Verified", "Approved"])

    def test_discard_straight_from_the_home_page(self):
        support.make_result("mock_test_1", "u7", None, status="Needs review", flagged=("RC1",))
        home = call(app.app, "GET", "/")
        self.assertIn("/review/mock_test_1/u7/discard", home.text)
        res = self.post("/review/mock_test_1/u7/discard", {"next": "/"})
        self.assertEqual((res.status, res.location), (303, "/"))
        self.assertEqual(self.status("u7"), "Retake photo")
        self.assertNotIn("/review/mock_test_1/u7", call(app.app, "GET", "/").text)        # out of the way
        scan = call(app.app, "GET", "/scan?test=mock_test_1").text
        self.assertNotIn("/review/mock_test_1/u7", scan)
        self.assertIn("1 discarded photo hidden", scan)
        self.assertEqual(self.post("/review/mock_test_1/u1/discard", {"next": "//evil.com"}).location,
                         "/scan?test=mock_test_1")                                          # only our pages

    def test_bulk_discard_skips_approved_and_sent(self):
        support.make_result("mock_test_1", "u7", None, status="Needs review", flagged=("RC1",))
        support.make_result("mock_test_1", "u8", "202", status="Retake photo")
        support.make_result("mock_test_1", "u9", "203", status="Approved", writing=60)
        self.assertIn('action="/discard-many"', call(app.app, "GET", "/").text)
        res = call(app.app, "POST", "/discard-many",
                   [("ids", "mock_test_1/u7"), ("ids", "mock_test_1/u8"), ("ids", "mock_test_1/u9"),
                    ("ids", "mock_test_1/nope"), ("next", "/scan?test=mock_test_1")])
        self.assertEqual((res.status, res.location), (303, "/scan?test=mock_test_1"))
        self.assertEqual([self.status(u) for u in ("u7", "u8", "u9")], ["Retake photo", "Retake photo", "Approved"])
        self.assertEqual(storage.load_result("mock_test_1", "u8")["error"], "discarded by tutor")

    def test_email_all_refused_when_mail_not_set_up(self):
        with mock.patch.object(settings, "SMTP_PASSWORD", ""):
            self.assertEqual(self.post("/reports/mock_test_1/send-all").status, 503)

    def test_reports_page_shows_the_steps(self):
        self.post("/reports/mock_test_1/u1/approve")
        page = call(app.app, "GET", "/reports?test=mock_test_1").text
        self.assertIn("Approve all (2)", page)
        self.assertIn("Email approved (1)", page)

    def test_removed_student_cannot_be_sent(self):
        self.post("/reports/mock_test_1/u2/approve")
        self.post("/students/202/delete")
        self.assertEqual(self.post("/reports/mock_test_1/u2/send").status, 400)


class ReviewTest(unittest.TestCase):
    """The review page shows every answer and a person marks the sheet Verified."""

    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2027-01-10")
        support.add_student("201", "Ava Lee")
        r = support.make_result("mock_test_1", "u1", "201", flagged=("RC2", "QR5"), status="Needs review")
        r["questions"]["RC3"]["answer"] = None                      # read as blank
        r["questions"]["QR5"]["reason"] = "multiple"
        storage.save_result(r)

    def test_page_lists_all_answers_with_states(self):
        page = call(app.app, "GET", "/review/mock_test_1/u1").text
        n = settings.QUESTIONS_PER_SECTION * len(settings.SECTIONS)
        self.assertEqual(page.count('<select name="q_'), n)
        self.assertIn("acell blank", page)
        self.assertIn("acell multiple", page)
        self.assertIn("acell unclear", page)

    def test_two_answers_show_as_wrong_and_score_zero(self):
        r = storage.load_result("mock_test_1", "u1")
        key = storage.load_key("mock_test_1")
        r["questions"]["RC1"].update(answer=settings.MULTIPLE_MARK, flagged=False, reason="multiple")
        storage.save_result(r)
        page = call(app.app, "GET", "/review/mock_test_1/u1").text
        self.assertIn('selected>2+ (wrong)</option>', page)
        right = key["sections"]["RC"][0]["answer"]
        self.assertNotEqual(marking.final_answers(r)["RC1"], right)
        self.assertNotIn("RC1", marking.unresolved_flags(r))
        for key in ("ideas", "structure", "vocabulary", "grammar", "task", "strength", "next"):
            self.assertIn(f'name="w_{key}"', page)

    def test_verify_refused_while_flags_unresolved(self):
        res = call(app.app, "POST", "/review/mock_test_1/u1", {"q_RC2": "B", "action": "verify"})
        self.assertIn("error=Not+verified", res.location)
        self.assertEqual(storage.load_result("mock_test_1", "u1")["status"], "Needs review")

    def test_resolve_change_and_verify_with_writing(self):
        res = call(app.app, "POST", "/review/mock_test_1/u1",
                   {"q_RC2": "B", "q_QR5": "blank", "q_AR1": "C", "q_AR2": "A", **support.writing_form(55.5),
                    "w_strength": "Clear  opening", "w_next": "Use paragraphs", "action": "verify"})
        self.assertEqual(res.location, "/scan?test=mock_test_1")
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual(r["overrides"], {"RC2": "B", "QR5": None, "AR1": "C"})   # AR2 = as read: no override
        self.assertEqual((r["status"], r["verified_by"], r["writing"]), ("Verified", "tutor", 55.5))
        self.assertEqual((r["writing_strength"], r["writing_next"]), ("Clear opening", "Use paragraphs"))
        self.assertIn("acell changed", call(app.app, "GET", "/review/mock_test_1/u1").text)

    def test_bad_writing_mark_is_rejected(self):
        for bad in ("abc", "-1", "20.5", "10.3"):
            with self.subTest(bad):
                res = call(app.app, "POST", "/review/mock_test_1/u1", {**support.writing_form(60), "w_ideas": bad})
                self.assertIn("error=Ideas+and+content", res.location)
                self.assertNotIn("writing_rubric", storage.load_result("mock_test_1", "u1"))

    def test_one_missing_criterion_blocks_the_writing_mark(self):
        form = support.writing_form(60)
        form["w_grammar"] = ""
        call(app.app, "POST", "/review/mock_test_1/u1", form)
        r = storage.load_result("mock_test_1", "u1")
        self.assertIsNone(marking.writing_mark(r))
        self.assertEqual(marking.missing_criteria(r), ["Grammar and punctuation"])
        self.assertTrue(marking.needs_writing(r))
        form["w_grammar"] = "12"
        call(app.app, "POST", "/review/mock_test_1/u1", form)
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual(marking.writing_mark(r), sum(float(v) for v in form.values()))


class OutputsTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2027-01-10")
        support.add_student("201", "Ava Lee")
        support.add_student("202", "Ben/../Kim")
        r = support.make_result("mock_test_1", "u1", "201", status="Verified", writing=60)
        r["questions"]["RC4"]["answer"] = "C"
        storage.save_result(r)
        support.make_result("mock_test_1", "u2", "202", status="Approved", writing=40)
        support.make_result("mock_test_1", "u3", "202", status="Uploaded")

    def test_correction_sheet_pdf(self):
        res = call(app.app, "GET", "/reports/mock_test_1/u1/corrections.pdf")
        self.assertEqual((res.status, res.body[:4]), (200, b"%PDF"))
        self.assertEqual(call(app.app, "GET", "/reports/mock_test_1/u3/corrections.pdf").status, 400)

    def test_zip_has_report_and_corrections_for_checked_sheets_only(self):
        import io
        import zipfile
        skipped = " ".join(parent_reports.status("mock_test_1")["skipped"])
        self.assertIn("more than one sheet", skipped)   # u3: a second, unchecked sheet for 202
        parent_reports.build("mock_test_1")
        self.assertFalse((settings.REPORT_DIR / "mock_test_1" / "parent" / "202.pdf").exists())
        self.assertEqual(len(zipfile.ZipFile(io.BytesIO(call(app.app, "GET", "/reports/mock_test_1/download.zip")
                                                        .body)).namelist()), 4)   # Ava only, no waiting
        call(app.app, "POST", "/review/mock_test_1/u3/discard")
        parent_reports.build("mock_test_1")
        res = call(app.app, "GET", "/reports/mock_test_1/download.zip")
        self.assertEqual((res.status, res.headers["content-type"]), (200, "application/zip"))
        z = zipfile.ZipFile(io.BytesIO(res.body))
        names = sorted(z.namelist())
        self.assertEqual(len(names), 6)           # 2 students x (report + corrections) + 2 tutor CSVs
        self.assertIn("Tutor - sub-skills - Mock Test 1.csv", names)
        tags = z.read("Tutor - question tags - Mock Test 1.csv").decode("utf-8-sig")
        self.assertIn("Sub-skill", tags.splitlines()[0])
        self.assertEqual(len(tags.strip().splitlines()), 1 + 2 * 105)   # every question for both students
        tutor = call(app.app, "GET", "/reports/mock_test_1/tutor/subskills.csv")
        self.assertEqual(tutor.status, 200)
        self.assertEqual(call(app.app, "GET", "/reports/mock_test_1/tutor/other.csv").status, 404)
        self.assertEqual(z.read("Ava Lee (201) - Mock Test 1 Progress Report.pdf"),        # her report, as built
                         (settings.REPORT_DIR / "mock_test_1" / "parent" / "201.pdf").read_bytes())
        self.assertTrue(all("/" not in n and ".." not in n for n in names))
        self.assertIn("Ava Lee (201) - Mock Test 1 corrections.pdf", names)

    def test_student_page_shows_charts_and_skills(self):
        page = call(app.app, "GET", "/students/201").text
        self.assertIn('class="chart"', page)
        self.assertIn("Skills, all mocks", page)
        self.assertIn(f"/ {int(settings.max_total())}", page)


class StudentImportTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.add_student("201", "Ava Lee", "mum@x.com")

    def upload(self, text: str):
        return call(app.app, "POST", "/students/import",
                    files={"file": ("students.csv", text.encode("utf-8-sig"), "text/csv")})

    def test_import_adds_and_updates(self):
        res = self.upload("name,year,parent_email,parent_email_2,student_id,batch,opt_out\n"
                          "New Kid,4,new@x.com,new2@x.com,,Sun PM,no\n"
                          "Ava Lee,Year 5,mum@x.com,,201,Sat PM,yes\n")
        self.assertEqual(res.status, 200)
        self.assertIn("1 added, 1 updated", res.text)
        s = storage.load_students()
        self.assertEqual((s["202"]["name"], s["202"]["parent_email_2"], s["202"]["opt_out"],
                          s["202"]["year"]), ("New Kid", "new2@x.com", "", "Year 4"))
        self.assertEqual((s["201"]["batch"], s["201"]["opt_out"]), ("Sat PM", "yes"))
        self.assertIn('"student-import"', settings.LOG_FILE.read_text())

    def test_one_bad_row_imports_nothing(self):
        res = self.upload("name,year,parent_email\nGood One,Y5,g@x.com\nBad One,5,not-an-email\n")
        self.assertEqual(res.status, 400)
        self.assertIn("Row 3", res.text)
        self.assertEqual(list(storage.load_students()), ["201"])

    def test_missing_columns_and_empty_file(self):
        self.assertEqual(self.upload("first,last\nA,B\n").status, 400)
        self.assertEqual(self.upload("").status, 400)
        no_year = self.upload("name,parent_email\nA,a@x.com\n")             # year column is required
        self.assertEqual(no_year.status, 400)
        self.assertIn("name, year and parent_email", no_year.text)
        bad_year = self.upload("name,year,parent_email\nA,Year 7,a@x.com\n")
        self.assertIn("Choose Year 4, Year 5 or Year 6", bad_year.text)


class ServiceModeTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.add_student("201", "Ava Lee")

    def test_paused_shows_notice_everywhere_but_healthz(self):
        with mock.patch.object(settings, "SERVICE_MODE", "paused"), \
             mock.patch.object(settings, "SERVICE_CONTACT", "Tirth on 0400 000 000"):
            page = call(app.app, "GET", "/students")
            self.assertEqual(page.status, 503)
            self.assertIn("Service paused", page.text)
            self.assertIn("Tirth on 0400 000 000", page.text)
            self.assertEqual(call(app.app, "POST", "/students/201/delete").status, 503)
            self.assertEqual(call(app.app, "GET", "/healthz").status, 200)
        self.assertIn("201", storage.load_students())

    def test_readonly_allows_viewing_but_not_changes(self):
        with mock.patch.object(settings, "SERVICE_MODE", "readonly"):
            page = call(app.app, "GET", "/students/201")
            self.assertEqual(page.status, 200)
            self.assertIn("Account on hold", page.text)
            self.assertEqual(call(app.app, "GET", "/students/201/sheet.pdf").status, 200)
            self.assertEqual(call(app.app, "POST", "/students/201/delete").status, 423)
        self.assertIn("201", storage.load_students())

    def test_each_switch_is_audited(self):
        marker = settings.DATA_DIR / "service_mode.txt"
        marker.unlink(missing_ok=True)
        with mock.patch.object(settings, "SERVICE_MODE", "readonly"):
            app._record_service_mode()
            app._record_service_mode()                                # no change: no second entry
        app._record_service_mode()
        lines = [l for l in settings.LOG_FILE.read_text().splitlines() if "service-mode" in l]
        self.assertEqual(len(lines), 2)
        self.assertIn('"before": "active", "after": "readonly"', lines[0])
        self.assertIn('"before": "readonly", "after": "active"', lines[1])


class GoLiveTest(unittest.TestCase):
    """Only the centre's admin login can start parent emails; typed confirmation; audited; reversible."""

    def setUp(self):
        support.reset()
        for p in (mock.patch.object(settings, "SMTP_USERNAME", "relay-user"),
                  mock.patch.object(settings, "SMTP_PASSWORD", "relay-key")):
            p.start()
            self.addCleanup(p.stop)

    def go(self, user="shivanshi", **data):
        return call(app.app, "POST", "/settings/live", data, user=user)

    def test_only_go_live_users_see_and_use_the_switch(self):
        self.assertIn("Start emailing parents", call(app.app, "GET", "/settings", user="shivanshi").text)
        for user in ("admin", "helpdesk"):
            with self.subTest(user):
                self.assertNotIn("Start emailing parents", call(app.app, "GET", "/settings", user=user).text)
                self.assertEqual(self.go(user, action="on", confirm="START EMAILING").status, 403)
        self.assertEqual(self.go("", action="on", confirm="START EMAILING").status, 401)  # signed out
        self.assertFalse(settings.is_live())

    def test_typed_confirmation_is_required(self):
        for typed in ("", "yes", "START"):
            with self.subTest(typed):
                self.assertIn("error=Type", self.go(action="on", confirm=typed).location)
        self.assertFalse(settings.is_live())

    def test_needs_email_set_up_first(self):
        with mock.patch.object(settings, "SMTP_PASSWORD", ""):
            self.assertIn("error=Email", self.go(action="on", confirm="START EMAILING").location)
        self.assertFalse(settings.is_live())

    def test_switch_on_then_off_is_audited_and_changes_where_mail_goes(self):
        self.assertEqual(settings.redirect_address(), "dev@test.local")
        res = self.go(action="on", confirm="start emailing ")
        self.assertEqual(res.location, "/settings?live=on")
        self.assertTrue(settings.is_live())
        self.assertIsNone(settings.redirect_address())
        page = call(app.app, "GET", "/settings", user="shivanshi").text
        self.assertIn("switched on by shivanshi", page)
        self.assertNotIn("Test mode ·", page)
        self.go(action="off")
        self.assertFalse(settings.is_live())
        self.assertEqual(settings.redirect_address(), "dev@test.local")
        log = settings.LOG_FILE.read_text()
        self.assertIn('"go-live", "before": false, "after": true', log)
        self.assertIn('"go-live-off", "before": true, "after": false', log)

    def test_cross_site_post_cannot_switch_it(self):
        res = call(app.app, "POST", "/settings/live", {"action": "on", "confirm": "START EMAILING"},
                   origin="https://evil.example", user="shivanshi")
        self.assertEqual(res.status, 403)
        self.assertFalse(settings.is_live())


class PrintAndGuideTest(unittest.TestCase):
    def setUp(self):
        support.reset()

    def test_print_sheet_works_for_every_student(self):
        names = {"201": "Ava Lee", "202": "Zoë O'Brien-Nguyen", "203": "Muhammad Abdul-Rahman Siddiqui-Khan",
                 "204": "李小龙", "205": "A & B <test>"}
        for sid, name in names.items():
            support.add_student(sid, name)
        for sid in storage.load_students():
            with self.subTest(sid):
                res = call(app.app, "GET", f"/students/{sid}/sheet.pdf")
                self.assertEqual((res.status, res.body[:4]), (200, b"%PDF"))
                self.assertEqual(res.body.count(b"/Type /Page\n"), 1)

    def test_dashboard_links_blank_sheets_and_guide(self):
        page = call(app.app, "GET", "/").text
        self.assertIn('href="/sheets/blank.pdf"', page)
        self.assertIn("Print blank sheets", page)
        self.assertIn('href="/guide.pdf"', page)

    def test_mock_day_guide_is_one_page(self):
        res = call(app.app, "GET", "/guide.pdf")
        self.assertEqual((res.status, res.body[:4]), (200, b"%PDF"))
        self.assertEqual(res.body.count(b"/Type /Page\n"), 1)

    def test_skill_list_and_tips_come_from_her_tips_csv(self):
        self.assertEqual(storage.load_skills(), {"Skill A": "Tip A", "Skill B": "Tip B"})
        self.assertFalse((settings.BASE_DIR / "skills.json").exists())   # retired: one tip list only


if __name__ == "__main__":
    unittest.main()
