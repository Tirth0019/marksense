"""The parent report engine (her generator) and MarkSense's exporter into it."""
import csv
import unittest
from unittest import mock

import support
from support import call
from sheet_images import draw_sheet, random_answers, save

import app
import marking
import parent_reports
import settings
import storage
from report_engine import generate_report as eng
from report_engine import rules

REAL = support.ROOT / "report_engine"
REAL_BANKS = REAL / "banks"
SAMPLE = REAL / "examples" / "responses_mock1_SAMPLE.csv"
TEMPLATE = REAL / "examples" / "responses_TEMPLATE.csv"

# Read off her sample PDFs (output/*_Mock1_Report.pdf in her zip): correct of 35 for Reading,
# Quantitative, Abstract; section scores as printed; Writing; total; her band -> band now.
HER_PDFS = {
    "120101": ((26, 23, 21), (74, 66, 60), 64, 264, "Excellent", "Likely well prepared"),      # Ava Thompson
    "120102": ((28, 29, 23), (80, 83, 66), 72, 301, "Excellent", "Likely well prepared"),      # Liam Chen
    "120103": ((21, 16, 20), (60, 46, 57), 55, 218, "Very good", "Developing"),  # Zara
    "120104": ((22, 21, 18), (63, 60, 51), 60, 234, "Very good", "Some improvement needed"),   # Noah Williams
    "120105": ((25, 28, 22), (71, 80, 63), 68, 282, "Excellent", "Likely well prepared"),      # Isla Nguyen
    "120106": ((21, 12, 15), (60, 34, 43), 48, 185, "Good", "Building foundations"),                   # Ethan Brown
}
HER_CLASS = {"Reading Comprehension": 68, "Quantitative Reasoning": 61, "Abstract Reasoning": 57, "Writing": 61}


def real_banks_present() -> bool:
    return all((REAL_BANKS / f).exists() for f in support.BANK_FILES.values())


class HerConfigTest(unittest.TestCase):
    """Her zip, with her WhatsApp answers applied."""

    def read(self, name):
        with open(REAL / "config" / name, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_four_bands_out_of_400_same_as_settings(self):
        bands = [(int(r["min_total"]), r["band"]) for r in self.read("score_bands.csv")]
        self.assertEqual(bands, [(245, "Likely well prepared"), (220, "Some improvement needed"),
                                 (200, "Developing"), (0, "Building foundations")])
        self.assertEqual(bands, [(m, name) for m, name, _ in settings.BANDS])

    def test_header_kept_and_sample_writing_note_removed(self):
        centre = {r["key"]: r["value"] for r in self.read("centre.csv")}
        self.assertEqual((centre["report_title"], centre["test_name"]), ("Selective Entrance", "GATE / ASET practice test"))
        self.assertTrue((REAL / centre["logo"]).exists())
        self.assertNotIn("writing_note", centre)

    def test_section_names_exactly(self):
        names = [d[0] for d in eng.SECTION_DEFS] + ["Writing"]
        self.assertEqual(names, ["Reading Comprehension", "Quantitative Reasoning", "Abstract Reasoning", "Writing"])
        self.assertEqual(names, [s["label"] for s in settings.SECTIONS] + [settings.WRITING["label"]])

    def test_her_skill_thresholds_are_the_only_ones(self):
        self.assertEqual((rules.STRONG_FROM, rules.DEVELOPING_FROM, rules.MIN_Q), (70, 45, 3))
        self.assertIs(eng.STRONG_FROM, rules.STRONG_FROM)
        for old in ("SKILL_STRONG_PCT", "SKILL_WEAK_PCT", "SKILL_MIN_QUESTIONS"):
            self.assertFalse(hasattr(settings, old), old)

    def test_cutoffs_off_by_default_values_kept(self):
        self.assertFalse(rules.SHOW_CUTOFFS)                       # client 18 Dec: no cut-off list
        tiers = [(float(r["min_total"]), r["schools"]) for r in self.read("school_cutoffs.csv")]
        self.assertEqual([t for t, _ in tiers], [249.33, 237.16, 228.95, 214.69])
        self.assertIn("Perth Modern School (249.33)", tiers[0][1])
        self.assertNotIn("Example", (REAL / "config" / "school_cutoffs.csv").read_text())


@unittest.skipUnless(real_banks_present(), "her question banks are not in report_engine/banks/")
class HerSampleThroughTheEngineTest(unittest.TestCase):
    """responses_mock1_SAMPLE.csv gives the numbers on her sample PDFs. Only the bands differ."""

    @classmethod
    def setUpClass(cls):
        cls.inp = eng.load_inputs("Mock 1", str(SAMPLE), str(REAL_BANKS), str(REAL / "config"))
        cls.inp["scaling"] = {}   # her sample PDFs predate the Mock 1 Reading scale (test_score_scaling.py)
        cls.a = {sid: eng.analyse(sid, cls.inp) for sid in cls.inp["students"]}

    def test_section_scores_and_correct_counts(self):
        self.assertEqual(sorted(self.a), sorted(HER_PDFS))
        for sid, (correct, shown, writing, total, _, _) in HER_PDFS.items():
            with self.subTest(sid):
                a = self.a[sid]
                secs = [s for s, _ in self.inp["sections"]]
                got = tuple(sum(q["res"] == "right" for q in a["rows"] if q["section"] == s) for s in secs)
                self.assertEqual(got, correct)
                self.assertEqual(tuple(round(a["scores"][s]) for s in secs), shown)
                self.assertEqual((a["scores"]["Writing"], round(a["total"]), a["max_total"]), (writing, total, 400))

    def test_totals_same_bands_are_her_four(self):
        for sid, (_, _, _, total, _, band) in HER_PDFS.items():
            with self.subTest(sid):
                self.assertEqual(self.a[sid]["band"], band)
                self.assertEqual(settings.band_for(self.a[sid]["total"])[0], band)

    def test_class_averages(self):
        a = self.a["120101"]
        self.assertFalse(a["show_class"])                 # client, 20 Dec: no class averages on reports
        self.assertEqual((a["class_avg"], a["class_total"]), ({}, None))
        from report_engine import rules
        with mock.patch.object(eng, "SHOW_CLASS", True):  # the old figures if it is ever switched back on
            a = eng.analyse("120101", self.inp)
        self.assertEqual({k: round(v) for k, v in a["class_avg"].items()}, HER_CLASS)
        self.assertEqual((round(a["class_total"]), a["n_students"]), (247, 6))
        self.assertFalse(rules.SHOW_CLASS)

    def test_ava_page_three(self):
        a = self.a["120101"]
        self.assertEqual([(f["name"], f["lost"]) for f in a["focus"]],
                         [("Different speeds or directions", 7), ("Track several things at once", 6),
                          ("Inference", 5)])      # QR papers renumbered to the final folder, 15 Dec
        self.assertEqual([s["name"] for s in a["strengths"]], ["Evaluative", "Use rows and columns together",
                                                               "Model a word problem"])
        self.assertEqual((a["gain"], round(a["projected"])), (9, 290))

    def test_marksense_scores_the_same_sheets_the_same(self):
        """The web app's own marking (screen, correction sheet) agrees with her engine."""
        for sid, a in self.a.items():
            with self.subTest(sid), mock.patch.object(marking, "scaling", lambda key: {}):
                result = support.set_writing({"questions": {q: {"answer": v, "flagged": False}
                                                            for q, v in _answers(a).items()}, "overrides": {}},
                                             a["scores"]["Writing"])
                sc = marking.score(result, _key_from_bank(self.inp))
                self.assertAlmostEqual(sc["total"], a["total"], places=0)


def _key_from_bank(inp):
    code = {s["label"]: s["code"] for s in settings.SECTIONS}
    key = {"test_id": "x", "title": "Mock 1", "sections": {}}
    for q in inp["bank"].values():
        key["sections"].setdefault(code[q["section"]], []).append(
            {"q": int(q["question"]), "answer": q["answer"], "skill": q["skill"]})
    return key


def _answers(a):
    code = {s["label"]: s["code"] for s in settings.SECTIONS}
    return {f"{code[q['section']]}{q['question']}": q["given"] or None for q in a["rows"]}


# ---------------------------------------------------------------- MarkSense -> engine
class ExporterTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        support.add_student("201", "Ava Lee", year="Year 5")
        support.add_student("202", "Ben Kim", year="Year 4")
        support.add_student("203", "Cy Ng")
        r = support.make_result("mock_test_1", "u1", "201", status="Approved", writing=71.5)
        r["questions"]["RC2"]["answer"] = None           # left blank
        r["overrides"]["QR3"] = "C"                      # tutor's correction wins
        storage.save_result(r)
        support.make_result("mock_test_1", "u2", "202", answer="B", status="Verified", writing=40)
        support.make_result("mock_test_1", "u3", "203", status="Sent", writing=55)
        support.make_result("mock_test_1", "u9", "203", status="Retake photo")   # discarded: ignored

    def test_rows_follow_her_template_exactly(self):
        rows = parent_reports.export_rows("mock_test_1")
        with open(TEMPLATE, newline="", encoding="utf-8") as f:
            header = next(csv.reader(f))
        self.assertEqual(parent_reports.COLUMNS, header)
        extra = (parent_reports.RUBRIC, parent_reports.FEEDBACK)
        card = [r for r in rows if r["section"] in extra]
        rows = [r for r in rows if r["section"] not in extra]
        self.assertEqual(len(rows), 3 * (3 * 35 + 1))
        self.assertEqual(len(card), 3 * len(marking.writing_rubric()))       # no comments entered
        ava_card = {r["question"]: r["response"] for r in card if r["student_id"] == "201"}
        self.assertEqual(sum(float(v) for v in ava_card.values()), 71.5)
        ava = [r for r in rows if r["student_id"] == "201"]
        self.assertEqual(ava[0], {"mock": "Mock 1", "student_id": "201", "student_name": "Ava Lee",
                                  "year_level": "Year 5", "section": "Reading Comprehension",
                                  "question_id": "RD-P1-Q01", "question": "1", "response": "A"})
        by_id = {r["question_id"]: r for r in ava}
        self.assertEqual(by_id["RD-P1-Q02"]["response"], "")           # blank stays blank
        self.assertEqual(by_id["QR-P1-Q03"]["response"], "C")
        self.assertEqual(by_id["AR-P1-Q35"]["section"], "Abstract Reasoning")
        self.assertEqual(ava[-1], {"mock": "Mock 1", "student_id": "201", "student_name": "Ava Lee",
                                   "year_level": "Year 5", "section": "Writing", "question_id": "WR-P1",
                                   "question": "", "response": "71.5"})
        self.assertEqual({r["year_level"] for r in rows if r["student_id"] == "202"}, {"Year 4"})

    def test_csv_download_parses_back(self):
        res = call(app.app, "GET", "/reports/mock_test_1/responses.csv")
        self.assertEqual(res.status, 200)
        back = list(csv.DictReader(res.text.splitlines()))
        self.assertEqual(back, parent_reports.export_rows("mock_test_1"))

    def test_a_sheet_that_is_not_ready_waits_alone(self):
        """Client, 20 Dec: one unfinished sheet never holds up anyone else's report."""
        cases = {
            "unchecked sheet": (lambda: support.make_result("mock_test_1", "u4", "204", status="Uploaded"),
                                "204: sheet still to check", {"201", "202", "203"}),
            "no writing": (lambda: support.make_result("mock_test_1", "u2", "202", status="Verified"),
                           "Ben Kim: Writing mark missing", {"201", "203"}),
            "no year": (lambda: support.add_student("203", "Cy Ng", year=""), "Cy Ng: Year not set", {"201", "202"}),
            "two sheets": (lambda: support.make_result("mock_test_1", "u5", "202", status="Verified", writing=1),
                           "Ben Kim: more than one sheet", {"201", "203"}),
        }
        for label, (change, message, built) in cases.items():
            with self.subTest(label):
                self.setUp()
                change()
                rows = parent_reports.export_rows("mock_test_1")          # the others still go through
                self.assertEqual({r["student_id"] for r in rows}, built)
                st = parent_reports.status("mock_test_1")
                self.assertNotEqual(st["state"], "waiting")
                self.assertIn(message, " ".join(st["skipped"]))

    def test_nothing_ready_yet_says_why(self):
        for u in ("u1", "u2", "u3"):
            r = storage.load_result("mock_test_1", u)
            r["status"] = "Uploaded"
            storage.save_result(r)
        with self.assertRaises(parent_reports.NotReady) as ctx:
            parent_reports.export_rows("mock_test_1")
        self.assertIn("No report can be built yet", " ".join(ctx.exception.problems))
        self.assertEqual(parent_reports.status("mock_test_1")["state"], "waiting")


class BuildTest(unittest.TestCase):
    """All reports of a mock are built together, from the same inputs."""

    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        for i, (sid, name) in enumerate((("201", "Ava Lee"), ("202", "Ben Kim"), ("203", "Cy Ng"))):
            support.add_student(sid, name)
            support.make_result("mock_test_1", f"u{i}", sid, answer="AB"[i % 2], status="Verified", writing=50 + i)

    def test_builds_once_for_everyone_and_reports_go_stale_on_any_change(self):
        self.assertEqual(parent_reports.status("mock_test_1")["state"], "stale")
        m = parent_reports.build("mock_test_1")
        self.assertEqual((m["class_size"], sorted(m["students"])), (3, ["201", "202", "203"]))
        out = settings.REPORT_DIR / "mock_test_1" / "parent"
        self.assertEqual(sorted(p.name for p in out.glob("*.pdf")), ["201.pdf", "202.pdf", "203.pdf"])
        self.assertEqual(parent_reports.status("mock_test_1")["state"], "ready")
        r = storage.load_result("mock_test_1", "u2")
        support.set_writing(r, 80)                         # Cy's mark changes every class average
        storage.save_result(r)
        self.assertEqual(parent_reports.status("mock_test_1")["state"], "stale")
        with self.assertRaises(parent_reports.Unavailable):
            parent_reports.current_pdf("mock_test_1", "201")

    def test_reports_page_shows_build_state_and_starts_a_due_build(self):
        page = call(app.app, "GET", "/reports?test=mock_test_1").text
        self.assertIn("being updated", page)
        with mock.patch.object(parent_reports, "AUTO", True):
            page = call(app.app, "GET", "/reports?test=mock_test_1").text   # page load starts the build
        self.assertIn("Parent reports built", page)
        self.assertIn("for 3 students", page)
        self.assertIn('href="/reports/mock_test_1/u0/pdf"', page)

    def test_last_writing_mark_starts_the_build(self):
        r = storage.load_result("mock_test_1", "u1")
        support.set_writing(r, None)
        storage.save_result(r)
        with mock.patch.object(parent_reports, "AUTO", True):
            st = parent_reports.kick("mock_test_1")                      # the other two are built anyway
            self.assertEqual(st["state"], "ready")
            self.assertEqual(sorted(st["manifest"]["students"]), ["201", "203"])
            self.assertIn("Ben Kim: Writing mark missing", " ".join(st["skipped"]))
            call(app.app, "POST", "/results/mock_test_1/u1/writing", support.writing_form(66))
        st = parent_reports.status("mock_test_1")
        self.assertEqual(st["state"], "ready")
        self.assertEqual(sorted(st["manifest"]["students"]), ["201", "202", "203"])

    def test_bank_that_disagrees_with_the_key_is_refused(self):
        bank = settings.ENGINE_BANKS_DIR / "question_bank_QR.csv"
        bank.write_text(bank.read_text().replace("QR-P1-Q07,Quantitative Reasoning,QR Paper 1,7,A",
                                                 "QR-P1-Q07,Quantitative Reasoning,QR Paper 1,7,D"))
        with self.assertRaises(parent_reports.NotReady) as ctx:
            parent_reports.build("mock_test_1")
        self.assertIn("QR-P1-Q07 answer/skill differs", str(ctx.exception))
        st = parent_reports.status("mock_test_1")
        self.assertEqual(st["state"], "failed")
        self.assertIn("does not match", call(app.app, "GET", "/reports?test=mock_test_1").text)

    def test_missing_banks_say_what_to_copy(self):
        for p in settings.ENGINE_BANKS_DIR.glob("*.csv"):
            p.unlink()
        with self.assertRaises(parent_reports.NotReady) as ctx:
            parent_reports.build("mock_test_1")
        self.assertIn("report_engine/banks/", str(ctx.exception))


class WritingRequiredTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        support.add_student("201", "Ava Lee")
        support.add_student("202", "Ben Kim")
        support.make_result("mock_test_1", "u1", "201", status="Verified", writing=60)
        support.make_result("mock_test_1", "u2", "202", status="Verified")        # no Writing

    def test_engine_refuses_a_missing_writing_mark(self):
        with open(TEMPLATE, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        rows[-1]["response"] = ""
        bank = str(settings.ENGINE_BANKS_DIR)
        with self.assertRaisesRegex(ValueError, "Writing mark missing for 1 student"):
            eng.load_inputs("Mock 1", rows, bank, str(settings.ENGINE_CONFIG_DIR))

    def test_mock_is_not_built_approved_or_sent_without_it(self):
        parent_reports.build("mock_test_1")
        built = settings.REPORT_DIR / "mock_test_1" / "parent"
        self.assertTrue((built / "201.pdf").exists())                           # Ava doesn't wait for Ben
        self.assertFalse((built / "202.pdf").exists())
        own = call(app.app, "GET", "/reports/mock_test_1/u2/pdf")
        self.assertEqual(own.status, 409)
        self.assertIn("Enter the Writing mark first", own.text)
        other = call(app.app, "GET", "/reports/mock_test_1/u1/pdf")
        self.assertEqual(other.status, 200)
        self.assertEqual(call(app.app, "POST", "/reports/mock_test_1/u2/approve").status, 409)
        page = call(app.app, "GET", "/reports?test=mock_test_1").text
        self.assertNotIn("Not marked yet", page)
        self.assertNotIn("out of 300", page)


class CutoffsHiddenTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        for i, sid in enumerate(("201", "202", "203")):
            support.add_student(sid, f"Kid {i}")
            support.make_result("mock_test_1", f"u{i}", sid, status="Verified", writing=60)

    def test_cutoff_list_shown_and_can_be_switched_off(self):
        """Client 16 Dec: the published cut-offs as a plain rounded list, never the mock total against them."""
        from report_engine import simple_report
        with mock.patch.object(simple_report, "cutoff_table", wraps=simple_report.cutoff_table) as table, \
                mock.patch.object(eng._cutoffs, "draw") as chart:
            with mock.patch.object(settings, "SHOW_CUTOFFS", True):
                parent_reports.build("mock_test_1")
            self.assertEqual(table.call_count, 3)
            with mock.patch.object(settings, "SHOW_CUTOFFS", False):
                self.assertEqual(parent_reports.status("mock_test_1")["state"], "stale")   # switch = rebuild
                parent_reports.build("mock_test_1")
            self.assertEqual(table.call_count, 3)
            chart.assert_not_called()                     # no chart with the student's total on it

    def test_where_the_score_sits(self):
        from report_engine import cutoffs
        schools = cutoffs.load_schools(str(REAL / "config"))
        self.assertEqual(len(schools), 9)
        s = lambda total: cutoffs.sentence({"first": "Ava", "total": total}, schools)   # noqa: E731
        self.assertIn("above every cut-off", s(264))
        self.assertIn("above the cut-off for 1 of the 9 schools", s(215))
        self.assertIn("Duncraig SHS (223.92), <b>9 marks</b> away", s(215))
        self.assertIn("nearest cut-off shown is Fremantle College (214.69), <b>6 marks</b> away", s(209))

    def test_goal_box_names_no_tier_when_hidden(self):
        cutoffs = [{"min_total": "300", "schools": "A"}, {"min_total": "250", "schools": "B"}]
        a = {"gain": 10, "gain_pts": 28.6, "total": 240, "projected": 268.6}
        self.assertNotIn("line", eng.goal_text({**a, "show_cutoffs": False}, cutoffs))
        self.assertIn("past the 250+ line", eng.goal_text({**a, "show_cutoffs": True}, cutoffs))


class EndToEndTest(unittest.TestCase):
    """A photographed sheet -> check -> Writing mark -> exporter -> report: the same numbers throughout."""

    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        support.add_student("245", "Ava Lee", year="Year 4")
        support.add_student("202", "Ben Kim")
        support.add_student("203", "Cy Ng")
        support.make_result("mock_test_1", "u2", "202", answer="B", status="Verified", writing=40)
        support.make_result("mock_test_1", "u3", "203", status="Approved", writing=75)

    def test_uploaded_sheet_to_report(self):
        answers = random_answers(7)
        for q in ("RC5", "QR30", "AR35"):
            answers.pop(q)                                  # left blank on the sheet
        photo = save(draw_sheet("245", answers), support.TMP / "e2e.jpg").read_bytes()
        res = call(app.app, "POST", "/scan", {"test_id": "mock_test_1"},
                   files={"photos": ("sheet.jpg", photo, "image/jpeg")})
        self.assertEqual(res.status, 303)
        r = next(r for r in storage.list_results("mock_test_1") if r.get("student_id") == "245")
        self.assertEqual(r["status"], "Uploaded")
        res = call(app.app, "POST", f"/review/mock_test_1/{r['upload_id']}",
                   {"student_id": "245", **support.writing_form(62.5), "action": "verify"})
        self.assertEqual(res.status, 303)
        r = storage.load_result("mock_test_1", r["upload_id"])
        self.assertEqual((r["status"], r["writing"]), ("Verified", 62.5))

        rows = parent_reports.export_rows("mock_test_1")
        mine = {x["question_id"]: x["response"] for x in rows if x["student_id"] == "245"}
        self.assertEqual(mine["RD-P1-Q05"], "")
        self.assertEqual(mine["QR-P1-Q01"], answers["QR1"])
        self.assertEqual(mine["WR-P1"], "62.5")

        parent_reports.build("mock_test_1")
        inp = eng.load_inputs("Mock 1", rows, str(settings.ENGINE_BANKS_DIR), str(settings.ENGINE_CONFIG_DIR))
        a = eng.analyse("245", inp)
        sc = marking.score(r, storage.load_key("mock_test_1"))
        for sec in settings.SECTIONS:
            right = sum(q["res"] == "right" for q in a["rows"] if q["section"] == sec["label"])
            self.assertEqual(right, sc["sections"][sec["code"]]["correct"], sec["label"])
            self.assertAlmostEqual(a["scores"][sec["label"]], sc["sections"][sec["code"]]["scaled"], places=1)
        self.assertEqual(a["scores"]["Writing"], 62.5)
        self.assertAlmostEqual(a["total"], sc["total"], places=1)
        self.assertEqual((a["year"], a["band"]), ("Year 4", settings.band_for(sc["total"])[0]))
        self.assertEqual(sum(q["res"] == "blank" for q in a["rows"]), 3)
        pdf = call(app.app, "GET", f"/reports/mock_test_1/{r['upload_id']}/pdf")
        self.assertEqual((pdf.status, pdf.body[:4]), (200, b"%PDF"))
        self.assertGreaterEqual(pdf.body.count(b"/Type /Page\n"), 3)   # the Classic report flows: 3-5 pages


if __name__ == "__main__":
    unittest.main()
