"""Build answer_keys/*.json from the client's question bank.

The bank CSV (one or more files, one per section is fine) has the columns
    question_id,section,paper,question,answer,unit,topic,subtopic,skill,difficulty,steps,format
`question` is the question number inside its paper (1..35). `unit` is the passage title.

Which papers make up which mock comes from a small mapping CSV (see mocks_template.csv):
    mock,title,date,RC,QR,AR
    1,Mock 1,2027-02-07,Reading Paper 1,,
A section left empty is simply not marked yet (its score shows "not marked").
The date may be left empty while it isn't decided: mocks are then ordered by mock number.
The bank's section can be the code (RC), the label, or a bank name from settings (e.g. "Reading").

    python tools/import_bank.py --mocks mocks.csv bank_reading.csv [bank_qr.csv ...] --dry-run
    python tools/import_bank.py --mocks mocks.csv bank_reading.csv            # writes keys
    python tools/import_bank.py --mocks mocks.csv bank_reading.csv --force    # also replaces existing keys

Nothing is written if any problem is found. Exit code 1 on problems.
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import _path  # noqa: F401
import settings
import storage

BANK_COLUMNS = {"section", "paper", "question", "answer", "skill"}
META = ("unit", "topic", "subtopic", "difficulty", "steps", "format")


def _section_lookup() -> dict[str, str]:
    """Any of code / label / bank name (case-insensitive) -> section code."""
    out = {}
    for s in settings.SECTIONS:
        for name in [s["code"], s["label"], *s.get("bank_names", [])]:
            out[name.strip().lower()] = s["code"]
    return out


def _read(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load_bank(paths: list[str], errs: list[str]) -> dict[str, dict]:
    """paper name -> {"code": section code, "items": {q: item}}."""
    lookup = _section_lookup()
    skills = storage.load_skills()
    papers: dict[str, dict] = {}
    unknown: dict[str, list[str]] = defaultdict(list)  # skill -> rows (reported once per skill)
    for path in paths:
        rows = _read(path)
        missing = BANK_COLUMNS - set(rows[0].keys() if rows else [])
        if missing:
            errs.append(f"{path}: missing column(s) {', '.join(sorted(missing))}")
            continue
        for n, r in enumerate(rows, start=2):
            where = f"{Path(path).name} row {n}"
            r = {k: (v or "") for k, v in r.items()}
            code = lookup.get(r["section"].strip().lower())
            if not code:
                errs.append(f"{where}: section {r['section']!r} is not one of the sheet's sections")
                continue
            paper = r["paper"].strip()
            if not paper:
                errs.append(f"{where}: no paper")
                continue
            p = papers.setdefault(paper, {"code": code, "items": {}})
            if p["code"] != code:
                errs.append(f"{where}: paper {paper!r} mixes sections {p['code']} and {code}")
                continue
            try:
                q = int(r["question"])
            except ValueError:
                errs.append(f"{where}: question number {r['question']!r} is not a number")
                continue
            answer = r["answer"].strip().upper()
            if answer not in settings.OPTIONS:
                errs.append(f"{where}: answer {r['answer']!r} not in {settings.OPTIONS}")
            skill = r["skill"]  # not stripped: a stray space must be caught, not hidden
            if not skill.strip():
                errs.append(f"{where}: no skill")
            elif skill not in skills:
                unknown[skill].append(where)
            if q in p["items"]:
                errs.append(f"{where}: {paper} question {q} appears twice")
            item = {"q": q, "answer": answer, "skill": skill}
            if r.get("question_id", "").strip():
                item["id"] = r["question_id"].strip()
            item.update({m: r[m].strip() for m in META if r.get(m, "").strip()})
            p["items"][q] = item
    for skill, rows in unknown.items():
        errs.append(f"skill {skill!r} not in the report engine's tips.csv ({len(rows)} row(s), first: {rows[0]})")
    for paper, p in papers.items():
        nums = sorted(p["items"])
        if nums != list(range(1, settings.QUESTIONS_PER_SECTION + 1)):
            errs.append(f"{paper}: has questions {_ranges(nums)}, expected 1..{settings.QUESTIONS_PER_SECTION}")
    return papers


def _ranges(nums: list[int]) -> str:
    if not nums:
        return "none"
    out, start = [], nums[0]
    for a, b in zip(nums, nums[1:] + [None]):
        if b != a + 1:
            out.append(f"{start}" if start == a else f"{start}-{a}")
            start = b
    return ", ".join(out)


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
        return len(text) == 10
    except ValueError:
        return False


def build_keys(mocks_csv: str, papers: dict[str, dict], errs: list[str], warns: list[str]) -> list[dict]:
    rows = _read(mocks_csv)
    codes = [s["code"] for s in settings.SECTIONS]
    need = {"mock", "title", "date"}
    if not rows or not need <= set(rows[0].keys()):
        errs.append(f"{mocks_csv}: needs the columns mock,title,date,{','.join(codes)}")
        return []
    keys, used, dates = [], defaultdict(list), {}
    for n, r in enumerate(rows, start=2):
        r = {k: (v or "").strip() for k, v in r.items()}
        mock = r["mock"]
        if not mock:
            continue
        where = f"{Path(mocks_csv).name} row {n} (mock {mock})"
        if not mock.replace("_", "").isalnum():
            errs.append(f"{where}: mock must be letters/numbers, e.g. 1")
            continue
        if not r["date"]:
            warns.append(f"mock {mock}: no date yet, so mocks are ordered by number")
        elif not _is_date(r["date"]):
            errs.append(f"{where}: date {r['date']!r} is not YYYY-MM-DD")
        elif r["date"] in dates:
            errs.append(f"{where}: same date as mock {dates[r['date']]}")
        else:
            dates[r["date"]] = mock
        key = {"test_id": f"mock_test_{mock}", "title": r["title"] or f"Mock {mock}",
               "date": r["date"], "sections": {}, "papers": {}}
        for code in codes:
            paper = r.get(code, "")
            if not paper:
                warns.append(f"mock {mock}: no {code} paper mapped, so {code} is not marked")
                continue
            p = papers.get(paper)
            if not p:
                errs.append(f"{where}: {code} paper {paper!r} is not in the bank")
                continue
            if p["code"] != code:
                errs.append(f"{where}: {paper!r} is a {p['code']} paper but is in the {code} column")
                continue
            used[paper].append(mock)
            key["sections"][code] = [p["items"][q] for q in sorted(p["items"])]
            key["papers"][code] = paper
        keys.append(key)
    for paper, mocks in used.items():
        if len(mocks) > 1:
            warns.append(f"{paper} is used in mocks {', '.join(mocks)}")
    for paper in sorted(set(papers) - set(used)):
        warns.append(f"{paper} is in the bank but not in any mock (fine if it is for later)")
    return keys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bank", nargs="+", help="question bank CSV file(s)")
    ap.add_argument("--mocks", required=True, help="mapping CSV: mock,title,date,RC,QR,AR")
    ap.add_argument("--dry-run", action="store_true", help="check only, write nothing")
    ap.add_argument("--force", action="store_true", help="replace answer keys that already exist")
    ap.add_argument("--out", default=str(settings.KEYS_DIR), help="answer key folder")
    a = ap.parse_args(argv)

    errs, warns = [], []
    papers = load_bank(a.bank, errs)
    keys = build_keys(a.mocks, papers, errs, warns)
    out = Path(a.out)
    existing = [k["test_id"] for k in keys if (out / f"{k['test_id']}.json").exists()]
    if existing and not a.force and not a.dry_run:
        errs.append(f"answer keys already exist for {', '.join(existing)}: add --force to replace them")

    print(f"Bank: {len(papers)} paper(s), {sum(len(p['items']) for p in papers.values())} question(s)")
    for k in keys:
        secs = ", ".join(f"{c}={k['papers'][c]}" for c in k["sections"]) or "nothing mapped"
        print(f"  {k['test_id']}: {k['title']} ({k['date'] or 'no date'}) {secs}")
    for w in warns:
        print("WARN ", w)
    for e in errs:
        print("ERROR", e)
    if errs:
        print(f"{len(errs)} problem(s): nothing written")
        return 1
    if a.dry_run:
        print("Dry run: all valid, nothing written")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for k in keys:
        tmp = out / f"{k['test_id']}.json.tmp"
        tmp.write_text(json.dumps(k, indent=1))
        tmp.replace(out / f"{k['test_id']}.json")
    print(f"Wrote {len(keys)} answer key(s) to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
