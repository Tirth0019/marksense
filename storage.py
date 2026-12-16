"""File-based storage: JSON + CSV, no database.

For one centre, ~100 students and 10 mocks this is ~1,000 small JSON files.
Plain files are trivial to back up (one tar command, step 2.6), inspect and restore.

Layout under data/:
  uploads/<test_id>/<upload_id>.jpg
  results/<test_id>/<upload_id>.json
  reports/<test_id>/<student_id>.pdf
"""
import csv
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import settings

# New columns go at the END so older students.csv files still load.
STUDENT_FIELDS = ["student_id", "name", "parent_email", "batch", "opt_out", "parent_email_2", "year", "parent_name"]
STUDENT_BACKUPS_KEPT = 50

# One worker process (deploy/marksense.service), so a thread lock is enough to stop
# two tutors saving the student list at the same moment and losing one change.
students_lock = threading.Lock()


# ---------------------------------------------------------------- helpers
def _atomic_write_json(path: Path, data) -> None:
    """Write via temp file + rename so a crash never leaves half a JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_upload_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


# ---------------------------------------------------------------- students
def load_students() -> dict[str, dict]:
    if not settings.STUDENTS_CSV.exists():
        return {}
    # utf-8-sig: also reads files saved from Excel ("CSV UTF-8" adds a BOM)
    with open(settings.STUDENTS_CSV, newline="", encoding="utf-8-sig") as f:
        # every field always present: older files lack columns added later (parent_email_2)
        return {r["student_id"].strip(): {**dict.fromkeys(STUDENT_FIELDS, ""),
                                          **{k: (v or "") for k, v in r.items() if k}}
                for r in csv.DictReader(f) if (r.get("student_id") or "").strip()}


def _backup_students() -> None:
    """Copy students.csv to data/student_backups/ before every change (undo for mistakes)."""
    src = settings.STUDENTS_CSV
    if not src.exists():
        return
    bdir = settings.DATA_DIR / "student_backups"
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / f"students-{datetime.now():%Y%m%d-%H%M%S-%f}.csv").write_bytes(src.read_bytes())
    for old in sorted(bdir.glob("students-*.csv"))[:-STUDENT_BACKUPS_KEPT]:
        old.unlink()


def save_students(students: dict[str, dict]) -> None:
    _backup_students()
    path = settings.STUDENTS_CSV
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    # utf-8-sig so names like "Zoë" open correctly when the client opens the file in Excel
    with os.fdopen(fd, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=STUDENT_FIELDS)
        w.writeheader()
        for s in sorted(students.values(), key=lambda s: s["student_id"]):
            w.writerow({k: s.get(k, "") for k in STUDENT_FIELDS})
    os.replace(tmp, path)  # atomic: a crash never leaves half a student list


def next_student_id(students: dict[str, dict]) -> str:
    """Next free ID (settings.ID_DIGITS digits; the ID is bubbled on the answer sheet).
    Starts at 101; 9xx is reserved for seed_demo.py."""
    d = settings.ID_DIGITS
    first, last = 10 ** (d - 1) + 1, 9 * 10 ** (d - 1) - 1      # 3 digits: 101 .. 899
    nums = [int(i) for i in students if i.isdigit() and len(i) == d and int(i) <= last]
    n = max(nums) + 1 if nums else first
    while f"{n:0{d}d}" in students:
        n += 1
    return f"{n:0{d}d}" if n <= last else ""


# ---------------------------------------------------------------- answer keys
def mock_number(test_id: str) -> float:
    """mock_test_7 -> 7. Anything without a number sorts last."""
    tail = test_id.rsplit("_", 1)[-1]
    return int(tail) if tail.isdigit() else float("inf")


def load_keys() -> dict[str, dict]:
    """test_id -> key dict, in mock order (progress depends on it): by date when every mock
    has one, otherwise by mock number (future mocks often have no date yet)."""
    keys = {}
    for p in settings.KEYS_DIR.glob("mock_test_*.json"):
        k = json.loads(p.read_text())
        keys[k["test_id"]] = k
    if keys and all(k.get("date") for k in keys.values()):
        order = lambda kv: (kv[1]["date"], mock_number(kv[0]), kv[0])  # noqa: E731
    else:
        order = lambda kv: (mock_number(kv[0]), kv[0])  # noqa: E731
    return dict(sorted(keys.items(), key=order))


def next_mock(test_id: str) -> dict | None:
    """The mock after this one, for "the next mock" in parent emails. Only when it has a
    date: an email never announces a mock whose date isn't decided."""
    ids = list(load_keys())
    if test_id not in ids or ids.index(test_id) + 1 >= len(ids):
        return None
    nxt = load_key(ids[ids.index(test_id) + 1])
    return nxt if nxt.get("date") else None


def parent_emails(student: dict) -> list[str]:
    return [e for e in (student.get("parent_email", ""), student.get("parent_email_2", "")) if e]


def load_key(test_id: str) -> dict:
    return json.loads((settings.KEYS_DIR / f"{test_id}.json").read_text())


def load_skills() -> dict[str, str]:
    """skill name -> practice tip, from the report engine's tips.csv (her master skill list)."""
    if not settings.TIPS_FILE.exists():
        return {}
    with open(settings.TIPS_FILE, newline="", encoding="utf-8-sig") as f:
        return {r["skill"]: r.get("tip") or "" for r in csv.DictReader(f) if r.get("skill")}


# ---------------------------------------------------------------- results
def result_path(test_id: str, upload_id: str) -> Path:
    return settings.RESULT_DIR / test_id / f"{upload_id}.json"


def save_result(r: dict) -> None:
    r["updated_at"] = now_iso()
    _atomic_write_json(result_path(r["test_id"], r["upload_id"]), r)


# Status names used before the Verified step existed -> today's names.
_OLD_STATUS = {"Ready": "Uploaded"}


def _upgrade(r: dict) -> dict:
    r["status"] = _OLD_STATUS.get(r.get("status"), r.get("status"))
    return r


def load_result(test_id: str, upload_id: str) -> dict:
    return _upgrade(json.loads(result_path(test_id, upload_id).read_text()))


def list_results(test_id: str | None = None) -> list[dict]:
    pattern = f"{test_id}/*.json" if test_id else "*/*.json"
    out = [_upgrade(json.loads(p.read_text())) for p in settings.RESULT_DIR.glob(pattern)]
    return sorted(out, key=lambda r: r.get("created_at", ""), reverse=True)


def results_for_student(student_id: str) -> list[dict]:
    return [r for r in list_results() if r.get("student_id") == student_id]
