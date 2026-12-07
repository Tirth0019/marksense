"""Print one sheet per student with name printed and ID bubbles PRE-FILLED.

Removes the biggest real-world error source (children mis-bubbling their ID).
Bring a few blank sheets for walk-ins; their ID is bubbled by the tutor at check-in.

    python3 tools/print_personalised.py                 # all students
    python3 tools/print_personalised.py --batch "Sat AM"
    -> personalised_sheets.pdf   (print at 100% / Actual size, one-sided)
"""
import argparse
from pathlib import Path

import _path  # noqa: F401
import make_sheet
import storage

ap = argparse.ArgumentParser()
ap.add_argument("--batch")
ap.add_argument("--out", default="personalised_sheets.pdf")
a = ap.parse_args()

students = [s for s in storage.load_students().values()
            if not a.batch or s.get("batch") == a.batch]
students.sort(key=lambda s: (s.get("batch", ""), s["name"]))
make_sheet.draw(Path(a.out), [{"id": s["student_id"], "name": s["name"]} for s in students])
print(f"wrote {a.out} with {len(students)} sheets")
