"""tools/import_bank.py: the client's question bank -> answer keys, all-or-nothing."""
import contextlib
import csv
import io
import json
import sys
import unittest

import support

import settings
import storage

sys.path.insert(0, str(support.ROOT / "tools"))
import import_bank  # noqa: E402
import validate_keys  # noqa: E402

N = settings.QUESTIONS_PER_SECTION
COLS = ["question_id", "section", "paper", "question", "answer", "unit", "topic", "subtopic",
        "skill", "difficulty", "steps", "format"]


def write_csv(name: str, header: list[str], rows: list[list]) -> str:
    path = support.TMP / name
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return str(path)


def bank_rows(paper: str, section: str = "Reading", skip: int | None = None, **change) -> list[list]:
    rows = []
    for q in range(1, N + 1):
        if q == skip:
            continue
        row = {"question_id": f"{paper[:2]}-Q{q:02d}", "section": section, "paper": paper, "question": q,
               "answer": "ABCD"[q % 4], "unit": f"Passage {1 + (q - 1) // 7}", "topic": "Narrative",
               "subtopic": "Finding a reason", "skill": "Skill A" if q % 2 else "Skill B",
               "difficulty": 1 + q % 3, "steps": 1, "format": "Single text"}
        if q == 1:
            row.update(change)
        rows.append([row[c] for c in COLS])
    return rows


class ImportBankTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        self.mocks = write_csv("mocks.csv", ["mock", "title", "date", "RC", "QR", "AR"],
                               [[1, "Mock 1", "2027-02-07", "Reading Paper 1", "", ""],
                                [2, "Mock 2", "2027-02-21", "Reading Paper 2", "", ""]])

    def run_tool(self, *args) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = import_bank.main([*args, "--out", str(settings.KEYS_DIR)])
        return code, out.getvalue()

    def bank(self, *papers) -> str:
        return write_csv("bank.csv", COLS, [r for p in papers for r in p])

    def test_import_keeps_metadata_and_leaves_unmapped_sections_unmarked(self):
        bank = self.bank(bank_rows("Reading Paper 1"), bank_rows("Reading Paper 2"), bank_rows("Reading Paper 3"))
        code, out = self.run_tool(bank, "--mocks", self.mocks)
        self.assertEqual(code, 0, out)
        self.assertIn("Reading Paper 3 is in the bank but not in any mock", out)
        key = storage.load_key("mock_test_1")
        self.assertEqual((key["title"], key["date"], list(key["sections"])), ("Mock 1", "2027-02-07", ["RC"]))
        first = key["sections"]["RC"][0]
        self.assertEqual(first, {"q": 1, "answer": "B", "skill": "Skill A", "id": "Re-Q01", "unit": "Passage 1",
                                 "topic": "Narrative", "subtopic": "Finding a reason", "difficulty": "2",
                                 "steps": "1", "format": "Single text"})
        warns: list[str] = []
        self.assertEqual(validate_keys.validate(warns), [])
        self.assertIn("mock_test_1: no QR paper mapped, so Quantitative Reasoning is not marked", warns)

    def test_dry_run_writes_nothing(self):
        bank = self.bank(bank_rows("Reading Paper 1"), bank_rows("Reading Paper 2"))
        code, out = self.run_tool(bank, "--mocks", self.mocks, "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(storage.load_keys(), {})

    def test_any_problem_writes_nothing(self):
        cases = {
            "unknown skill": (dict(skill="Skill Z"), None, "not in the report engine's tips.csv"),
            "trailing space": (dict(skill="Skill A "), None, "not in the report engine's tips.csv"),
            "bad answer": (dict(answer="E"), None, "not in ['A', 'B', 'C', 'D']"),
            "missing question": ({}, 17, "has questions 1-16, 18-35"),
            "unknown section": (dict(section="Maths"), None, "not one of the sheet's sections"),
        }
        for label, (change, skip, message) in cases.items():
            with self.subTest(label):
                bank = self.bank(bank_rows("Reading Paper 1", skip=skip, **change), bank_rows("Reading Paper 2"))
                code, out = self.run_tool(bank, "--mocks", self.mocks)
                self.assertEqual(code, 1)
                self.assertIn(message, out)
                self.assertEqual(storage.load_keys(), {})

    def test_paper_missing_or_in_wrong_column(self):
        mocks = write_csv("mocks2.csv", ["mock", "title", "date", "RC", "QR", "AR"],
                          [[1, "Mock 1", "2027-02-07", "Reading Paper 9", "", ""],
                           [2, "Mock 2", "2027-02-21", "", "Reading Paper 1", ""]])
        code, out = self.run_tool(self.bank(bank_rows("Reading Paper 1")), "--mocks", mocks)
        self.assertEqual(code, 1)
        self.assertIn("RC paper 'Reading Paper 9' is not in the bank", out)
        self.assertIn("is a RC paper but is in the QR column", out)

    def test_date_optional_but_must_be_real(self):
        bank = self.bank(bank_rows("Reading Paper 1"), bank_rows("Reading Paper 2"))
        undated = write_csv("m3.csv", ["mock", "title", "date", "RC", "QR", "AR"],
                            [[1, "Mock 1", "2026-12-20", "Reading Paper 1", "", ""], [2, "Mock 2", "", "Reading Paper 2", "", ""]])
        code, out = self.run_tool(bank, "--mocks", undated)
        self.assertEqual(code, 0, out)
        self.assertIn("mock 2: no date yet", out)
        bad = write_csv("m4.csv", ["mock", "title", "date", "RC", "QR", "AR"], [[1, "Mock 1", "20/12/2026", "Reading Paper 1", "", ""]])
        self.assertIn("is not YYYY-MM-DD", self.run_tool(bank, "--mocks", bad, "--force")[1])

    def test_unknown_skill_reported_once_per_skill(self):
        rows = [r[:8] + ["Skill Z"] + r[9:] for r in bank_rows("Reading Paper 1")]
        code, out = self.run_tool(self.bank(rows, bank_rows("Reading Paper 2")), "--mocks", self.mocks)
        self.assertEqual(code, 1)
        self.assertEqual(out.count("'Skill Z' not in the report engine's tips.csv"), 1)
        self.assertIn("(35 row(s)", out)

    def test_existing_keys_need_force(self):
        bank = self.bank(bank_rows("Reading Paper 1"), bank_rows("Reading Paper 2"))
        self.assertEqual(self.run_tool(bank, "--mocks", self.mocks)[0], 0)
        code, out = self.run_tool(bank, "--mocks", self.mocks)
        self.assertEqual(code, 1)
        self.assertIn("--force", out)
        self.assertEqual(self.run_tool(bank, "--mocks", self.mocks, "--force")[0], 0)
        self.assertFalse(list(settings.KEYS_DIR.glob("*.tmp")))
        json.loads((settings.KEYS_DIR / "mock_test_2.json").read_text())


if __name__ == "__main__":
    unittest.main()
