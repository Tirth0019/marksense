"""Web routes: student add/edit/remove, printable sheets, and the Approved flow."""
import csv
import unittest
from unittest import mock

import support
from support import call

import app
import settings
import storage


class StudentRoutesTest(unittest.TestCase):
    def setUp(self):
        support.reset()

    def add(self, **over):
        data = {"student_id": "200001", "name": "Ava Lee", "parent_email": "mum@x.com",
                "parent_email_2": "", "batch": "Sat AM", **over}
        return call(app.app, "POST", "/students/new", data)

    def test_new_form_suggests_200001_on_an_empty_list(self):
        res = call(app.app, "GET", "/students/new")
        self.assertEqual(res.status, 200)
        self.assertIn('value="200001"', res.text)

    def test_add_student_with_two_parent_emails(self):
        res = self.add(name="  Zoë   O'Brien ", parent_email="Mum@X.com", parent_email_2="dad@x.com")
        self.assertEqual((res.status, res.location), (303, "/students/200001?saved=1"))
        s = storage.load_students()["200001"]
        self.assertEqual(s["name"], "Zoë O'Brien")                       # trimmed, unicode kept
        self.assertEqual(storage.parent_emails(s), ["mum@x.com", "dad@x.com"])
        page = call(app.app, "GET", "/students/200001").text
        self.assertIn("dad@x.com", page)
        self.assertIn("/students/200001/sheet.pdf", page)

    def test_validation_errors(self):
        self.add()
        cases = {
            "duplicate id": ({"name": "Other"}, "already belongs to Ava Lee"),
            "bad id": ({"student_id": "12ab"}, "exactly 6 digits"),
            "no name": ({"student_id": "200002", "name": " "}, "Enter the student"),
            "bad email": ({"student_id": "200002", "parent_email": "nope"}, "valid email"),
            "bad 2nd email": ({"student_id": "200002", "parent_email_2": "nope"}, "or leave this empty"),
            "same 2nd email": ({"student_id": "200002", "parent_email_2": "mum@x.com"}, "same as the first"),
            "excel formula": ({"student_id": "200002", "name": "=HYPERLINK(1)"}, "start with"),
        }
        for label, (over, message) in cases.items():
            with self.subTest(label):
                res = self.add(**over)
                self.assertEqual(res.status, 400)
                self.assertIn(message, res.text.replace("&#39;", "'"))
        self.assertEqual(list(storage.load_students()), ["200001"])

    def test_edit_keeps_id_and_clears_second_email(self):
        self.add(parent_email_2="dad@x.com")
        res = call(app.app, "POST", "/students/200001/edit",
                   {"student_id": "999999", "name": "Ava Lee", "parent_email": "mum@x.com",
                    "parent_email_2": "", "batch": "Sun PM", "opt_out": "yes"})
        self.assertEqual(res.status, 303)
        s = storage.load_students()
        self.assertEqual(list(s), ["200001"])                              # ID can't change
        self.assertEqual((s["200001"]["batch"], s["200001"]["opt_out"], s["200001"]["parent_email_2"]),
                         ("Sun PM", "yes", ""))

    def test_remove_keeps_backup_and_is_audited(self):
        self.add()
        res = call(app.app, "POST", "/students/200001/delete")
        self.assertEqual((res.status, res.location), (303, "/students?removed=200001"))
        self.assertEqual(storage.load_students(), {})
        self.assertTrue(list((settings.DATA_DIR / "student_backups").glob("students-*.csv")))
        self.assertIn('"student-remove"', settings.LOG_FILE.read_text())
        self.assertEqual(call(app.app, "POST", "/students/200001/delete").status, 404)

    def test_cross_site_post_is_refused(self):
        self.add()
        res = call(app.app, "POST", "/students/200001/delete", origin="https://evil.example")
        self.assertEqual(res.status, 403)
        self.assertIn("200001", storage.load_students())

    def test_next_link_only_returns_to_this_site(self):
        ok = self.add(next="/review/t/u")
        self.assertEqual(ok.location, "/review/t/u")
        evil = self.add(student_id="200002", next="//evil.example")
        self.assertEqual(evil.location, "/students/200002?saved=1")

    def test_old_csv_without_second_email_column_still_loads(self):
        settings.STUDENTS_CSV.write_text("student_id,name,parent_email,batch,opt_out\n200009,Old Row,o@x.com,,\n")
        self.assertEqual(storage.load_students()["200009"]["parent_email_2"], "")
        self.add(student_id="200010")                                     # re-save adds the column
        with open(settings.STUDENTS_CSV, encoding="utf-8-sig") as f:
            self.assertIn("parent_email_2", next(csv.reader(f)))


class SheetRoutesTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.add_student("200001", "Ava Lee")

    def test_blank_and_personalised_sheets_are_pdfs(self):
        for url in ("/sheets/blank.pdf", "/students/200001/sheet.pdf"):
            with self.subTest(url):
                res = call(app.app, "GET", url)
                self.assertEqual(res.status, 200)
                self.assertEqual(res.headers["content-type"], "application/pdf")
                self.assertTrue(res.body.startswith(b"%PDF"))
        self.assertIn("answer-sheet-200001.pdf", call(app.app, "GET", "/students/200001/sheet.pdf").headers["content-disposition"])
        self.assertEqual(call(app.app, "GET", "/students/999999/sheet.pdf").status, 404)


class ApprovedFlowTest(unittest.TestCase):
    """Ready -> (preview) -> Approved -> Sent. Only Approved reports are emailed."""

    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2027-01-10")
        support.make_key("mock_test_2", "2027-01-24")
        support.add_student("200001", "Ava Lee", "a@x.com", parent_email_2="a2@x.com")
        support.add_student("200002", "Ben Kim", "b@x.com")
        support.add_student("200003", "Cy Opt", "c@x.com", opt_out="yes")
        support.make_result("mock_test_1", "u1", "200001")
        support.make_result("mock_test_1", "u2", "200002")
        support.make_result("mock_test_1", "u3", "200003")
        self.sent = []
        patches = [mock.patch.object(app.mailer, "send_report", side_effect=self._fake_send),
                   mock.patch.object(settings, "GMAIL_APP_PASSWORD", "app-password")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _fake_send(self, to, name, title, pdf, next_mock=None):
        self.sent.append({"to": to, "name": name, "title": title, "next": (next_mock or {}).get("date"),
                          "pdf": pdf.read_bytes()[:4]})
        return ", ".join(to)

    def status(self, uid):
        return storage.load_result("mock_test_1", uid)["status"]

    def post(self, url, data=None):
        return call(app.app, "POST", url, data)

    def test_ready_report_cannot_be_sent_until_approved(self):
        self.assertEqual(self.post("/reports/mock_test_1/u1/send").status, 400)
        self.assertEqual(self.sent, [])

    def test_preview_then_approve_then_send(self):
        pdf = call(app.app, "GET", "/reports/mock_test_1/u1/pdf")
        self.assertEqual((pdf.status, pdf.body[:4]), (200, b"%PDF"))
        email = call(app.app, "GET", "/reports/mock_test_1/u1/email")
        self.assertIn("Ava", email.text)
        self.assertIn("Sunday 24 January 2027", email.text)               # next mock from the keys

        self.assertEqual(self.post("/reports/mock_test_1/u1/approve").status, 303)
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual((r["status"], r["approved_by"]), ("Approved", "local"))

        self.assertEqual(self.post("/reports/mock_test_1/u1/send").status, 303)
        self.assertEqual(self.status("u1"), "Sent")
        self.assertEqual(self.sent[0]["to"], ["a@x.com", "a2@x.com"])     # both parents
        self.assertEqual((self.sent[0]["next"], self.sent[0]["pdf"]), ("2027-01-24", b"%PDF"))

    def test_undo_approval(self):
        self.post("/reports/mock_test_1/u1/approve")
        self.post("/reports/mock_test_1/u1/approve", {"undo": "1"})
        self.assertEqual(self.status("u1"), "Ready")
        self.assertEqual(self.post("/reports/mock_test_1/u1/approve", {"undo": "1"}).status, 409)

    def test_correction_after_approval_needs_fresh_approval(self):
        self.post("/reports/mock_test_1/u1/approve")
        self.post("/review/mock_test_1/u1", {"student_id": "200001"})
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual(r["status"], "Ready")
        self.assertNotIn("approved_at", r)

    def test_approve_all_then_email_all_sends_only_approved(self):
        support.make_result("mock_test_1", "u4", "200002", status="Needs review", flagged=("RC1",))
        res = self.post("/reports/mock_test_1/approve-all")
        self.assertEqual(res.location, "/reports?test=mock_test_1&approved=3")
        self.assertEqual(self.status("u4"), "Needs review")                # not approved
        self.post("/reports/mock_test_1/u2/approve", {"undo": "1"})       # Ben back to Ready

        res = self.post("/reports/mock_test_1/send-all")
        self.assertEqual(res.location, "/reports?test=mock_test_1&sending=1")
        self.assertEqual([s["name"] for s in self.sent], ["Ava Lee"])      # Ben not approved, Cy opted out
        self.assertEqual([self.status(u) for u in ("u1", "u2", "u3")], ["Sent", "Ready", "Approved"])

    def test_reports_page_shows_the_steps(self):
        self.post("/reports/mock_test_1/u1/approve")
        page = call(app.app, "GET", "/reports?test=mock_test_1").text
        self.assertIn("Approve all (2)", page)
        self.assertIn("Email approved (1)", page)

    def test_removed_student_cannot_be_sent(self):
        self.post("/reports/mock_test_1/u2/approve")
        self.post("/students/200002/delete")
        self.assertEqual(self.post("/reports/mock_test_1/u2/send").status, 400)


if __name__ == "__main__":
    unittest.main()
