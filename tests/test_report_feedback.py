"""The client's December 2026 report feedback (v1.1): palette, circles, per-subject charts, four bands,
safer wording, the Writing card, skill descriptions, this week's plan and the correction-sheet column."""
import csv
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support

import corrections
import marking
import parent_reports
import settings
import storage
from report_engine import generate_report as eng
from report_engine import rules

REAL = support.ROOT / "report_engine"
SAMPLE = REAL / "examples" / "responses_mock1_SAMPLE.csv"


def setUpModule():
    support.reset()   # the test copy of report_engine/config (with writing_rubric.csv)


def real_banks_present() -> bool:
    return all((REAL / "banks" / f).exists() for f in support.BANK_FILES.values())


def sample_rows(blank=(), rubric=True, next_step="Use paragraphs for each new idea."):
    """Her sample responses, optionally with some answers blanked and the Writing card rows added."""
    with open(SAMPLE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        if (r["student_id"], r["section"], int(r["question"] or 0)) in blank:
            r = {**r, "response": ""}
        out.append(r)
        if r["section"] == "Writing" and rubric:
            marks = support.split_writing(float(r["response"]))
            out += [{**r, "section": parent_reports.RUBRIC, "question_id": "", "question": k, "response": f"{v:g}"}
                    for k, v in marks.items()]
            out += [{**r, "section": parent_reports.FEEDBACK, "question_id": "", "question": "strength",
                     "response": "Clear central idea."},
                    {**r, "section": parent_reports.FEEDBACK, "question_id": "", "question": "next",
                     "response": next_step}]
    return out


def printed_text(student_id, rows):
    """Every string the report draws for this student (txt and paragraphs), as one text."""
    seen = []
    real_txt, real_para = eng.Pdf.txt, eng.Pdf.para

    def txt(self, s, *a, **k):
        seen.append(str(s))
        return real_txt(self, s, *a, **k)

    def para(self, s, *a, **k):
        seen.append(str(s))
        return real_para(self, s, *a, **k)

    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(eng.Pdf, "txt", txt), \
            mock.patch.object(eng.Pdf, "para", para):
        inp = eng.load_inputs("Mock 1", rows, str(REAL / "banks"), str(REAL / "config"))
        eng.build_report(student_id, "Mock 1", None, inp=inp, path=str(Path(tmp) / "r.pdf"))
    return " ".join(seen)


class ConfigTest(unittest.TestCase):
    def read(self, name):
        with open(REAL / "config" / name, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_her_palette(self):
        self.assertEqual((eng.NAVY, eng.ORANGE, eng.BLUE), ("#243162", "#F5953E", "#376BDF"))
        self.assertEqual(eng.SEC_COL["Reading Comprehension"], eng.NAVY)
        self.assertEqual(eng.SEC_COL["Quantitative Reasoning"], eng.BLUE)
        self.assertEqual(eng.SEC_COL["Abstract Reasoning"], eng.ORANGE)
        for old in ("#2A9D8F", "#3B6EA8", "#E07A3F", "#1F2F4F"):        # teal and the old blues are gone
            self.assertNotIn(old, (REAL / "generate_report.py").read_text())

    def test_logo_is_in_colour(self):
        from PIL import Image
        im = Image.open(REAL / "assets" / "logo.png").convert("RGB").resize((60, 30))
        self.assertTrue(any(abs(r - g) > 40 or abs(g - b) > 40 for r, g, b in list(im.getdata())))

    def test_every_skill_has_a_description_and_a_plan_task(self):
        tips = {(r["section"], r["skill"]) for r in self.read("tips.csv")}
        desc = {(r["section"], r["skill"]): r for r in self.read("skill_descriptions.csv")}
        plan = {(r["section"], r["skill"]) for r in self.read("weekly_plan.csv") if r["kind"] == "skill"}
        self.assertEqual(len(tips), 20)
        self.assertEqual(set(desc), tips)
        self.assertEqual(plan, tips)
        self.assertTrue(all(r["description"].strip() and r["status"] == "draft" for r in desc.values()))
        self.assertEqual({r["kind"] for r in self.read("weekly_plan.csv")}, {"skill", "finish", "writing", "default"})

    def test_writing_rubric_adds_up_to_the_writing_marks(self):
        rubric = marking.writing_rubric()
        self.assertEqual([c["label"] for c in rubric],
                         ["Ideas and content", "Organisation and structure", "Vocabulary and expression",
                          "Grammar and punctuation", "Task fulfilment"])
        self.assertEqual(sum(c["max"] for c in rubric), settings.WRITING["marks"])


class PacingRuleTest(unittest.TestCase):
    def test_only_blanks_at_the_end_count(self):
        self.assertEqual([rules.pacing_concern(n) for n in range(5)], [False, False, False, True, True])


@unittest.skipUnless(real_banks_present(), "her question banks are not in report_engine/banks/")
class ReportTextTest(unittest.TestCase):
    """What the parent report says, read off the strings it draws."""

    @classmethod
    def setUpClass(cls):
        # Zara (120103): the last five Reading questions left blank
        cls.rows = sample_rows(blank={("120103", "Reading Comprehension", q) for q in range(31, 36)})
        cls.inp = eng.load_inputs("Mock 1", cls.rows, str(REAL / "banks"), str(REAL / "config"))
        cls.inp["scaling"] = {}   # her sample's numbers predate the Mock 1 Reading scale
        cls.zara = eng.analyse("120103", cls.inp)
        cls.ethan = eng.analyse("120106", cls.inp)
        cls.zara_text = printed_text("120103", cls.rows)
        cls.ethan_text = printed_text("120106", cls.rows)

    def test_four_bands_on_the_report(self):
        self.assertEqual(self.ethan["band"], "Building foundations")            # 185: under 200
        self.assertIn("Building foundations", self.ethan_text)
        self.assertNotIn("Concerning", self.ethan_text)
        zara_total = rules.shown_total(self.zara["total"])
        self.assertEqual(self.zara["band"], settings.band_for(self.zara["total"])[0], zara_total)

    def test_questions_missed_never_marks_lost(self):
        for text in (self.zara_text, self.ethan_text):
            self.assertIn("questions missed", text)
            self.assertNotIn("marks lost", text)
            self.assertNotIn("lost the most marks", text)

    def test_no_claim_of_rushing_or_running_out_of_time(self):
        for text in (self.zara_text, self.ethan_text):
            for claim in ("rushing", "ran out", "time ran out", "where timing problems show"):
                self.assertNotIn(claim, text)
            self.assertIn("Potential careless errors – review required", text)

    def test_pacing_concern_only_with_three_blanks_in_the_last_eight(self):
        self.assertEqual(self.zara["pacing"], ["Reading Comprehension"])
        self.assertIn("Possible pacing concern", self.zara_text)
        self.assertIn("5 of the last 8 questions left blank", self.zara_text)
        self.assertEqual(self.ethan["pacing"], [])
        self.assertNotIn("pacing concern", self.ethan_text)
        self.assertIn("Last 8 questions of each section", self.ethan_text)

    def test_careless_box_lists_easy_questions_missed(self):
        easy = [f"{q['section'].split()[0]} Q{q['question']}" for q in self.ethan["slips"]]
        self.assertTrue(easy)
        self.assertTrue(all(q["difficulty"] == "1" and q["res"] != "right" for q in self.ethan["slips"]))
        self.assertIn(", ".join(easy), self.ethan_text)

    def test_attempt_rate_per_section(self):
        self.assertEqual(self.zara["counts"]["Reading Comprehension"]["answered"], 30)
        self.assertIn("answered 30 of 35", self.zara_text)
        self.assertIn("answered 35 of 35", self.zara_text)

    def test_writing_card(self):
        d = self.zara["writing_detail"]
        self.assertEqual([c[0] for c in d["criteria"]], [c["label"] for c in marking.writing_rubric()])
        self.assertEqual(sum(c[1] for c in d["criteria"]), self.zara["scores"]["Writing"])
        for s in ("Writing performance", "Ideas and content", "Strength:", "Next improvement:"):
            self.assertIn(s, self.zara_text)

    def test_skill_descriptions_on_the_report(self):
        self.assertIn("Working out an answer by ruling options out one clue at a time.", self.zara_text)
        self.assertIn("Skill by skill", self.zara_text)

    def test_this_weeks_plan(self):
        titles = [t for t, _ in self.zara["plan"]]
        self.assertEqual(len(titles), rules.PLAN_TASKS)
        self.assertEqual(titles[0], "Finish every section")                     # 5 blanks in Reading
        self.assertEqual(titles[-1], "Writing")                                 # next improvement filled in
        self.assertIn("Use paragraphs for each new idea.", self.zara["plan"][-1][1])
        self.assertIn("This week's plan", self.zara_text)
        ethan = [t for t, _ in self.ethan["plan"]]
        self.assertNotIn("Finish every section", ethan)                         # no blanks
        self.assertEqual(len(ethan), 3)
        focus = self.ethan["focus"][0]
        self.assertTrue(ethan[0].startswith(focus["name"]))
        self.assertTrue(any(ch.isdigit() for ch in self.ethan["plan"][0][1]))   # a concrete number

    def test_plan_without_writing_feedback_uses_the_focus_skills(self):
        rows = sample_rows(next_step="")
        inp = eng.load_inputs("Mock 1", rows, str(REAL / "banks"), str(REAL / "config"))
        a = eng.analyse("120106", inp)
        self.assertEqual([t for t, _ in a["plan"]],
                         [f"{f['name']} ({f['section'].split()[0]})" for f in a["focus"]])

    def test_scores_unchanged(self):
        self.assertEqual(round(self.ethan["total"]), 185)
        self.assertEqual(round(self.ethan["scores"]["Quantitative Reasoning"]), 34)

    def test_four_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = eng.build_report("120106", "Mock 1", None, inp=self.inp, path=str(Path(tmp) / "r.pdf"))
            self.assertEqual(Path(path).read_bytes().count(b"/Type /Page\n"), eng.PAGES)

    def test_engine_alone_still_reads_her_plain_template(self):
        """Without the Writing card rows (her own CSVs) the report is still built."""
        rows = sample_rows(rubric=False)
        inp = eng.load_inputs("Mock 1", rows, str(REAL / "banks"), str(REAL / "config"))
        self.assertIsNone(eng.analyse("120101", inp)["writing_detail"])


class WritingCardRowsTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        support.add_student("201", "Ava Lee")
        r = support.make_result("mock_test_1", "u1", "201", status="Verified", writing=67.5)
        r["writing_strength"], r["writing_next"] = "Lively opening.", "Check full stops."
        storage.save_result(r)

    def test_exported_and_read_back_by_the_engine(self):
        rows = parent_reports.export_rows("mock_test_1")
        card = [r for r in rows if r["section"] in (parent_reports.RUBRIC, parent_reports.FEEDBACK)]
        self.assertEqual([r["question"] for r in card],
                         [c["key"] for c in marking.writing_rubric()] + ["strength", "next"])
        inp = eng.load_inputs("Mock 1", rows, str(settings.ENGINE_BANKS_DIR), str(settings.ENGINE_CONFIG_DIR))
        a = eng.analyse("201", inp)
        self.assertEqual(a["scores"]["Writing"], 67.5)
        self.assertEqual(sum(c[1] for c in a["writing_detail"]["criteria"]), 67.5)
        self.assertEqual(a["writing_detail"]["next"], "Check full stops.")

    def test_a_missing_criterion_stops_the_report(self):
        r = storage.load_result("mock_test_1", "u1")
        r["writing_rubric"].pop("task")
        storage.save_result(r)
        with self.assertRaises(parent_reports.NotReady) as ctx:
            parent_reports.export_rows("mock_test_1")
        self.assertIn("Ava Lee: Writing mark missing", str(ctx.exception))
        self.assertIn("enter all 5 Writing marks", str(ctx.exception))

    def test_total_is_the_sum_of_the_criteria(self):
        r = storage.load_result("mock_test_1", "u1")
        self.assertEqual(marking.writing_mark(r), sum(r["writing_rubric"].values()))
        r["writing"] = 99   # a stale stored total never wins over the criteria
        self.assertEqual(marking.writing_mark(r), 67.5)


class CorrectionSheetTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        support.add_student("201", "Ava Lee")
        self.r = support.make_result("mock_test_1", "u1", "201", answer="B", status="Verified", writing=50)

    def test_mistake_type_column(self):
        self.assertEqual(corrections.MISTAKE_TYPES, ("Careless", "Knowledge gap", "Reasoning"))
        drawn = []
        real = corrections.TickBoxes.draw

        def draw(self):
            drawn.append(1)
            return real(self)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(corrections.TickBoxes, "draw", draw):
            out = corrections.build_corrections(self.r, Path(tmp) / "c.pdf")
            self.assertEqual(out.read_bytes()[:4], b"%PDF")
        self.assertEqual(len(drawn), 3 * settings.QUESTIONS_PER_SECTION)    # one set of boxes per missed question


class BackupCheckTest(unittest.TestCase):
    """go_live_check can see a recent backup through the readable stamp; the backups stay root-only."""

    def test_stamp_or_backups(self):
        import contextlib
        import importlib.util
        import io
        import sys
        sys.path.insert(0, str(support.ROOT / "tools"))
        spec = importlib.util.spec_from_file_location("glc", support.ROOT / "tools" / "go_live_check.py")
        glc = importlib.util.module_from_spec(spec)
        with mock.patch("sys.exit"), contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(glc)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stamp, folder = tmp / "last-ok", tmp / "backups"
            folder.mkdir()
            now = 2_000_000_000
            self.assertFalse(glc.backup_is_fresh(now, stamp, folder))           # nothing at all
            stamp.write_text("ok")
            import os
            os.utime(stamp, (now - 3600, now - 3600))
            self.assertTrue(glc.backup_is_fresh(now, stamp, folder))            # app user: only the stamp
            os.utime(stamp, (now - 40 * 3600, now - 40 * 3600))
            self.assertFalse(glc.backup_is_fresh(now, stamp, folder))           # too old
            folder.chmod(0o000)                                                 # root-only folder, as on the server
            try:
                self.assertFalse(glc.backup_is_fresh(now, stamp, folder))
            finally:
                folder.chmod(0o700)
        self.assertIn("/var/lib/marksense-backup/last-ok", (support.ROOT / "deploy" / "backup.sh").read_text())


if __name__ == "__main__":
    unittest.main()


class StaffScreensTest(unittest.TestCase):
    """v1.1 staff screens: dashboard next steps, decide-first check page, Insights."""

    def setUp(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        for i, sid in enumerate(("201", "202", "203")):
            support.add_student(sid, f"Kid {i}", year="Year 5")
        support.make_result("mock_test_1", "u1", "201", status="Needs review", flagged=("RC2",))
        support.make_result("mock_test_1", "u2", "202", status="Verified")                 # no Writing
        support.make_result("mock_test_1", "u3", "203", answer="B", status="Verified", writing=70)

    def test_dashboard_says_what_to_do_next(self):
        from support import call
        import app
        page = call(app.app, "GET", "/").text
        self.assertIn("What to do next", page)
        self.assertIn("1 sheet needs checking", page)
        self.assertIn("2 Writing marks missing", page)
        self.assertIn("1 report ready to approve", page)
        self.assertIn('href="/scan?test=mock_test_1"', page)

    def test_flagged_questions_come_first_and_appear_once(self):
        from support import call
        import app
        page = call(app.app, "GET", "/review/mock_test_1/u1").text
        self.assertIn("Decide these first", page)
        self.assertLess(page.index('name="q_RC2"'), page.index("All answers"))
        self.assertEqual(page.count('name="q_RC2"'), 1)

    def test_insights_counts_only_finished_sheets(self):
        from support import call
        import app
        page = call(app.app, "GET", "/insights?test=mock_test_1").text
        self.assertEqual(page.count('href="/students/'), 1)       # only Kid 2 is checked with Writing
        self.assertIn("Hardest questions", page)
        self.assertIn("2 more will be added", page)


@unittest.skipUnless(real_banks_present(), "her question banks are not in report_engine/banks/")
class SimpleReportTest(unittest.TestCase):
    """REPORT_STYLE = simple: 4 calm pages, short skill names, no topics, the centre's page with the booklet link."""

    def test_simple_report(self):
        from report_engine import simple_report
        rows = sample_rows()
        inp = eng.load_inputs("Mock 1", rows, str(REAL / "banks"), str(REAL / "config"))
        seen = []
        real_para = simple_report.Paragraph

        def para(text, *a, **k):
            seen.append(str(text))
            return real_para(text, *a, **k)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(simple_report, "Paragraph", para):
            path = simple_report.build_report("120106", "Mock 1", None, inp=inp, path=str(Path(tmp) / "s.pdf"))
            pdf = Path(path).read_bytes()
        text = " ".join(seen)
        self.assertNotIn(b"drive.google.com", pdf)                               # no booklet (client 16 Dec)
        self.assertIn(b"Carlito", pdf)                                           # the Calibri-compatible font
        for s in ("Ethan scored", "Multiple changes", "Data Interpretation", "How to practise:", "by topic",
                  "by pattern", "Shivan Bhargava", "0485 026 470", "Caspian Terrace"):
            self.assertIn(s, text)
        for gone in ("Track several things at once", "Deduce from clues", "marks lost", "Marked from the answer sheet",
                     "GATE tips booklet", "marks</b> away", "above the cut-off", "249.33", "Perth Modern School"):
            self.assertNotIn(gone.lower(), text.lower())

    def test_quantitative_is_reported_by_topic(self):
        from report_engine import simple_report
        rows = sample_rows()
        inp = eng.load_inputs("Mock 1", rows, str(REAL / "banks"), str(REAL / "config"))
        a = eng.analyse("120106", inp)
        qr = [g for g in simple_report.areas(a, inp) if g["section"] == "Quantitative Reasoning"]
        bank_topics = {q["topic"] for q in inp["bank"].values() if q["section"] == "Quantitative Reasoning"}
        self.assertEqual({g["name"] for g in qr}, bank_topics)
        self.assertEqual(sum(g["n"] for g in qr), 35)
        self.assertTrue(all(g["description"] and g["tip"] and g["task"] for g in qr))

    def test_full_report_ends_with_the_centre_page(self):
        rows = sample_rows()
        text = printed_text("120106", rows)
        self.assertIn("From Strive to Thrive", text)
        self.assertNotIn("Marked from the answer sheet", text)

    def test_app_builds_the_chosen_style(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        for i, sid in enumerate(("201", "202", "203")):
            support.add_student(sid, f"Kid {i}")
            support.make_result("mock_test_1", f"u{i}", sid, status="Verified", writing=60)
        with mock.patch.object(settings, "REPORT_STYLE", "full"):
            parent_reports.build("mock_test_1")
        with mock.patch.object(settings, "REPORT_STYLE", "simple"):
            self.assertEqual(parent_reports.status("mock_test_1")["state"], "stale")    # switching = rebuild
            parent_reports.build("mock_test_1")
            pdf = (settings.REPORT_DIR / "mock_test_1" / "parent" / "201.pdf").read_bytes()
        from report_engine import simple_report
        self.assertNotEqual(pdf.count(b"/Type /Page\n"), eng.PAGES)          # not the 5-page full report
        self.assertIn(b"Carlito", pdf)


@unittest.skipUnless(real_banks_present(), "her question banks are not in report_engine/banks/")
class TemplatesTest(unittest.TestCase):
    """The three extra templates build from the same data, and the app builds whichever is chosen."""

    def test_each_template_builds(self):
        from report_engine import templates_extra as tx
        inp = eng.load_inputs("Mock 1", sample_rows(), str(REAL / "banks"), str(REAL / "config"))
        with tempfile.TemporaryDirectory() as tmp:
            for style in tx.STYLES:
                with self.subTest(style):
                    pdf = Path(tx.build_report("120103", "Mock 1", None, inp=inp, style=style,
                                               path=str(Path(tmp) / f"{style}.pdf"))).read_bytes()
                    self.assertGreaterEqual(pdf.count(b"/Type /Page\n"), 2)
                    self.assertIn(b"drive.google.com", pdf)
                    self.assertIn(b"Carlito", pdf)

    def test_app_builds_each_style(self):
        support.reset()
        support.make_key("mock_test_1", "2026-12-20", title="Mock 1")
        for i, sid in enumerate(("201", "202", "203")):
            support.add_student(sid, f"Kid {i}")
            support.make_result("mock_test_1", f"u{i}", sid, status="Verified", writing=60)
        for style in ("cards", "letter", "sidebar"):
            with self.subTest(style), mock.patch.object(settings, "REPORT_STYLE", style):
                parent_reports.build("mock_test_1")
                self.assertEqual(parent_reports.status("mock_test_1")["state"], "ready")


@unittest.skipUnless(real_banks_present(), "her question banks are not in report_engine/banks/")
class ClientFeedback15DecTest(unittest.TestCase):
    """15 Dec: tiles in the classic report, plan = focus areas, redo links, why/call/signature, tutor tags."""

    def setUp(self):
        self.inp = eng.load_inputs("Mock 1", sample_rows(), str(REAL / "banks"), str(REAL / "config"))

    def test_plan_matches_focus_areas(self):
        from report_engine import simple_report as sr
        for sid in self.inp["students"]:
            a, inp, ar, focus, _ = sr.prepare(sid, "Mock 1", None, inp=self.inp)
            labels = [t for t, _ in sr.plan(a, inp, focus) if t != "Finish every section"]
            self.assertEqual(labels, [g["label"] for g in focus])
            self.assertNotIn("Writing", labels)

    def test_classic_report_has_tiles_and_signature(self):
        from report_engine import simple_report as sr
        a, inp, *_ = sr.prepare("120103", "Mock 1", None, inp=self.inp)
        bits = []

        def walk(x):   # every paragraph's text, inside tables and keep-togethers too
            if isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
            elif hasattr(x, "_cellvalues"):
                walk(x._cellvalues)
            elif hasattr(x, "_content"):
                walk(x._content)
            elif hasattr(x, "text"):
                bits.append(x.text)
            elif hasattr(x, "label"):
                bits.append(x.label)
        walk(sr.story(a, inp))
        text = " ".join(bits).lower()
        for want in ("of 35 right", "Why Strive to Thrive",
                     "Academic Director", "Australian Tutoring Association", "Canning Vale Education Centre"):
            self.assertIn(want.lower(), text)
        for gone in ("Marked by your tutor", "Section by section", "Free Sunday Homework Support", "Redo the test online"):
            self.assertNotIn(gone.lower(), text)

    def test_tutor_tags_keep_every_sub_skill(self):
        from report_engine import tutor_tags
        rows = tutor_tags.question_rows(self.inp)
        self.assertEqual(len(rows), 105 * len(self.inp["students"]))
        self.assertTrue(all(r["Sub-skill"] for r in rows))
        self.assertEqual({r["Section"] for r in rows},
                         {"Reading Comprehension", "Quantitative Reasoning", "Abstract Reasoning"})
        subs = tutor_tags.subskill_rows(self.inp)
        self.assertTrue(all(0 <= s["Right"] <= s["Asked"] for s in subs))



class DefaultStyleTest(unittest.TestCase):
    def test_classic_is_the_default(self):
        src = (Path(settings.__file__)).read_text()
        self.assertIn('os.environ.get("REPORT_STYLE", "simple")', src)
