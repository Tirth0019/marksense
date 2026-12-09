"""Sample parent reports + correction sheets for client sign-off, made the way MarkSense makes them.

Her six simulated students (report_engine/examples/responses_mock1_SAMPLE.csv) go through the real
pipeline: checked sheets -> exporter -> her report engine. It also checks that the exporter writes
her sample CSV back exactly, so the format is proven to match.

Runs in a throwaway data folder: nothing touches students.csv, answer_keys/ or data/.

    python tools/sample_report.py [--mocks mocks.csv] [--responses CSV] [--out samples]

Needs her question banks in report_engine/banks/. The PDFs hold real answers: samples/ is not in git.
"""
import argparse
import csv
import os
import shutil
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="marksense-sample-"))
os.environ["MARKSENSE_DATA_DIR"] = str(TMP / "data")

import _path  # noqa: E402,F401
import settings  # noqa: E402

settings.KEYS_DIR = TMP / "keys"
settings.STUDENTS_CSV = TMP / "students.csv"
settings.KEYS_DIR.mkdir(parents=True)

import corrections  # noqa: E402
import import_bank  # noqa: E402
import marking  # noqa: E402
import parent_reports  # noqa: E402
import storage  # noqa: E402

CODE = {s["label"]: s["code"] for s in settings.SECTIONS}


def _safe(text: str) -> str:
    return "".join(c for c in text if c.isalnum() or c in " -_()").strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mocks", default=str(settings.BASE_DIR / "mocks.csv"))
    ap.add_argument("--responses", default=str(settings.ENGINE_DIR / "examples" / "responses_mock1_SAMPLE.csv"))
    ap.add_argument("--out", default=str(settings.BASE_DIR / "samples"))
    a = ap.parse_args(argv)
    parent_reports.BACKGROUND = False
    try:
        banks = sorted(str(p) for p in settings.ENGINE_BANKS_DIR.glob("question_bank_*.csv"))
        if not banks or import_bank.main([*banks, "--mocks", a.mocks, "--out", str(settings.KEYS_DIR)]):
            print("could not import the banks in report_engine/banks/")
            return 1
        with open(a.responses, newline="", encoding="utf-8-sig") as f:
            given = list(csv.DictReader(f))
        title = given[0]["mock"]
        test_id = next(t for t, k in storage.load_keys().items() if k["title"] == title)

        students, results = {}, {}
        for row in given:
            sid = row["student_id"]
            students.setdefault(sid, {"student_id": sid, "name": row["student_name"], "year": row["year_level"],
                                      "parent_email": f"parent{sid}@example.com", "parent_email_2": "",
                                      "batch": "", "opt_out": ""})
            r = results.setdefault(sid, {"upload_id": f"sample-{sid}", "test_id": test_id, "student_id": sid,
                                         "created_at": storage.now_iso(), "questions": {}, "overrides": {},
                                         "error": None, "status": "Verified"})
            if row["section"] == "Writing":
                r["writing"] = float(row["response"])
            else:   # what the reader would have stored after a tutor checked the sheet
                r["questions"][f"{CODE[row['section']]}{row['question']}"] = {
                    "answer": row["response"] or None, "flagged": False, "reason": "", "fills": {}}
        storage.save_students(students)
        for r in results.values():
            storage.save_result(r)

        exported = parent_reports.export_rows(test_id)
        same = sorted(tuple(r.values()) for r in exported) == sorted(tuple(r.values()) for r in given)
        print(f"exporter output identical to {Path(a.responses).name}: {'yes' if same else 'NO'}")
        manifest = parent_reports.build(test_id)

        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        key = storage.load_key(test_id)
        built = parent_reports.ready_dir(test_id)
        for sid in manifest["students"]:
            s, r = students[sid], results[sid]
            name = f"{_safe(s['name'])} - {key['title']}"
            shutil.copy2(built / f"{sid}.pdf", out / f"{name} report.pdf")
            corrections.build_corrections(r, out / f"{name} corrections.pdf")
            sc = marking.score(r, key)
            secs = "  ".join(f"{x['label'].split()[0]} {x['correct']}/35={x['scaled']:g}" for x in sc["sections"].values())
            print(f"{s['name']:<15} {s['year']}  {secs}  Writing {r['writing']:g}  "
                  f"total {sc['total']:g} {settings.band_for(sc['total'])[0]}")
        print(f"wrote {2 * len(manifest['students'])} PDFs to {out}")
        return 0 if same else 1
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
