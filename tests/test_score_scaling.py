"""Client, 20 Dec 2026: Mock 1 Reading is reported on her scaled table (config/score_scaling.csv);
every other section and mock stays % right."""
import unittest

import support  # noqa: F401  (throwaway data folder)
import settings
from report_engine import generate_report as eng

HER_TABLE = {35: 100, 34: 92, 33: 86, 32: 80, 31: 75, 30: 71, 28: 64, 25: 55, 20: 42, 15: 30}


class ScalingTest(unittest.TestCase):
    def test_her_table_is_used_for_mock_1_reading(self):
        table = eng.load_scaling(str(settings.ENGINE_CONFIG_DIR), "Mock 1")
        self.assertEqual(set(table), {"Reading Comprehension"})       # Reading only
        reading = table["Reading Comprehension"]
        self.assertEqual(sorted(reading), list(range(36)))            # every possible raw score
        for right, scaled in HER_TABLE.items():
            self.assertEqual(reading[right], scaled)
        self.assertEqual([reading[n] for n in range(36)], sorted(reading[n] for n in range(36)))  # never drops

    def test_other_mocks_are_not_scaled(self):
        for mock in ("Mock 2", "Mock 3"):
            self.assertEqual(eng.load_scaling(str(settings.ENGINE_CONFIG_DIR), mock), {})

    def test_section_scores_use_the_table(self):
        rows = ([{"section": "Reading Comprehension", "res": "right"}] * 33 +
                [{"section": "Reading Comprehension", "res": "wrong"}] * 2 +
                [{"section": "Quantitative Reasoning", "res": "right"}] * 33 +
                [{"section": "Quantitative Reasoning", "res": "blank"}] * 2)
        secs = [("Reading Comprehension", "RC"), ("Quantitative Reasoning", "QR")]
        sc = eng.section_scores(rows, secs, 60, {"Reading Comprehension": {33: 86.0}})
        self.assertEqual(sc["Reading Comprehension"], 86)               # 33/35 -> 86, not 94
        self.assertAlmostEqual(sc["Quantitative Reasoning"], 100 * 33 / 35)
        self.assertEqual(sc["Writing"], 60)


class ScreensAgreeTest(unittest.TestCase):
    def test_marksense_score_uses_the_same_table(self):
        import marking
        key = {"title": "Mock 1", "sections": {s["code"]: [{"q": q, "answer": "A", "skill": "x"} for q in range(1, 36)]
                                                for s in settings.SECTIONS}}
        answers = {f"{s['code']}{q}": ("A" if q <= 33 else "B") for s in settings.SECTIONS for q in range(1, 36)}
        r = {"questions": {k: {"answer": v, "flagged": False} for k, v in answers.items()}, "overrides": {}}
        sc = marking.score(r, key)["sections"]
        self.assertEqual(sc["RC"]["scaled"], 86.0)                    # 33/35 Reading on her scale
        self.assertEqual(sc["QR"]["scaled"], round(33 / 35 * 100, 1))  # other sections unchanged
        self.assertEqual(marking.score(r, {**key, "title": "Mock 2"})["sections"]["RC"]["scaled"],
                         round(33 / 35 * 100, 1))                       # other mocks unchanged
