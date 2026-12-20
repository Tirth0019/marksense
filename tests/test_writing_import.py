"""Imported Writing reports (Mock 1): the report's score is the Writing mark and travels to the engine."""
import json
import unittest

import support  # noqa: F401  (throwaway data folder)
import marking
import parent_reports
import writing_import

REPORT = {"name": "Test Child", "first_name": "Test", "score": 68.0, "band": "developing",
          "areas": [["Ideas and content", 42.0, 60.0], ["Organisation and structure", 12.0, 20.0],
                    ["Voice and language", 14.0, 20.0]],
          "criteria": [{"area": "Ideas and content", "label": "Prompt relevance", "mark": 42.0, "max": 60.0, "comment": "c"},
                       {"area": "Organisation and structure", "label": "Shape", "mark": 12.0, "max": 20.0, "comment": "c"},
                       {"area": "Voice and language", "label": "Voice", "mark": 14.0, "max": 20.0, "comment": "c"}],
          "lines": [{"quote": "q", "why": "w", "stronger": "s"}], "working": ["good"], "targets": [["Ideas", "t"]],
          "summary": "s", "prompt": "p", "check": "c", "priority": "p", "challenge": "c", "title": ""}


class ImportedWriting(unittest.TestCase):
    def setUp(self):
        self.r = {"test_id": "mock_test_1", "student_id": "999", "writing_rubric": {}}
        p = writing_import.path("mock_test_1", "999")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(REPORT))
        self.addCleanup(p.unlink)

    def test_score_is_the_writing_mark(self):
        self.assertEqual(marking.writing_mark(self.r), 68.0)
        self.assertEqual(marking.missing_criteria(self.r), [])
        self.assertFalse(marking.needs_writing(self.r))

    def test_other_mocks_unaffected(self):
        self.assertIsNone(writing_import.for_result({"test_id": "mock_test_2", "student_id": "999"}))

    def test_engine_reads_the_report(self):
        from report_engine import generate_report as g
        self.assertEqual(g.REPORT_SECTION, writing_import.SECTION)
        self.assertEqual(parent_reports.RUBRIC, g.RUBRIC_SECTION)


if __name__ == "__main__":
    unittest.main()
