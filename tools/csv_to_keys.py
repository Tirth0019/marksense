"""Convert the client's key spreadsheet (exported as CSV) to answer_keys/*.json.

CSV columns: test, section, question, answer, skill
Test metadata (title + date) comes from a second small CSV: test, title, date

    python3 tools/csv_to_keys.py keys.csv tests.csv
"""
import csv
import json
import sys
from collections import defaultdict

import _path  # noqa: F401
import settings

codes_by_label = {s["label"].lower(): s["code"] for s in settings.SECTIONS}
codes = {s["code"] for s in settings.SECTIONS}


def section_code(raw: str) -> str:
    raw = raw.strip()
    if raw.upper() in codes:
        return raw.upper()
    return codes_by_label[raw.lower()]


def main(keys_csv: str, tests_csv: str) -> None:
    meta = {r["test"].strip(): r for r in csv.DictReader(open(tests_csv, newline=""))}
    tests: dict = defaultdict(lambda: defaultdict(list))
    for r in csv.DictReader(open(keys_csv, newline="")):
        tests[r["test"].strip()][section_code(r["section"])].append({
            "q": int(r["question"]),
            "answer": r["answer"].strip().upper(),
            "skill": r["skill"],           # NOT stripped: the validator must see typos
        })
    for n, sections in tests.items():
        test_id = f"mock_test_{n}"
        m = meta.get(n, {})
        key = {"test_id": test_id, "title": m.get("title", f"Mock {n}"),
               "date": m.get("date", ""),
               "sections": {c: sorted(v, key=lambda i: i["q"]) for c, v in sections.items()}}
        out = settings.KEYS_DIR / f"{test_id}.json"
        out.write_text(json.dumps(key, indent=2))
        print(f"wrote {out.name}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
