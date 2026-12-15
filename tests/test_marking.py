"""Scoring (per-section marks + Writing), tutor overrides, skills and progress across mocks."""
import unittest
from unittest import mock

import support

import marking
import settings
from report_engine import rules
import storage

N = settings.QUESTIONS_PER_SECTION
BUBBLED = sum(s["marks"] for s in settings.SECTIONS)
WR = settings.WRITING["marks"]


class ScoreTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        self.key = support.make_key("mock_test_1", "2027-01-10", answer="A")

    def test_all_correct_plus_full_writing_is_max_total(self):
        sc = marking.score(support.make_result("mock_test_1", "u1", "200001", "A", writing=WR), self.key)
        self.assertEqual(sc["total"], settings.max_total())
        self.assertEqual(sc["max_total"], BUBBLED + WR)
        self.assertTrue(sc["complete"])
        for sec in sc["sections"].values():
            self.assertEqual((sec["correct"], sec["of"], sec["text"]), (N, N, f"{N} of {N} (100%)"))

    def test_missing_writing_leaves_total_incomplete(self):
        sc = marking.score(support.make_result("mock_test_1", "u1", "200001", "A"), self.key)
        self.assertEqual(sc["total"], BUBBLED)
        self.assertFalse(sc["complete"])
        self.assertIsNone(sc["writing"]["mark"])

    def test_all_wrong_scores_only_writing(self):
        sc = marking.score(support.make_result("mock_test_1", "u1", "200001", "B", writing=42.5), self.key)
        self.assertEqual(sc["total"], 42.5)

    def test_section_is_scaled_to_its_own_marks(self):
        r = support.make_result("mock_test_1", "u1", "200001", "B")
        for q in range(1, 8):  # 7 of 35 right in RC only
            r["questions"][f"RC{q}"]["answer"] = "A"
        with mock.patch.object(settings, "SECTIONS", [dict(s, marks=150 if s["code"] == "RC" else s["marks"])
                                                      for s in settings.SECTIONS]):
            sc = marking.score(r, self.key)
            self.assertEqual(settings.max_total(), BUBBLED + 50 + WR)   # 400 split is settings only
        self.assertEqual(sc["sections"]["RC"]["correct"], 7)
        self.assertEqual(sc["sections"]["RC"]["scaled"], round(7 / N * 150, 1))
        self.assertEqual(sc["total"], sc["sections"]["RC"]["scaled"])

    def test_section_missing_from_key_is_not_marked(self):
        key = support.make_key("mock_test_2", "2027-01-24", sections=("RC",))
        sc = marking.score(support.make_result("mock_test_2", "u2", "200001", "A", writing=50), key)
        self.assertEqual(sc["sections"]["QR"]["text"], "not marked")
        self.assertTrue(sc["sections"]["QR"]["missing"])
        self.assertEqual(sc["total"], settings.SECTIONS[0]["marks"] + 50)
        self.assertFalse(sc["complete"])

    def test_tutor_override_wins_and_blank_override_scores_zero(self):
        r = support.make_result("mock_test_1", "u1", "200001", "A", flagged=("QR3", "QR4"))
        self.assertEqual(marking.unresolved_flags(r), ["QR3", "QR4"])
        r["overrides"] = {"QR3": "A", "QR4": None}
        self.assertEqual(marking.unresolved_flags(r), [])
        sc = marking.score(r, self.key)
        self.assertEqual(sc["sections"]["QR"]["correct"], N - 1)

    def test_skills_are_sorted_weakest_first_with_accuracy_text(self):
        r = support.make_result("mock_test_1", "u1", "200001", "A")
        for code in ("RC", "QR", "AR"):
            for q in range(2, N + 1, 2):  # every "Skill B" question wrong
                r["questions"][f"{code}{q}"]["answer"] = "C"
        skills = marking.score(r, self.key)["skills"]
        self.assertEqual([s["skill"] for s in skills], ["Skill B", "Skill A"])
        self.assertEqual((skills[0]["pct"], skills[0]["text"]), (0, "0 of 51 (0%)"))
        self.assertTrue(skills[0]["weak"] and skills[1]["strong"])

    def test_wrong_answers_carry_passage_and_skill(self):
        r = support.make_result("mock_test_1", "u1", "200001", "A")
        r["questions"]["RC9"]["answer"] = "D"
        r["overrides"] = {"QR1": None}
        wrong = marking.wrong_answers(r, self.key)
        self.assertEqual([(w["code"], w["q"], w["given"], w["correct"]) for w in wrong],
                         [("RC", 9, "D", "A"), ("QR", 1, None, "A")])
        self.assertEqual((wrong[0]["unit"], wrong[0]["skill"]), ("Passage 2", "Skill A"))


class SkillRuleTest(unittest.TestCase):
    def test_fmt_acc(self):
        self.assertEqual(marking.fmt_acc(1, 4), "1 of 4 (25%)")
        self.assertEqual(marking.fmt_acc(0, 0), "0 of 0 (0%)")

    def test_fewer_than_min_questions_is_never_a_weakness(self):
        few = marking._skill_row("Rare", 0, rules.MIN_Q - 1)
        self.assertFalse(few["weak"] or few["strong"] or few["enough"])
        self.assertEqual(few["level"], "Few questions")
        enough = marking._skill_row("Common", 0, rules.MIN_Q)
        self.assertTrue(enough["weak"])

    def test_levels_match_the_report_engine(self):
        """One source of truth: Strong 70%+, Developing 45-69%, Needs focus under 45% (rules.py)."""
        self.assertFalse(hasattr(settings, "SKILL_WEAK_PCT") or hasattr(settings, "SKILL_STRONG_PCT"))
        cases = {(7, 10): "Strong", (9, 13): "Developing", (6, 13): "Developing", (5, 11): "Developing", (4, 9): "Needs focus",
                 (5, 12): "Needs focus", (2, 2): "Few questions"}
        for (right, n), level in cases.items():
            with self.subTest(f"{right}/{n}"):
                self.assertEqual(marking._skill_row("S", right, n)["level"], level)
        # 9/13 = 69.2%: shown as 69%, Developing; never "Strong" because it rounds near 70
        self.assertEqual(marking._skill_row("S", 16, 23)["pct"], 70)            # 69.57% shows as 70%...
        self.assertEqual(marking._skill_row("S", 16, 23)["level"], "Developing")  # ...but is judged as on the report


class ProgressTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        for n, d in [(1, "2027-01-10"), (2, "2027-01-24"), (3, "2027-02-07"), (4, "2027-02-21")]:
            support.make_key(f"mock_test_{n}", d)

    def checked(self, test_id, uid, answer="A", writing=50, status="Verified", **kw):
        return support.make_result(test_id, uid, "200001", answer, status=status, writing=writing, **kw)

    def test_progress_in_date_order_with_gaps_and_change(self):
        self.checked("mock_test_1", "a", "B")                    # writing only: 50
        self.checked("mock_test_3", "c", "A", status="Sent")     # full marks; mock 2 missed
        rows = marking.progress("200001")
        self.assertEqual([r["test_id"] for r in rows], ["mock_test_1", "mock_test_2", "mock_test_3"])
        self.assertIsNone(rows[1]["total"])          # missed = gap, not zero
        self.assertEqual(rows[2]["change"], BUBBLED)  # compared with last counted mock
        self.assertEqual((rows[2]["writing"], rows[2]["sections"]["RC"]), (50, settings.SECTIONS[0]["marks"]))

    def test_only_checked_complete_results_count(self):
        cases = {"unverified": dict(status="Uploaded"),
                 "unresolved flag": dict(flagged=("RC1",)),
                 "no writing": dict(writing=None)}
        for label, kw in cases.items():
            with self.subTest(label):
                support.reset()
                support.make_key("mock_test_1", "2027-01-10")
                self.checked("mock_test_1", "a", **kw)
                self.assertEqual(marking.progress("200001"), [])

    def test_resent_older_report_does_not_show_later_mocks(self):
        self.checked("mock_test_1", "a")
        self.checked("mock_test_2", "b")
        self.assertEqual(len(marking.progress("200001", up_to_test="mock_test_1")), 1)

    def test_recurring_weakness_needs_two_mocks(self):
        def skill_b_wrong(test_id, uid):
            r = self.checked(test_id, uid)
            for code in ("RC", "QR", "AR"):
                for q in range(2, N + 1, 2):
                    r["questions"][f"{code}{q}"]["answer"] = "C"
            storage.save_result(r)

        skill_b_wrong("mock_test_1", "a")
        self.assertEqual(marking.recurring_weaknesses(marking.progress("200001")), [])  # once is not a pattern
        skill_b_wrong("mock_test_2", "b")
        rec = marking.recurring_weaknesses(marking.progress("200001"))
        self.assertEqual([(r["skill"], r["weak_in"], r["text"]) for r in rec], [("Skill B", 2, "0 of 102 (0%)")])
        summary = marking.skill_summary(marking.progress("200001"))
        self.assertEqual([s["skill"] for s in summary], ["Skill B", "Skill A"])

    def test_next_mock_comes_from_answer_keys(self):
        self.assertEqual(storage.next_mock("mock_test_2")["date"], "2027-02-07")
        self.assertIsNone(storage.next_mock("mock_test_4"))

    def test_old_ready_status_reads_as_uploaded(self):
        support.make_result("mock_test_1", "a", "200001", status="Ready")
        self.assertEqual(storage.load_result("mock_test_1", "a")["status"], "Uploaded")


class MockOrderTest(unittest.TestCase):
    def setUp(self):
        support.reset()

    def test_by_date_when_every_mock_has_one(self):
        support.make_key("mock_test_2", "2027-01-10")
        support.make_key("mock_test_1", "2027-01-24")      # held later, despite the number
        self.assertEqual(list(storage.load_keys()), ["mock_test_2", "mock_test_1"])

    def test_by_number_when_a_mock_has_no_date(self):
        support.make_key("mock_test_10", "")
        support.make_key("mock_test_2", "")
        support.make_key("mock_test_1", "2026-12-20")
        self.assertEqual(list(storage.load_keys()), ["mock_test_1", "mock_test_2", "mock_test_10"])
        self.assertIsNone(storage.next_mock("mock_test_1"))     # undated: never announced in an email
        support.make_key("mock_test_2", "2027-01-10")
        self.assertEqual(storage.next_mock("mock_test_1")["date"], "2027-01-10")

    def test_progress_follows_mock_order_and_stops_at_its_own_mock(self):
        support.make_key("mock_test_1", "2026-12-20")
        support.make_key("mock_test_2", "")
        support.make_key("mock_test_3", "")
        for t in ("mock_test_1", "mock_test_2", "mock_test_3"):
            support.make_result(t, t, "200001", status="Verified", writing=50)
        self.assertEqual([r["test_id"] for r in marking.progress("200001")],
                         ["mock_test_1", "mock_test_2", "mock_test_3"])
        self.assertEqual([r["test_id"] for r in marking.progress("200001", up_to_test="mock_test_2")],
                         ["mock_test_1", "mock_test_2"])

    def test_confirmed_scoring(self):
        self.assertTrue(settings.SCORING_CONFIRMED and settings.BANDS_CONFIRMED)
        self.assertEqual(settings.max_total(), 400)
        self.assertEqual([s["label"] for s in settings.SECTIONS] + [settings.WRITING["label"]],
                         ["Reading Comprehension", "Quantitative Reasoning", "Abstract Reasoning", "Writing"])
        # her four bands, judged on the printed (rounded) total: 244.6 prints "245"
        W, S, A, D = ("Likely well prepared", "Some improvement needed",
                      "Alright, but needs significant improvement", "Developing")
        self.assertEqual([settings.band_for(t)[0] for t in (400, 245, 244.6, 244.4, 220, 219.4, 200, 199.6, 199.4, 0)],
                         [W, W, W, S, S, A, A, A, D, D])
        self.assertTrue(settings.bands_match_report())
        for old in ("Excellent", "Good", "Concerning"):
            self.assertNotIn(old, [name for _, name, _ in settings.BANDS])


if __name__ == "__main__":
    unittest.main()
