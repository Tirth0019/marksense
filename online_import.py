"""Online results (Testmoz): students who sat a paper online instead of on an OMR sheet.

Testmoz exports one CSV per test: Name, Start/End Datetime, Time, Percent, Points Earned, Points
Possible, then one column per question (the letter chosen, empty when skipped). The file does not
say which subject it is, so the tutor picks it, and every row is checked against that subject's
answer key: our mark must give exactly Testmoz's own points. A file whose questions are in a
different order (or the wrong subject chosen) is refused, never guessed.

Each student gets one result per mock, the same as a scanned sheet: an online section goes into the
student's existing sheet for that mock (replacing that section), or into a new online result. From
then on it is an ordinary sheet: checked, scored (scaled tables included), reported and emailed as usual.
"""
import csv
import io
import json
import re
import secrets
import shutil
import time
from pathlib import Path

import settings
import storage

DIR = settings.DATA_DIR / "online_results"
PENDING_HOURS = 24
MAX_FILE_BYTES = 2 * 2**20
NAME_COLS = ("name",)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{8,32}")


def _safe_id(x: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", x or ""):
        raise ValueError("bad id")
    return x


def sections() -> dict[str, str]:
    return {s["code"]: s["label"] for s in settings.SECTIONS}


# ------------------------------------------------------------------ reading the file
def parse(raw: bytes) -> list[dict]:
    """Testmoz rows: name, answers (one per question, None = skipped), earned, possible, percent, started."""
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("the file is larger than 2 MB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    table = list(csv.reader(io.StringIO(text)))
    if not table:
        raise ValueError("the file is empty")
    head = [h.strip().lower() for h in table[0]]
    need = ("name", "percent", "points earned", "points possible")
    if not all(n in head for n in need):
        raise ValueError("this is not a Testmoz results export (it needs the columns Name, Percent, "
                         "Points Earned and Points Possible)")
    at = {n: head.index(n) for n in need}
    first_q = at["points possible"] + 1
    start = head.index("start datetime") if "start datetime" in head else None
    rows = []
    for line in table[1:]:
        if not line or not (line[at["name"]] if len(line) > at["name"] else "").strip():
            continue
        try:
            earned = float(line[at["points earned"]])
            possible = float(line[at["points possible"]])
        except (ValueError, IndexError):
            raise ValueError(f"the points for {line[at['name']].strip()} can't be read")
        answers = [(a or "").strip().upper() or None for a in line[first_q:]]
        while answers and answers[-1] is None and len(answers) > settings.QUESTIONS_PER_SECTION:
            answers.pop()
        rows.append({"name": line[at["name"]].strip(), "answers": answers[:settings.QUESTIONS_PER_SECTION],
                     "n_columns": len(answers), "earned": earned, "possible": possible,
                     "percent": line[at["percent"]].strip(),
                     "started": (line[start].strip()[:16] if start is not None and len(line) > start else "")})
    if not rows:
        raise ValueError("the file has no students in it")
    return rows


def key_answers(key: dict, code: str) -> list[str]:
    items = sorted(key["sections"].get(code) or [], key=lambda i: i["q"])
    return [i["answer"] for i in items]


def check(row: dict, key: dict, code: str) -> dict:
    """Our mark for this row on this subject, and whether it gives exactly Testmoz's own points."""
    k = key_answers(key, code)
    right = sum(a is not None and a == b for a, b in zip(row["answers"], k))
    ok = bool(k) and row["n_columns"] == len(k) and row["possible"] > 0 \
        and abs(right * row["possible"] / len(k) - row["earned"]) < 0.01
    return {"right": right, "of": len(k), "ok": ok,
            "answered": sum(a is not None for a in row["answers"])}


def best_subject(rows: list[dict], key: dict) -> str | None:
    """The one subject whose answer key gives Testmoz's points for every student, if any."""
    fits = [c for c in sections() if all(check(r, key, c)["ok"] for r in rows)]
    return fits[0] if len(fits) == 1 else None


# ------------------------------------------------------------------ matching a name to a student
def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[^a-z]+", (name or "").lower()) if t]


def match_student(name: str, students: dict) -> str | None:
    """A student whose name fits the name typed in Testmoz: every word typed starts a word of the
    student's name, in order ("Mahi.B" -> Mahi Bhargava). Only an unambiguous match counts."""
    typed = _tokens(name)
    if not typed:
        return None
    exact = [sid for sid, s in students.items() if _tokens(s.get("name")) == typed]
    if len(exact) == 1:
        return exact[0]
    hits = []
    for sid, s in students.items():
        words = _tokens(s.get("name"))
        i = 0
        for t in typed:
            while i < len(words) and not words[i].startswith(t):
                i += 1
            if i == len(words):
                break
            i += 1
        else:
            if words and words[0].startswith(typed[0]):
                hits.append(sid)
    return hits[0] if len(hits) == 1 else None


# ------------------------------------------------------------------ pending uploads
def _pending_dir(test_id: str) -> Path:
    return DIR / _safe_id(test_id) / "_pending"


def stage(test_id: str, filename: str, raw: bytes, code: str, rows: list[dict]) -> str:
    base = _pending_dir(test_id)
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():
        if old.is_dir() and time.time() - old.stat().st_mtime > PENDING_HOURS * 3600:
            shutil.rmtree(old, ignore_errors=True)
    token = secrets.token_urlsafe(12)
    d = base / token
    d.mkdir()
    (d / "file.csv").write_bytes(raw)
    (d / "rows.json").write_text(json.dumps({"file": filename, "code": code, "rows": rows}), encoding="utf-8")
    return token


def pending(test_id: str, token: str) -> tuple[dict, Path] | None:
    try:
        if not _TOKEN.fullmatch(token or ""):
            return None
        d = _pending_dir(test_id) / token
        return json.loads((d / "rows.json").read_text(encoding="utf-8")), d
    except (OSError, ValueError):
        return None


def drop_pending(test_id: str, token: str) -> None:
    if _TOKEN.fullmatch(token or ""):
        shutil.rmtree(_pending_dir(test_id) / token, ignore_errors=True)


def keep_original(test_id: str, code: str, filename: str, raw: bytes) -> str:
    """The Testmoz file as uploaded, kept for the record (backed up with data/)."""
    d = DIR / _safe_id(test_id) / "files"
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]", "_", Path(filename or "results.csv").name)[:80]
    p = d / f"{time.strftime('%Y%m%d-%H%M%S')}-{code}-{safe}"
    p.write_bytes(raw)
    return str(p.relative_to(settings.DATA_DIR))


# ------------------------------------------------------------------ the student's sheet
def existing_sheet(test_id: str, student_id: str) -> dict | None:
    """The student's sheet for this mock (scanned or online), if there is one in play."""
    for r in storage.list_results(test_id):
        if r.get("student_id") == student_id and r["status"] != "Retake photo":
            return r
    return None


def section_answered(r: dict, code: str) -> int:
    """How many questions of this section the sheet has an answer for (after the tutor's corrections)."""
    n = 0
    for q in range(1, settings.QUESTIONS_PER_SECTION + 1):
        qid = f"{code}{q}"
        a = r.get("overrides", {}).get(qid, (r["questions"].get(qid) or {}).get("answer"))
        n += a is not None
    return n


def blank_result(test_id: str, student_id: str) -> dict:
    qs = {f"{s['code']}{q}": {"answer": None, "flagged": False, "reason": "", "fills": {}}
          for s in settings.SECTIONS for q in range(1, settings.QUESTIONS_PER_SECTION + 1)}
    return {"upload_id": storage.new_upload_id(), "test_id": test_id, "created_at": storage.now_iso(),
            "original_name": "Online (Testmoz)", "student_id": student_id, "questions": qs,
            "overrides": {}, "status": "Uploaded", "error": None, "source": "online", "online": {}}


def missing_sections(r: dict) -> list[str]:
    """For an online-only result: the subjects with no Testmoz file yet."""
    if r.get("source") != "online":
        return []
    return [label for code, label in sections().items() if code not in (r.get("online") or {})]


def put(r: dict, code: str, answers: list, meta: dict) -> dict:
    """Write one subject's online answers into the sheet (replacing that section)."""
    for q in range(1, settings.QUESTIONS_PER_SECTION + 1):
        qid = f"{code}{q}"
        a = answers[q - 1] if q - 1 < len(answers) else None
        a = a if a in settings.OPTIONS else None
        r["questions"][qid] = {"answer": a, "flagged": False, "reason": "online", "fills": {}}
        r.get("overrides", {}).pop(qid, None)
    r.setdefault("online", {})[code] = meta
    return r
