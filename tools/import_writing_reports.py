"""Import the client's Writing reports (.docx or .pdf, one per student) for one mock.
(The same as Reports -> Upload Writing reports on the website.)

    python3 tools/import_writing_reports.py --test mock_test_1 "/path/WRITING REPORT"/*.docx --dry-run
    python3 tools/import_writing_reports.py --test mock_test_1 "/path/WRITING REPORT"/*.docx

Each file is matched to a student by the name in the report (full name, else first name, which
must be unique on the student list). Writes data/writing_reports/<test>/<student_id>.json.
Nothing is written if any file fails; an existing file is only replaced with --force.
After importing, open the mock's Reports page: the build picks the new Writing up by itself.
"""
import argparse
import json
import sys

import _path  # noqa: F401  (repo root on sys.path)
import storage
import writing_import


def match(rep, f, students):
    sid, how = writing_import.match(writing_import.names_in(rep, f), students)
    return sid, (None if sid else how)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", required=True, help="e.g. mock_test_1")
    ap.add_argument("--students", help="students CSV (default: the app's students.csv)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    if a.students:
        import settings
        settings.STUDENTS_CSV = __import__("pathlib").Path(a.students)
    students = storage.load_students()
    done, errors, seen = [], [], {}
    for f in a.files:
        if not f.lower().endswith(writing_import.EXTS) or f.rsplit("/", 1)[-1].startswith("~$"):
            continue   # Word's lock file while a report is open
        try:
            with open(f, "rb") as fh:
                data = fh.read()
            rep = writing_import.parse_file(f, data)
        except Exception as e:  # noqa: BLE001 - report every bad file, then stop
            errors.append(f"{f}: {e}")
            continue
        sid, err = match(rep, f.rsplit("/", 1)[-1], students)
        if err:
            errors.append(f"{f}: {rep['name']}: {err}")
            continue
        if sid in seen:
            errors.append(f"{f}: {students[sid]['name']} already comes from {seen[sid]}")
            continue
        seen[sid] = f
        rep["student_id"], rep["source_file"] = sid, f.rsplit("/", 1)[-1]
        target = writing_import.path(a.test, sid)
        if target.exists() and not a.force:
            errors.append(f"{f}: {target} exists (use --force to replace)")
            continue
        done.append((sid, rep, target, f, data))
        warn = ("  WARNING: " + "; ".join(rep["warnings"])) if rep["warnings"] else ""
        print(f"{sid} {students[sid]['name']:<22} {rep['score']:>5g}/100  {rep['band']:<12} "
              f"{len(rep['criteria'])} criteria, {len(rep['lines'])} lines, {len(rep['working'])} strengths, "
              f"{len(rep['targets'])} targets{warn}")
    if errors:
        print("\nNothing written. Fix these first:\n  " + "\n  ".join(errors))
        return 1
    if a.dry_run:
        print(f"\nDry run: {len(done)} report(s) OK, nothing written.")
        return 0
    for sid, rep, target, f, data in done:
        writing_import.save(a.test, sid, rep, f.rsplit("/", 1)[-1], data)
    print(f"\nWrote {len(done)} report(s) to {writing_import.DIR / a.test}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
