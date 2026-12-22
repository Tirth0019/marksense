"""Online results (Testmoz): one CSV per subject, checked against that subject's answer key,
then an ordinary sheet (scored, reported, emailed). Client, 22 Dec 2026."""
import json
import unittest

import support
from support import call

import app
import online_import
import parent_reports
import settings
import storage

PATTERN = {"RC": "ABCD", "QR": "BCDA", "AR": "CDAB"}   # a different key per subject
N = settings.QUESTIONS_PER_SECTION


def key_for(code):
    return [PATTERN[code][(q - 1) % 4] for q in range(1, N + 1)]


def make_key():
    key = {"test_id": "mock_test_1", "title": "Mock 1", "date": "2026-12-20",
           "sections": {s["code"]: [{"q": q, "answer": key_for(s["code"])[q - 1],
                                     "skill": "Skill A" if q % 2 else "Skill B",
                                     "unit": f"Passage {1 + (q - 1) // 7}", "topic": "Topic"}
                                    for q in range(1, N + 1)] for s in settings.SECTIONS}}
    (settings.KEYS_DIR / "mock_test_1.json").write_text(json.dumps(key))
    support._engine_key(key)
    return key


def moz_csv(people, points_each=1):
    """people: [(name, answers list)] -> a Testmoz export, scored the way Testmoz scores it."""
    head = "Name,Start Datetime,End Datetime,Time,Percent,Points Earned,Points Possible" + "," * N
    lines = ["\ufeff" + head]
    for name, answers, right in people:
        pct = round(100 * right / N)
        lines.append(f"{name},2026-12-20 13:56:36+08:00,2026-12-20 14:19:27+08:00,0:22:47,{pct},"
                     f"{right * points_each:.2f},{N * points_each:.2f}," + ",".join(a or "" for a in answers))
    lines.append("," * (N + 6))   # Testmoz ends with an empty row
    return "\n".join(lines).encode("utf-8")


def answers(code, wrong=(), blank=()):
    k = key_for(code)
    out = []
    for q in range(1, N + 1):
        if q in blank:
            out.append(None)
        elif q in wrong:
            out.append("D" if k[q - 1] != "D" else "A")
        else:
            out.append(k[q - 1])
    return out, N - len(wrong) - len(blank)


class OnlineResultsTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        make_key()
        support.add_student("101", "Mahi Bhargava")
        support.add_student("102", "Ibraheem Syed")
        support.add_student("103", "Bryan Hong")

    def upload(self, code, people, points_each=1):
        return call(app.app, "POST", "/reports/mock_test_1/online", {"subject": code},
                    files={"file": ("results.csv", moz_csv(people, points_each), "text/csv")})

    def token(self, page):
        return page.text.split('name="token" value="')[1].split('"')[0]

    def save(self, page, picks, **extra):
        data = {"token": self.token(page), **{f"student_{i}": sid for i, sid in picks.items()}, **extra}
        return call(app.app, "POST", "/reports/mock_test_1/online/save", data)

    def sheet(self, sid):
        return online_import.existing_sheet("mock_test_1", sid)

    def test_parse_and_mark_like_testmoz(self):
        a, right = answers("RC", wrong=(3, 9), blank=(35,))
        rows = online_import.parse(moz_csv([("Mahi.B", a, right)]))
        self.assertEqual(len(rows), 1)                             # the empty last row is ignored
        self.assertEqual((rows[0]["name"], rows[0]["answers"][34]), ("Mahi.B", None))
        key = storage.load_key("mock_test_1")
        self.assertEqual(online_import.check(rows[0], key, "RC"),
                         {"right": 32, "of": N, "ok": True, "answered": 34})
        self.assertEqual(online_import.best_subject(rows, key), "RC")
        two = online_import.parse(moz_csv([("X", a, right)], points_each=2))   # 2 points a question
        self.assertTrue(online_import.check(two[0], key, "RC")["ok"])

    def test_not_a_testmoz_file(self):
        res = call(app.app, "POST", "/reports/mock_test_1/online", {"subject": "RC"},
                   files={"file": ("x.csv", b"a,b,c\n1,2,3\n", "text/csv")})
        self.assertEqual(res.status, 400)
        self.assertIn("not a Testmoz results export", res.text)

    def test_subject_must_be_chosen(self):
        a, right = answers("RC")
        res = call(app.app, "POST", "/reports/mock_test_1/online", {"subject": ""},
                   files={"file": ("x.csv", moz_csv([("Mahi", a, right)]), "text/csv")})
        self.assertIn("Choose which subject", res.text)

    def test_wrong_subject_is_refused_and_the_right_one_named(self):
        a, right = answers("QR", wrong=(1,))
        res = self.upload("RC", [("Mahi", a, right)])
        self.assertEqual(res.status, 400)
        self.assertIn("does not match the Mock 1 Reading Comprehension answer key", res.text)
        self.assertIn("It does fit Quantitative Reasoning", res.text)
        self.assertIsNone(self.sheet("101"))

    def test_questions_in_another_order_are_refused(self):
        a, right = answers("QR", wrong=(1, 2))
        shuffled = a[5:] + a[:5]      # Testmoz test built in a different order
        res = self.upload("QR", [("Mahi", shuffled, right)])
        self.assertEqual(res.status, 400)
        self.assertIn("different order", res.text)

    def test_three_subjects_make_one_verified_online_sheet(self):
        for code, wrong in (("RC", (2,)), ("QR", (1, 5)), ("AR", ())):
            a, right = answers(code, wrong=wrong)
            page = self.upload(code, [("IBRAHEEM SYED", a, right)])
            self.assertEqual(page.status, 200)
            self.assertIn("Ibraheem Syed (102)</option>", page.text.replace('selected>', '>'))
            self.assertIn('value="102" selected', page.text)            # matched by name
            res = self.save(page, {0: "102"})
            self.assertEqual(res.status, 303)
            r = self.sheet("102")
            if code != "AR":
                self.assertEqual(r["status"], "Uploaded")                 # waits for the other subjects
        r = self.sheet("102")
        self.assertEqual((r["source"], r["status"], r["verified_by"]), ("online", "Verified", "Testmoz import"))
        self.assertEqual(sorted(r["online"]), ["AR", "QR", "RC"])
        self.assertEqual(r["online"]["QR"]["right"], N - 2)
        import marking
        sc = marking.score(r, storage.load_key("mock_test_1"))["sections"]
        self.assertEqual((sc["RC"]["correct"], sc["QR"]["correct"], sc["AR"]["correct"]), (N - 1, N - 2, N))
        self.assertEqual(len([x for x in storage.list_results("mock_test_1") if x.get("student_id") == "102"]), 1)

    def test_online_student_gets_a_report(self):
        for code in ("RC", "QR", "AR"):
            a, right = answers(code)
            self.save(self.upload(code, [("Ibraheem Syed", a, right)]), {0: "102"})
        r = self.sheet("102")
        support.set_writing(r, 60)
        storage.save_result(r)
        parent_reports.build("mock_test_1")
        self.assertTrue((settings.REPORT_DIR / "mock_test_1" / "parent" / "102.pdf").exists())
        page = call(app.app, "GET", "/reports?test=mock_test_1").text
        self.assertIn("Online results (Testmoz)", page)
        self.assertIn('title="3 subject(s) taken online on Testmoz">Online</span>', page)
        self.assertIn('href="/reports/mock_test_1/%s/pdf"' % r["upload_id"], page)

    def test_missing_subject_is_shown_and_verify_counts_it_blank(self):
        a, right = answers("RC")
        self.save(self.upload("RC", [("Ibraheem Syed", a, right)]), {0: "102"})
        r = self.sheet("102")
        review = call(app.app, "GET", f"/review/mock_test_1/{r['upload_id']}").text
        self.assertIn("No Testmoz file yet for Quantitative Reasoning, Abstract Reasoning", review)
        self.assertIn("Taken online: no sheet photo", review)
        call(app.app, "POST", f"/review/mock_test_1/{r['upload_id']}", {"action": "verify"})
        self.assertEqual(self.sheet("102")["status"], "Verified")

    def test_section_goes_into_the_existing_paper_sheet(self):
        r = support.make_result("mock_test_1", "u1", "101", answer="A", status="Approved", writing=60)
        for q in range(1, N + 1):                      # Reading left blank on paper (sat it online)
            r["questions"][f"RC{q}"]["answer"] = None
        storage.save_result(r)
        a, right = answers("RC", wrong=(4,))
        page = self.upload("RC", [("Mahi.B", a, right)])
        self.assertIn('value="101" selected', page.text)
        self.save(page, {0: "101"})
        r = self.sheet("101")
        self.assertEqual(r["upload_id"], "u1")                          # same sheet, not a second one
        self.assertEqual(r["status"], "Verified")                       # approval to give again
        self.assertEqual(r["questions"]["RC1"]["answer"], "A")
        self.assertEqual(r["questions"]["QR1"]["answer"], "A")          # paper sections untouched
        self.assertEqual(list(r["online"]), ["RC"])

    def test_paper_sheet_with_answers_is_never_replaced_by_itself(self):
        support.make_result("mock_test_1", "u1", "101", answer="A", status="Verified", writing=60)
        a, right = answers("RC")
        page = self.upload("RC", [("Mahi Bhargava", a, right)])
        self.assertIn("already has 35 Reading Comprehension answers", page.text)
        self.assertNotIn('value="101" selected', page.text)            # the tutor must choose on purpose

    def test_new_student_from_the_file(self):
        a, right = answers("RC")
        page = self.upload("RC", [("Lucas Tenefrancia", a, right)])
        self.assertIn("No student on the list matches", page.text)
        res = self.save(page, {0: "new"}, year_0="Year 6", email_0="lucas.parent@example.com")
        self.assertEqual(res.status, 303)
        sid, s = next((k, v) for k, v in storage.load_students().items() if v["name"] == "Lucas Tenefrancia")
        self.assertEqual((s["year"], s["parent_email"]), ("Year 6", "lucas.parent@example.com"))
        self.assertEqual(self.sheet(sid)["online"]["RC"]["right"], N)
        students_page = call(app.app, "GET", "/students").text
        self.assertIn("Online · Mock 1", students_page)

    def test_two_rows_for_one_student_is_refused(self):
        a, right = answers("RC")
        page = self.upload("RC", [("Mahi", a, right), ("Mahi B", a, right)])
        res = self.save(page, {0: "101", 1: "101"})
        self.assertEqual(res.status, 400)
        self.assertIn("chosen for two rows", res.text)
        self.assertIsNone(self.sheet("101"))

    def test_sent_report_cannot_change(self):
        support.make_result("mock_test_1", "u1", "101", answer=None, status="Sent", writing=60)
        a, right = answers("RC")
        page = self.upload("RC", [("Mahi", a, right)])
        self.assertIn("already emailed", page.text)
        res = self.save(page, {0: "101"})
        self.assertEqual(res.status, 400)

    def test_name_matching(self):
        st = {"1": {"name": "Mahi Bhargava"}, "2": {"name": "Ibraheem Syed"}, "3": {"name": "Mahima Shah"}}
        self.assertEqual(online_import.match_student("Mahi.B", st), "1")
        self.assertEqual(online_import.match_student("IBRAHEEM SYED", st), "2")
        self.assertEqual(online_import.match_student("Ibraheem", st), "2")
        self.assertIsNone(online_import.match_student("Mahi", st))       # Mahi or Mahima: ambiguous
        self.assertIsNone(online_import.match_student("Lucas", st))
        self.assertIsNone(online_import.match_student("", st))

    def test_scaled_tables_apply_to_online_students(self):
        """Mock 1 Reading's scale (config/score_scaling.csv) works on online answers the same way."""
        import marking
        a, right = answers("RC", wrong=(1, 2))
        self.save(self.upload("RC", [("Ibraheem Syed", a, right)]), {0: "102"})
        sc = marking.score(self.sheet("102"), storage.load_key("mock_test_1"))["sections"]["RC"]
        table = marking.scaling(storage.load_key("mock_test_1")).get("Reading Comprehension")
        self.assertEqual(sc["scaled"], table[N - 2] if table else round((N - 2) / N * 100, 1))


if __name__ == "__main__":
    unittest.main()
