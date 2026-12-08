"""Scoring, tutor overrides and progress across mocks."""
import unittest

import support

import marking
import settings
import storage

N = settings.QUESTIONS_PER_SECTION
MAX = settings.MARKS_PER_SECTION * len(settings.SECTIONS)


class ScoreTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        self.key = support.make_key("mock_test_1", "2027-01-10", answer="A")

    def test_all_correct_scores_full_marks(self):
        sc = marking.score(support.make_result("mock_test_1", "u1", "200001", "A"), self.key)
        self.assertEqual(sc["total"], MAX)
        self.assertEqual(sc["max_total"], MAX)
        for sec in sc["sections"].values():
            self.assertEqual((sec["correct"], sec["of"]), (N, N))

    def test_all_wrong_scores_zero(self):
        sc = marking.score(support.make_result("mock_test_1", "u1", "200001", "B"), self.key)
        self.assertEqual(sc["total"], 0)

    def test_section_is_scaled_to_marks_per_section(self):
        r = support.make_result("mock_test_1", "u1", "200001", "B")
        for q in range(1, 8):  # 7 of 35 right in RC only
            r["questions"][f"RC{q}"]["answer"] = "A"
        sc = marking.score(r, self.key)
        self.assertEqual(sc["sections"]["RC"]["correct"], 7)
        self.assertEqual(sc["sections"]["RC"]["scaled"], round(7 / N * settings.MARKS_PER_SECTION, 1))
        self.assertEqual(sc["total"], sc["sections"]["RC"]["scaled"])

    def test_tutor_override_wins_and_blank_override_scores_zero(self):
        r = support.make_result("mock_test_1", "u1", "200001", "A", flagged=("QR3", "QR4"))
        self.assertEqual(marking.unresolved_flags(r), ["QR3", "QR4"])
        r["overrides"] = {"QR3": "A", "QR4": None}
        self.assertEqual(marking.unresolved_flags(r), [])
        sc = marking.score(r, self.key)
        self.assertEqual(sc["sections"]["QR"]["correct"], N - 1)

    def test_skills_are_sorted_weakest_first(self):
        r = support.make_result("mock_test_1", "u1", "200001", "A")
        for code in ("RC", "QR", "AR"):
            for q in range(2, N + 1, 2):  # every "Skill B" question wrong
                r["questions"][f"{code}{q}"]["answer"] = "C"
        skills = marking.score(r, self.key)["skills"]
        self.assertEqual([s["skill"] for s in skills], ["Skill B", "Skill A"])
        self.assertEqual(skills[0]["pct"], 0)
        self.assertEqual(skills[1]["pct"], 100)


class ProgressTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        for n, d in [(1, "2027-01-10"), (2, "2027-01-24"), (3, "2027-02-07"), (4, "2027-02-21")]:
            support.make_key(f"mock_test_{n}", d)

    def test_progress_in_date_order_with_gaps_and_change(self):
        support.make_result("mock_test_1", "a", "200001", "B")   # 0
        support.make_result("mock_test_3", "c", "200001", "A")   # full marks; mock 2 missed
        rows = marking.progress("200001")
        self.assertEqual([r["test_id"] for r in rows], ["mock_test_1", "mock_test_2", "mock_test_3"])
        self.assertIsNone(rows[1]["total"])          # missed = gap, not zero
        self.assertEqual(rows[2]["change"], MAX)      # compared with last sat mock

    def test_unresolved_flags_keep_a_mock_out_of_progress(self):
        support.make_result("mock_test_1", "a", "200001", "A", flagged=("RC1",))
        self.assertEqual(marking.progress("200001"), [])

    def test_resent_older_report_does_not_show_later_mocks(self):
        support.make_result("mock_test_1", "a", "200001", "A")
        support.make_result("mock_test_2", "b", "200001", "A")
        self.assertEqual(len(marking.progress("200001", up_to_test="mock_test_1")), 1)

    def test_next_mock_comes_from_answer_keys(self):
        self.assertEqual(storage.next_mock("mock_test_2")["date"], "2027-02-07")
        self.assertIsNone(storage.next_mock("mock_test_4"))


if __name__ == "__main__":
    unittest.main()
