"""Build a sample parent report + correction sheet from the real question bank, for client sign-off.

Runs in a throwaway data folder: nothing touches students.csv, answer_keys/ or data/, and no
demo keys can leak in (e.g. as "the next mock"). The student is fictional.

    python tools/sample_report.py --mocks mocks.csv BANK.csv [BANK.csv ...] [--mock 1] [--out samples]

The PDFs contain the real answers: keep them out of git (samples/ is ignored).
"""
import argparse
import os
import random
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
import report  # noqa: E402
import storage  # noqa: E402

STUDENT = {"student_id": "200001", "name": "Ava Sample", "parent_email": "parent@example.com",
           "parent_email_2": "", "batch": "Year 5", "opt_out": ""}
# Fraction answered correctly per section, plus a couple of blanks: a believable mid-range child.
RIGHT = {"RC": 0.74, "QR": 0.66, "AR": 0.6}
WRITING = 52


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bank", nargs="+")
    ap.add_argument("--mocks", required=True)
    ap.add_argument("--mock", default="1")
    ap.add_argument("--out", default=str(settings.BASE_DIR / "samples"))
    a = ap.parse_args(argv)
    try:
        if import_bank.main([*a.bank, "--mocks", a.mocks, "--out", str(settings.KEYS_DIR)]):
            return 1
        test_id = f"mock_test_{a.mock}"
        key = storage.load_key(test_id)
        storage.save_students({STUDENT["student_id"]: STUDENT})

        rnd = random.Random(2026)
        qs = {}
        for code, items in key["sections"].items():
            blanks = set(rnd.sample(range(1, len(items) + 1), 2 if code != "RC" else 1))
            for it in items:
                if it["q"] in blanks:
                    ans = None
                elif rnd.random() < RIGHT.get(code, 0.6):
                    ans = it["answer"]
                else:
                    ans = rnd.choice([o for o in settings.OPTIONS if o != it["answer"]])
                qs[f"{code}{it['q']}"] = {"answer": ans, "flagged": False, "reason": "", "fills": {}}
        r = {"upload_id": "sample", "test_id": test_id, "created_at": storage.now_iso(),
             "student_id": STUDENT["student_id"], "questions": qs, "overrides": {}, "error": None,
             "status": "Approved", "writing": WRITING}
        storage.save_result(r)

        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        name = f"Sample - {key['title']}"
        rep = report.build_report(r, out / f"{name} report.pdf")
        cor = corrections.build_corrections(r, out / f"{name} corrections.pdf")
        sc = marking.score(r, key)
        print(f"Total {sc['total']} / {sc['max_total']:g}  band {settings.band_for(sc['total'])[0]}")
        for c, s in sc["sections"].items():
            print(f"  {s['label']}: {s['text']} -> {s['scaled']}")
        print(f"  Writing: {WRITING}")
        print(f"wrote {rep}\nwrote {cor}")
        return 0
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
