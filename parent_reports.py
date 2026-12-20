"""Parent reports: MarkSense's checked sheets -> the client's report engine (report_engine/).

1. export_rows() turns every checked sheet of a mock into her responses format, exactly as
   report_engine/examples/responses_TEMPLATE.csv: one row per question, a blank response for an
   unanswered question, and one Writing row (WR-P<n>) holding the mark.
2. build() passes those rows straight to load_inputs / analyse / build_report (no temp files) and
   writes one PDF per student. Each student's report is built as soon as their own sheet is checked
   and has its Writing mark; sheets that aren't ready yet are skipped (listed on the Reports page),
   never blocking anyone else. Reports show no class averages (rules.SHOW_CLASS).
3. build.json records a fingerprint of everything that went in (answers, Writing marks, names,
   years, the engine and its config). A report whose inputs changed since is never previewed,
   zipped or sent: it is rebuilt first.

Building takes about a second per student, so it runs in a background thread (one worker
process, see deploy/marksense.service, so an in-process lock is enough).
"""
import csv
import hashlib
import io
import json
import logging
import shutil
import threading
from datetime import date

import marking
import settings
import storage
import writing_import

log = logging.getLogger("marksense.reports")

COLUMNS = ["mock", "student_id", "student_name", "year_level", "section", "question_id", "question", "response"]
RUBRIC, FEEDBACK = "Writing rubric", "Writing feedback"   # extra sections for the Writing card
PREFIX = {"RC": "RD", "QR": "QR", "AR": "AR"}            # question_id prefix in her banks
MOCK_COLUMN = {"RC": "reading_paper", "QR": "qr_paper", "AR": "ar_paper"}  # her config/mocks.csv
BACKGROUND = True   # tests set False: a build then runs inside the call
AUTO = True         # tests set False: page loads and saves don't start builds by themselves

_lock = threading.Lock()
_building: set[str] = set()
_rerun: set[str] = set()


class NotReady(Exception):
    """The mock can't be built yet; .problems says what the tutor must do first."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__(" ".join(problems))


class Unavailable(Exception):
    """No up-to-date report to serve. .state: waiting / building / failed."""

    def __init__(self, state: str, message: str):
        self.state, self.message = state, message
        super().__init__(message)


def _engine():
    from report_engine import generate_report  # loads matplotlib: only when a build runs
    return generate_report


def _dir(test_id: str):
    return settings.REPORT_DIR / test_id / "parent"


def _names(items: list[str], limit: int = 5) -> str:
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


# ---------------------------------------------------------------- what is ready
def sheets(test_id: str) -> list[dict]:
    """Every sheet that counts for this mock (discarded retakes left out)."""
    return [r for r in storage.list_results(test_id) if r["status"] != "Retake photo"]


def _mock_row(key: dict) -> dict | None:
    path = settings.ENGINE_CONFIG_DIR / "mocks.csv"
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8-sig") as f:
        return next((r for r in csv.DictReader(f) if r["mock"] == key["title"]), None)


def _paper_number(paper: str) -> str:
    tail = (paper or "").strip().rsplit(" ", 1)[-1]
    return tail if tail.isdigit() else ""


def _blockers(test_id: str) -> list[str]:
    """Problems with the mock itself: no report at all can be built until they're fixed."""
    key = storage.load_key(test_id)
    out = []
    row = _mock_row(key)
    if row is None:
        out.append(f"{key['title']} is not in the report engine's config/mocks.csv.")
    missing = [s["label"] for s in settings.SECTIONS if not key["sections"].get(s["code"])]
    if missing:
        out.append(f"{key['title']} has no paper for {_names(missing)}.")
    return out


def split(test_id: str, students: dict | None = None) -> tuple[list[dict], list[str]]:
    """(sheets whose report can be built now, one line per sheet that can't yet and why).
    A sheet that isn't ready only waits for itself: it never holds up anyone else's report."""
    students = storage.load_students() if students is None else students
    rs = sheets(test_id)
    ids = [r.get("student_id") for r in rs]

    def who(r):
        return students.get(r.get("student_id"), {}).get("name") or r.get("student_id") or r["upload_id"]
    ready, skipped = [], []
    for r in sorted(rs, key=lambda r: (r.get("student_id") or "", r["upload_id"])):
        sid = r.get("student_id")
        if r["status"] not in marking.CHECKED:
            why = "sheet still to check on the Scan page"
        elif sid not in students:
            why = "not on the student list (fix the student ID on the check page)"
        elif ids.count(sid) > 1:
            why = "more than one sheet: discard the extra one on the Scan page"
        elif students[sid].get("year") not in settings.YEAR_LEVELS:
            why = "Year not set: edit the student"
        elif marking.writing_mark(r) is None:
            n = len(marking.writing_rubric())
            why = ("Writing mark missing: " + (f"enter all {n} Writing marks" if n else "enter the mark")
                   + " on the sheet's check page, or upload the Writing report")
        else:
            ready.append(r)
            continue
        skipped.append(f"{who(r)}: {why}.")
    return ready, skipped


def problems(test_id: str, students: dict | None = None) -> list[str]:
    """Everything still to do for this mock, in words a tutor can act on."""
    rs = sheets(test_id)
    return _blockers(test_id) + (split(test_id, students)[1] if rs else ["No sheets uploaded for this mock yet."])


# ---------------------------------------------------------------- exporter
def export_rows(test_id: str) -> list[dict]:
    """Her responses format for every sheet that is ready (see split). NotReady only if the mock
    itself has a problem or no sheet is ready yet."""
    students = storage.load_students()
    found = _blockers(test_id)
    if found:
        raise NotReady(found)
    ready, skipped = split(test_id, students)
    if not ready:
        raise NotReady(["No report can be built yet."] + skipped if sheets(test_id)
                       else ["No sheets uploaded for this mock yet."])
    key = storage.load_key(test_id)
    mock_row = _mock_row(key)
    rows = []
    for r in ready:
        s = students[r["student_id"]]
        base = {"mock": key["title"], "student_id": r["student_id"], "student_name": s["name"],
                "year_level": s["year"]}
        answers = marking.final_answers(r)
        for sec in settings.SECTIONS:
            code, paper = sec["code"], _paper_number(mock_row[MOCK_COLUMN[sec["code"]]])
            for item in sorted(key["sections"][code], key=lambda i: i["q"]):
                rows.append({**base, "section": sec["label"],
                             "question_id": f"{PREFIX[code]}-P{paper}-Q{item['q']:02d}",
                             "question": str(item["q"]), "response": answers.get(f"{code}{item['q']}") or ""})
        number = storage.mock_number(test_id)
        wr_id = f"WR-P{number if number != float('inf') else ''}"
        rows.append({**base, "section": "Writing", "question_id": wr_id,
                     "question": "", "response": f"{marking.writing_mark(r):g}"})
        # Mock 1: the client's imported Writing report travels whole (and is in the fingerprint)
        if (imported := writing_import.for_result(r)):
            rows.append({**base, "section": writing_import.SECTION, "question_id": f"{wr_id}-report",
                         "question": "report", "response": json.dumps(imported, sort_keys=True, ensure_ascii=False)})
            continue
        # The Writing card: one row per criterion, then the two comments (her engine reads these sections)
        marks = marking.writing_criteria(r)
        for c in marking.writing_rubric():
            rows.append({**base, "section": RUBRIC, "question_id": f"{wr_id}-{c['key']}",
                         "question": c["key"], "response": f"{marks[c['key']]:g}"})
        for field in ("strength", "next"):
            if (text := (r.get(f"writing_{field}") or "").strip()):
                rows.append({**base, "section": FEEDBACK, "question_id": f"{wr_id}-{field}",
                             "question": field, "response": text})
    return rows


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def _nice_date(iso: str | None) -> str | None:
    try:
        d = date.fromisoformat(iso or "")
    except ValueError:
        return None
    return f"{d.day} {d:%B %Y}"   # 20 December 2026, as in her mocks.csv


def _fingerprint(test_id: str, rows: list[dict]) -> str:
    """Changes whenever anything printed on any report of this mock could change."""
    key = storage.load_key(test_id)
    h = hashlib.sha256(json.dumps(rows, sort_keys=True).encode())
    h.update(json.dumps({"date": key.get("date"), "cutoffs": settings.SHOW_CUTOFFS,
                         "style": settings.REPORT_STYLE}).encode())
    engine = settings.ENGINE_DIR
    files = [engine / "generate_report.py", engine / "simple_report.py", engine / "templates_extra.py", engine / "tutor_tags.py",
             engine / "cutoffs.py", engine / "rules.py", engine / "assets" / "logo.png",
             *sorted(settings.ENGINE_CONFIG_DIR.glob("*.csv")), *sorted(settings.ENGINE_BANKS_DIR.glob("*.csv"))]
    for p in files:
        if p.exists():
            h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()


def _check_bank(inp: dict, key: dict) -> None:
    """Her bank (used for the report) must say exactly what the imported key (used on screen and
    for the correction sheet) says, question by question."""
    bad, mock_row = [], _mock_row(key)
    for sec in settings.SECTIONS:
        paper = _paper_number(mock_row[MOCK_COLUMN[sec["code"]]])
        for item in key["sections"][sec["code"]]:
            qid = f"{PREFIX[sec['code']]}-P{paper}-Q{item['q']:02d}"
            q = inp["bank"].get(qid)
            if q is None:
                bad.append(f"{qid} missing")
            elif item.get("id") and item["id"] != qid:
                bad.append(f"{sec['code']}{item['q']} is {item['id']} in the key, {qid} in the bank")
            elif q["answer"].strip().upper() != item["answer"] or q["skill"] != item["skill"]:
                bad.append(f"{qid} answer/skill differs")
    if bad:
        raise NotReady([f"The report engine's question bank does not match the {key['title']} answer key "
                        f"({_names(bad, 3)}). Re-import the bank or copy the matching bank files."])


# ---------------------------------------------------------------- building
def _manifest(test_id: str) -> dict | None:
    try:
        return json.loads((_dir(test_id) / "build.json").read_text())
    except (OSError, ValueError):
        return None


def _error_file(test_id: str):
    return settings.REPORT_DIR / test_id / "parent-error.json"


def build(test_id: str) -> dict:
    """Build every report of the mock now (in this thread). Returns the new build.json."""
    rows = export_rows(test_id)
    fp = _fingerprint(test_id, rows)
    key = storage.load_key(test_id)
    try:
        eng = _engine()
        try:
            inp = eng.load_inputs(key["title"], rows, str(settings.ENGINE_BANKS_DIR), str(settings.ENGINE_CONFIG_DIR))
        except FileNotFoundError as e:
            raise NotReady([f"The report engine's question banks are missing ({e.filename}). Copy "
                            "question_bank_*.csv into report_engine/banks/ on the server."])
        except ValueError as e:
            raise NotReady([f"Report engine: {e}"])
        _check_bank(inp, key)
        if _nice_date(key.get("date")):   # the imported mock date wins over her mocks.csv
            inp["mock_info"] = {**inp["mock_info"], "date": _nice_date(key["date"])}

        final = _dir(test_id)
        tmp = final.with_name("parent.building")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        builder = eng.build_report
        if settings.REPORT_STYLE == "simple":
            from report_engine import simple_report
            builder = simple_report.build_report
        elif settings.REPORT_STYLE in ("cards", "letter", "sidebar"):
            from functools import partial
            from report_engine import templates_extra
            builder = partial(templates_extra.build_report, style=settings.REPORT_STYLE)
        for sid in inp["students"]:
            builder(sid, key["title"], None, inp=inp, path=str(tmp / f"{sid}.pdf"), show_cutoffs=settings.SHOW_CUTOFFS)
        from report_engine import tutor_tags
        tutor_tags.write(inp, str(tmp))   # tutors' per-question sub-skill tags; staff only, never emailed
        from report_engine import simple_report as _sr
        summaries = {sid: _sr.email_summary(sid, key["title"], inp) for sid in inp["students"]}
        (tmp / "summaries.json").write_text(json.dumps(summaries, indent=2))   # what the results email shows
        manifest = {"fingerprint": fp, "built_at": storage.now_iso(), "students": list(inp["students"]),
                    "class_size": len(inp["students"])}
        (tmp / "build.json").write_text(json.dumps(manifest, indent=2))
        old = final.with_name("parent.old")
        shutil.rmtree(old, ignore_errors=True)
        if final.exists():
            final.rename(old)
        tmp.rename(final)          # a half-built set is never served
        shutil.rmtree(old, ignore_errors=True)
        _error_file(test_id).unlink(missing_ok=True)
        log.info("built %d parent reports for %s", len(inp["students"]), test_id)
        return manifest
    except Exception as e:
        msg = " ".join(e.problems) if isinstance(e, NotReady) else f"{e.__class__.__name__}: {e}"
        _error_file(test_id).parent.mkdir(parents=True, exist_ok=True)
        _error_file(test_id).write_text(json.dumps({"fingerprint": fp, "error": msg, "at": storage.now_iso()}))
        raise


def _run(test_id: str) -> None:
    while True:
        try:
            build(test_id)
        except NotReady as e:
            log.warning("reports for %s not built: %s", test_id, e)
        except Exception:
            log.exception("building reports for %s failed", test_id)
        with _lock:
            if test_id in _rerun:     # something changed while building: build again
                _rerun.discard(test_id)
                continue
            _building.discard(test_id)
            return


def start(test_id: str) -> None:
    """Build in the background (or inline when BACKGROUND is off). A second call while a build
    is running makes it build once more at the end, with the newest data."""
    with _lock:
        if test_id in _building:
            _rerun.add(test_id)
            return
        _building.add(test_id)
    if BACKGROUND:
        threading.Thread(target=_run, args=(test_id,), name=f"reports-{test_id}", daemon=True).start()
    else:
        _run(test_id)


def status(test_id: str) -> dict:
    """state: waiting (problems listed) / building / ready / stale (needs a build) / failed.
    skipped: sheets not in the reports yet, and why (they don't stop the others)."""
    manifest = _manifest(test_id)
    out = {"manifest": manifest, "problems": [], "error": None,
           "skipped": split(test_id)[1] if not _blockers(test_id) else []}
    if test_id in _building:
        return {**out, "state": "building"}
    try:
        rows = export_rows(test_id)
    except NotReady as e:
        return {**out, "state": "waiting", "problems": e.problems}
    fp = _fingerprint(test_id, rows)
    if manifest and manifest.get("fingerprint") == fp:
        return {**out, "state": "ready"}
    try:
        err = json.loads(_error_file(test_id).read_text())
    except (OSError, ValueError):
        err = None
    if err and err.get("fingerprint") == fp:
        return {**out, "state": "failed", "error": err["error"]}
    return {**out, "state": "stale"}


def kick(test_id: str, force: bool = False) -> dict:
    """Start a build if the reports are out of date and can be built. Returns the status.
    A failed build is only retried with force (the Rebuild button) or once its inputs change."""
    st = status(test_id)
    if (st["state"] == "stale" and (AUTO or force)) or (st["state"] == "failed" and force):
        start(test_id)
        st = status(test_id)
    return st


def email_summary(test_id: str, student_id: str) -> dict | None:
    """The scores / strength / focus for this student's results email, from the current build."""
    try:
        return json.loads((_dir(test_id) / "summaries.json").read_text()).get(student_id)
    except (OSError, ValueError):
        return None


def ready_dir(test_id: str):
    """The folder of this mock's up-to-date reports, or Unavailable (a due build is started)."""
    st = kick(test_id)
    if st["state"] == "ready":
        return _dir(test_id)
    if st["state"] == "waiting":
        raise Unavailable("waiting", "No report can be built yet. Still to do: " + " ".join(st["problems"]))
    if st["state"] == "failed":
        raise Unavailable("failed", f"Building the reports failed: {st['error']}")
    raise Unavailable("building", "The reports for this mock are being built. This takes about a second "
                                  "per student.")


def current_pdf(test_id: str, student_id: str):
    """The student's up-to-date report, or Unavailable."""
    path = ready_dir(test_id) / f"{student_id}.pdf"
    if not path.exists():
        students = storage.load_students()
        name = students.get(student_id, {}).get("name", student_id)
        why = [s for s in split(test_id, students)[1] if s.startswith(f"{name}:")]
        raise Unavailable("waiting", f"This report isn't built yet. {why[0] if why else 'Press Rebuild reports.'}")
    return path
