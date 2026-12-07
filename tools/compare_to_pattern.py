"""Day 3 gate: compare saved reader results against the fill-in patterns.

    python3 tools/compare_to_pattern.py mock_test_1

Matches results to patterns by student ID. A SILENT ERROR is a wrong answer
that was not flagged - the go-live rule is zero of these.
"""
import json
import sys
from pathlib import Path

import _path  # noqa: F401
import storage

PATTERNS = Path("patterns")


def main(test_id: str) -> int:
    truth = {}
    for p in PATTERNS.glob("sheet_*.json"):
        t = json.loads(p.read_text())
        truth[t["id"]] = (p.stem, t["answers"])
    total_silent = 0
    print(f"{'sheet':<10}{'upload':<26}{'correct':>8}{'flagged':>9}{'SILENT':>8}")
    for r in storage.list_results(test_id):
        if r["status"] == "Retake photo" or r.get("student_id") not in truth:
            print(f"{'?':<10}{r['upload_id']:<26}  (no matching pattern / not read)")
            continue
        name, ans = truth[r["student_id"]]
        correct = flagged = silent = 0
        for q, v in r["questions"].items():
            if v["flagged"]:
                flagged += 1
            elif v["answer"] == ans.get(q):
                correct += 1
            else:
                silent += 1
                print(f"   silent error {q}: read {v['answer']} expected {ans.get(q)} fills={v['fills']}")
        total_silent += silent
        print(f"{name:<10}{r['upload_id']:<26}{correct:>8}{flagged:>9}{silent:>8}")
    print("\nPASS: zero silent errors" if total_silent == 0 else f"\nFAIL: {total_silent} silent errors")
    return 1 if total_silent else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
