"""MarkSense web app (FastAPI + server-rendered Jinja templates).

Run locally:   uvicorn app:app --reload --port 8000
On the server: systemd runs it on 127.0.0.1:8000 behind Caddy (HTTPS).

Logins are handled here (auth.py, /login): every page except /login, /static and
/healthz needs a signed-in user. Add logins with tools/set_password.py.
"""
import base64
import csv
import io
import json
import html
import re
import secrets
import logging
import shutil
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import urlencode, urlparse

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import auth
import charts
import guide
import corrections
import image_io
import mailer
import make_sheet
import marking
import writing_import
import online_import
import omr_reader
import parent_reports
import settings
import storage
from report_engine import rules

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("marksense")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_send_all_lock = threading.Lock()

app = FastAPI(title="MarkSense", docs_url=None, redoc_url=None, openapi_url=None)


# ---------------------------------------------------------------- cross-cutting
@app.middleware("http")
async def same_origin_posts(request: Request, call_next):
    """CSRF guard (with the SameSite session cookie): a POST must come from our own pages."""
    if request.method == "POST":
        origin = request.headers.get("origin") or request.headers.get("referer") or ""
        host = urlparse(origin).netloc
        allowed = {request.headers.get("host"), settings.PUBLIC_HOST} - {None, ""}
        if host not in allowed:
            log.warning("blocked cross-origin POST from %r to %s", origin, request.url.path)
            return HTMLResponse("Cross-site request refused", status_code=403)
    return await call_next(request)


@app.middleware("http")
async def service_mode(request: Request, call_next):
    """SERVICE_MODE (see settings.py). Visible to the client, never hidden; /healthz always works."""
    path = request.url.path
    if settings.SERVICE_MODE == "paused" and not (path == "/healthz" or path.startswith("/static/")):
        return templates.TemplateResponse(request, "paused.html", {}, status_code=503,
                                          headers={"Retry-After": "86400"})
    if settings.SERVICE_MODE == "readonly" and request.method == "POST":
        return templates.TemplateResponse(request, "readonly.html", {}, status_code=423)
    return await call_next(request)


PUBLIC_PATHS = ("/login", "/healthz")
PUBLIC_PREFIXES = ("/static/", "/r/")    # /r/<token>: a parent's private report link from the results email


@app.middleware("http")
async def require_login(request: Request, call_next):
    """Every page needs a signed-in user, except the login page, static files and /healthz."""
    path = request.url.path
    request.state.user = auth.session_user(request.cookies.get(auth.COOKIE))
    if request.state.user or path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return await call_next(request)
    if request.method == "GET":
        nxt = path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse("/login" + ("" if path == "/" else "?" + urlencode({"next": nxt})), 303)
    return HTMLResponse("Signed out. Please sign in again.", status_code=401)


def audit(request: Request | None, action: str, **details) -> None:
    """Append-only record of who did what (the signed-in user)."""
    user = _user(request)
    line = {"at": storage.now_iso(), "user": user, "action": action, **details}
    with open(settings.LOG_FILE, "a") as f:
        f.write(json.dumps(line) + "\n")
    log.info("audit %s", line)
app.mount("/static", StaticFiles(directory=settings.BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=settings.BASE_DIR / "templates")


def _record_service_mode() -> None:
    """Each switch of SERVICE_MODE goes into audit.log (switching = edit env + restart)."""
    marker = settings.DATA_DIR / "service_mode.txt"
    before = marker.read_text().strip() if marker.exists() else "active"
    if before != settings.SERVICE_MODE:
        audit(None, "service-mode", before=before, after=settings.SERVICE_MODE)
        log.warning("SERVICE_MODE is %s", settings.SERVICE_MODE)
    marker.write_text(settings.SERVICE_MODE)


_record_service_mode()


def static_url(name: str) -> str:
    """/static/<name>?v=<mtime>: the version changes whenever the file does,
    so phones can cache static files for a year and still get updates."""
    try:
        v = int((settings.BASE_DIR / "static" / name).stat().st_mtime)
    except OSError:
        v = 0
    return f"/static/{name}?v={v}"


templates.env.globals.update(settings=settings, static_url=static_url, rules=rules)


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if "v" in request.query_params
            else "public, max-age=3600")
    return response


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx)


def render_status(request: Request, name: str, status: int, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx, status_code=status)


def back(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# ---------------------------------------------------------------- status logic
# Uploaded (read by the machine) -> Verified (a person checked every answer) -> Approved -> Sent.
# Needs review = the machine found something a person must fix first. Nothing is sent automatically.
STATUSES = ["Needs review", "Uploaded", "Verified", "Approved", "Sent", "Retake photo"]
SENDABLE = ("Approved", "Sent")        # Sent = a resend
PREVIEWABLE = ("Verified", "Approved", "Sent")


def _user(request: Request | None) -> str:
    if request is None:
        return "system"
    return getattr(request.state, "user", None) or "unknown"


def _drop(r: dict, *stages: str) -> None:
    for st in stages:
        r.pop(f"{st}_at", None)
        r.pop(f"{st}_by", None)


def refresh_status(r: dict) -> None:
    """Recompute Needs review / Uploaded after any change to what was read from the sheet.
    It always clears Verified and Approved: changed answers need a fresh check."""
    if r["status"] in ("Retake photo", "Sent"):
        return
    _drop(r, "verified", "approved")
    students = storage.load_students()
    problems = marking.unresolved_flags(r)
    sid = r.get("student_id")
    if not sid or sid not in students:
        problems.append("student ID not on the list")
    elif any(o["upload_id"] != r["upload_id"] and o.get("student_id") == sid
             and o["status"] != "Retake photo" for o in storage.list_results(r["test_id"])):
        problems.append("another sheet for this student and test")
    r["problems"] = problems
    r["status"] = "Needs review" if problems else "Uploaded"


# ---------------------------------------------------------------- dashboard
def _current_test(keys: dict, results: list[dict]) -> str | None:
    """The mock staff are working on: the first with sheets not yet all sent, else the next by date."""
    if not keys:
        return None
    by_test: dict[str, list] = {}
    for r in results:
        by_test.setdefault(r["test_id"], []).append(r)
    for tid in keys:
        rs = [r for r in by_test.get(tid, []) if r["status"] != "Retake photo"]
        if rs and any(r["status"] != "Sent" for r in rs):
            return tid
    today = storage.now_iso()[:10]
    upcoming = [t for t, k in keys.items() if (k.get("date") or "") >= today]
    return upcoming[0] if upcoming else list(keys)[-1]


def _next_steps(test_id: str, results: list[dict]) -> dict:
    """What staff should do next for this mock, in plain words, each with the page to do it on."""
    rs = [r for r in results if r["test_id"] == test_id and r["status"] != "Retake photo"]
    n = {st: sum(r["status"] == st for r in rs) for st in STATUSES}
    no_writing = sum(marking.needs_writing(r) for r in rs if r["status"] != "Sent")
    ready = sum(r["status"] == "Verified" and not marking.needs_writing(r) for r in rs)
    retake = sum(r["status"] == "Retake photo" for r in results if r["test_id"] == test_id)
    steps = []
    def add(count, one, many, href, why):
        if count:
            steps.append({"count": count, "text": (one if count == 1 else many).format(n=count), "href": href, "why": why})
    add(retake, "1 photo needs taking again", "{n} photos need taking again", f"/scan?test={test_id}",
        "Sheet flat, good light, all four corner squares in view.")
    add(n["Needs review"], "1 sheet needs checking", "{n} sheets need checking", f"/scan?test={test_id}",
        "Some bubbles could not be read. Choose the right answer.")
    add(n["Uploaded"], "1 sheet to confirm", "{n} sheets to confirm", f"/scan?test={test_id}",
        "Compare with the photo, then press Save and mark verified.")
    add(no_writing, "1 Writing mark missing", "{n} Writing marks missing", f"/reports?test={test_id}",
        "Enter all five Writing marks on each sheet's check page.")
    add(ready, "1 report ready to approve", "{n} reports ready to approve", f"/reports?test={test_id}",
        "Open each report, read it, then press Approve.")
    add(n["Approved"], "1 approved report ready to email", "{n} approved reports ready to email",
        f"/reports?test={test_id}", "Press Email approved to send them to parents.")
    checked = n["Verified"] + n["Approved"] + n["Sent"]
    return {"steps": steps, "total": len(rs), "checked": checked, "approved": n["Approved"] + n["Sent"],
            "sent": n["Sent"], "students": len(storage.load_students())}


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    keys = storage.load_keys()
    results = storage.list_results()
    counts = {t: dict.fromkeys(STATUSES, 0) for t in keys}
    for r in results:
        counts.setdefault(r["test_id"], {}).setdefault(r["status"], 0)
        counts[r["test_id"]][r["status"]] += 1
    current = _current_test(keys, results)
    shown = [r for r in results if r.get("error") != "discarded by tutor"]   # discarded: out of the way
    return render(request, "dashboard.html", keys=keys, counts=counts, recent=shown[:15],
                  students=storage.load_students(), current=current,
                  todo=_next_steps(current, results) if current else None)


# ---------------------------------------------------------------- scanning
@app.get("/scan", response_class=HTMLResponse)
def scan_form(request: Request, test: str | None = None):
    keys = storage.load_keys()
    results = storage.list_results(test) if test else []
    hidden = sum(r.get("error") == "discarded by tutor" for r in results)
    results = [r for r in results if r.get("error") != "discarded by tutor"]
    return render(request, "scan.html", keys=keys, test=test, results=results, discarded=hidden,
                  students=storage.load_students())


@app.post("/scan")
def scan_upload(request: Request, test_id: str = Form(...),
                photos: list[UploadFile] = File(...)):
    # plain `def`: FastAPI runs it in a worker thread, so OpenCV work
    # never blocks other tutors' requests.
    if test_id not in storage.load_keys():
        raise HTTPException(400, "Unknown test")
    photos = [p for p in photos if p.filename]   # the camera or gallery box left empty
    if not photos:
        raise HTTPException(400, "Take or choose at least one photo first.")
    bad = []
    for photo in photos:  # check every file first: one wrong file refuses the batch, nothing is saved
        head = photo.file.read(16)
        photo.file.seek(0)
        if not image_io.allowed(photo.filename, head):
            bad.append(photo.filename or "(no name)")
    if bad:
        raise HTTPException(415, f"{image_io.ONLY} Not uploaded: {', '.join(bad)}. Nothing was saved.")
    up_dir = settings.UPLOAD_DIR / test_id
    up_dir.mkdir(parents=True, exist_ok=True)

    for photo in photos:
        upload_id = storage.new_upload_id()
        raw = up_dir / f"{upload_id}_raw{Path(photo.filename or '').suffix.lower()}"
        with raw.open("wb") as f:
            shutil.copyfileobj(photo.file, f)
        if raw.stat().st_size > MAX_UPLOAD_BYTES:
            raw.unlink()
            raise HTTPException(413, f"{photo.filename} is larger than 25 MB")

        r = {"upload_id": upload_id, "test_id": test_id, "created_at": storage.now_iso(),
             "original_name": photo.filename, "student_id": None, "questions": {},
             "overrides": {}, "status": "Retake photo", "error": None}
        try:
            jpg = image_io.normalise(raw, up_dir)
            jpg = jpg.rename(up_dir / f"{upload_id}.jpg")
            r["photo"] = str(jpg.relative_to(settings.DATA_DIR))
            read = omr_reader.read_sheet(jpg, settings.DEBUG_DIR)
            r.update(student_id=read.student_id, id_flagged=read.id_flagged,
                     questions={k: vars(v) for k, v in read.questions.items()},
                     debug=str(Path(read.debug_image).relative_to(settings.DATA_DIR)),
                     status=read.status)
            refresh_status(r)
        except (omr_reader.SheetNotFound, ValueError, OSError) as e:
            r["error"] = str(e)
        except Exception as e:  # one bad photo must never break the batch
            log.exception("reader crashed on %s", raw)
            r["error"] = f"unexpected error: {e.__class__.__name__}"
        storage.save_result(r)
        audit(request, "upload", test=test_id, upload=upload_id, status=r["status"],
              student=r.get("student_id"))
    return back(f"/scan?test={test_id}")


# ---------------------------------------------------------------- review
def _answer_grid(r: dict) -> list[dict]:
    """Every question, per section, with what the reader saw and the current answer."""
    out = []
    for sec in settings.SECTIONS:
        cells = []
        for q in range(1, settings.QUESTIONS_PER_SECTION + 1):
            qid = f"{sec['code']}{q}"
            v = r["questions"].get(qid)
            if v is None:
                continue
            if qid in r.get("overrides", {}):
                cur, state = r["overrides"][qid] or "blank", "changed"
            elif v["flagged"]:
                cur = ""
                state = {"multiple": "multiple", "ambiguous": "unclear"}.get(v["reason"], "unclear")
            elif v["answer"] == settings.MULTIPLE_MARK:
                cur, state = settings.MULTIPLE_MARK, "multiple"   # two answers: counted wrong
            else:
                cur, state = v["answer"] or "blank", ("blank" if v["answer"] is None else "ok")
            cells.append({"qid": qid, "q": q, "cur": cur, "state": state, "reason": v["reason"],
                          "fills": v.get("fills", {})})
        out.append({"label": sec["label"], "code": sec["code"], "cells": cells})
    return out


def _parse_mark(raw, top: float, label: str) -> tuple[float | None, str | None]:
    """'' -> not entered. Otherwise 0..top, in steps of 0.5."""
    raw = (raw or "").strip()
    if not raw:
        return None, None
    try:
        val = float(raw)
    except ValueError:
        return None, f"{label}: type a number."
    if not 0 <= val <= top or (val * 2) != int(val * 2):
        return None, f"{label}: the mark must be between 0 and {top:g} (halves allowed)."
    return val, None


def _parse_writing(raw) -> tuple[float | None, str | None]:
    """The single Writing mark (only when no rubric is set up)."""
    if not settings.WRITING:
        return None, None
    return _parse_mark(raw, settings.WRITING["marks"], "Writing mark")


def _writing_form(form) -> tuple[dict | None, str | None]:
    """The Writing part of a form: the criterion marks plus strength and next improvement.
    None when the form has no Writing fields (leave everything as it is)."""
    rubric = marking.writing_rubric()
    if not settings.WRITING:
        return None, None
    if not rubric:
        if "writing" not in form:
            return None, None
        val, err = _parse_writing(form.get("writing"))
        return ({"writing": val}, None) if not err else (None, err)
    if not any(f"w_{c['key']}" in form for c in rubric):
        return None, None
    marks, errors = {}, []
    for c in rubric:
        val, err = _parse_mark(form.get(f"w_{c['key']}"), c["max"], c["label"])
        if err:
            errors.append(err)
        elif val is not None:
            marks[c["key"]] = val
    if errors:
        return None, " ".join(errors)
    clip = lambda t: " ".join((t or "").split())[:300]   # noqa: E731 - one line of plain text
    return {"rubric": marks, "strength": clip(form.get("w_strength")), "next": clip(form.get("w_next"))}, None


def _set_writing(r: dict, new: dict, request: Request) -> bool:
    """Store the Writing marks (and comments). A change after approval needs approving again. True if changed."""
    if "writing" in new:                            # no rubric: one mark
        if marking.writing_mark(r) == new["writing"]:
            return False
        r["writing"] = new["writing"]
    else:
        before = (marking.writing_criteria(r), r.get("writing_strength", ""), r.get("writing_next", ""))
        if before == (new["rubric"], new["strength"], new["next"]):
            return False
        r["writing_rubric"], r["writing_strength"], r["writing_next"] = new["rubric"], new["strength"], new["next"]
        r["writing"] = marking.writing_mark(r)      # the total once every criterion is in
    if r["status"] == "Approved":
        r["status"] = "Verified"
        _drop(r, "approved")
    audit(request, "writing", test=r["test_id"], upload=r["upload_id"], student=r.get("student_id"),
          mark=marking.writing_mark(r), criteria=marking.writing_criteria(r))
    return True


@app.get("/review/{test_id}/{upload_id}", response_class=HTMLResponse)
def review(request: Request, test_id: str, upload_id: str, error: str | None = None):
    r = storage.load_result(test_id, upload_id)
    grid = _answer_grid(r)
    counts = {st: sum(c["state"] == st for g in grid for c in g["cells"])
              for st in ("ok", "blank", "multiple", "unclear", "changed")}
    return render(request, "review.html", r=r, grid=grid, counts=counts, error=error,
                  writing=marking.writing_mark(r), rubric=marking.writing_rubric(),
                  criteria=marking.writing_criteria(r), students=storage.load_students(),
                  imported=writing_import.for_result(r))


@app.post("/review/{test_id}/{upload_id}")
async def review_save(request: Request, test_id: str, upload_id: str):
    form = await request.form()
    r = storage.load_result(test_id, upload_id)
    if r["status"] == "Sent":
        raise HTTPException(409, "Already sent - corrections after sending need a resend")
    before = (r.get("student_id"), dict(r.get("overrides", {})))
    if sid := (form.get("student_id") or "").strip():
        r["student_id"] = sid
    for qid, v in r["questions"].items():
        val = form.get(f"q_{qid}")
        if val is None or val == "":          # not shown, or a flagged question left undecided
            continue
        new = None if val == "blank" else val
        if new is not None and new not in settings.OPTIONS and new != settings.MULTIPLE_MARK:
            continue
        if not v["flagged"] and new == v["answer"]:
            r["overrides"].pop(qid, None)     # back to what the reader saw
        else:
            r["overrides"][qid] = new
    writing, w_err = _writing_form(form)
    if (r.get("student_id"), r.get("overrides", {})) != before or r["status"] == "Retake photo":
        refresh_status(r)                     # answers changed: any earlier check is void
    if writing is not None and not w_err:     # fields absent = leave the marks alone
        _set_writing(r, writing, request)
    verify = form.get("action") == "verify"
    if verify:
        refresh_status(r)
        if r["status"] == "Uploaded":
            r["status"], r["verified_at"], r["verified_by"] = "Verified", storage.now_iso(), _user(request)
    storage.save_result(r)
    audit(request, "verify" if verify else "review", test=test_id, upload=upload_id,
          student=r.get("student_id"), overrides=r["overrides"], status=r["status"])
    parent_reports.kick(test_id)   # builds only once every sheet of the mock is checked
    if w_err:
        from urllib.parse import quote_plus
        return back(f"/review/{test_id}/{upload_id}?error=" + quote_plus(w_err) + "#writing")
    if verify and r["status"] != "Verified":
        return back(f"/review/{test_id}/{upload_id}?error=Not+verified:+fix+the+items+listed+first.")
    return back(f"/scan?test={test_id}")


@app.post("/results/{test_id}/{upload_id}/writing")
async def result_writing(request: Request, test_id: str, upload_id: str):
    """Quick Writing entry from the Reports page."""
    form = await request.form()
    r = storage.load_result(test_id, upload_id)
    if r["status"] == "Sent":
        raise HTTPException(409, "Already sent")
    val, err = _writing_form(form)
    if err:
        raise HTTPException(400, err)
    if val is not None and _set_writing(r, val, request):
        storage.save_result(r)
        parent_reports.kick(test_id)
    return back(f"/reports?test={test_id}")


@app.post("/review/{test_id}/{upload_id}/discard")
def review_discard(request: Request, test_id: str, upload_id: str, next: str = Form("")):
    """Retakes and duplicates: keep the file for the record, take it out of play.
    next: the page to go back to (the dashboard or Scan list discard straight from the row)."""
    r = storage.load_result(test_id, upload_id)
    if r["status"] == "Sent":
        raise HTTPException(409, "Cannot discard a sent report")
    r["status"] = "Retake photo"
    r["error"] = "discarded by tutor"
    storage.save_result(r)
    audit(request, "discard", test=test_id, upload=upload_id)
    if next.startswith("/") and not next.startswith("//"):
        return back(next)
    return back(f"/scan?test={test_id}")


@app.post("/discard-many")
def discard_many(request: Request, ids: list[str] = Form([]), next: str = Form("")):
    """Bulk discard: ticked rows on the home page or Scan list. Approved and Sent sheets are skipped."""
    done = 0
    for item in ids:
        test_id, _, upload_id = item.partition("/")
        try:
            r = storage.load_result(test_id, upload_id)
        except (FileNotFoundError, ValueError, KeyError, OSError):
            continue
        if r["status"] in ("Sent", "Approved") or r.get("error") == "discarded by tutor":
            continue
        r["status"] = "Retake photo"
        r["error"] = "discarded by tutor"
        storage.save_result(r)
        audit(request, "discard", test=test_id, upload=upload_id)
        done += 1
    return back(next if next.startswith("/") and not next.startswith("//") else "/")


# ---------------------------------------------------------------- students
@app.get("/students", response_class=HTMLResponse)
def students(request: Request):
    online = {}   # student -> the mocks they sat online (Testmoz)
    keys = storage.load_keys()
    for r in storage.list_results():
        if r.get("online") and r["status"] != "Retake photo" and r.get("student_id"):
            online.setdefault(r["student_id"], []).append(keys.get(r["test_id"], {}).get("title", r["test_id"]))
    return render(request, "students.html", students=storage.load_students(), online=online)


EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def _safe_next(url: str | None) -> str | None:
    """Only same-site paths, so ?next= can't send a tutor to another website."""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return None


def _clean_student(form, students: dict, student_id: str | None) -> tuple[dict, dict]:
    """Form -> (student record, {field: error}). student_id is set when editing."""
    def text(name: str, limit: int) -> str:
        return " ".join((form.get(name) or "").split())[:limit]  # trim, collapse spaces/newlines

    s = {"student_id": student_id or text("student_id", 40), "name": text("name", 80),
         "parent_email": text("parent_email", 120).lower(), "batch": text("batch", 40),
         "parent_email_2": text("parent_email_2", 120).lower(), "parent_name": text("parent_name", 60),
         "opt_out": "yes" if form.get("opt_out") else "", "year": _year(form.get("year"))}
    errors = {}
    if not student_id:
        if not re.fullmatch(rf"\d{{{settings.ID_DIGITS}}}", s["student_id"]):
            errors["student_id"] = f"Use exactly {settings.ID_DIGITS} digits: the number the student bubbles on the sheet."
        elif s["student_id"] in students:
            errors["student_id"] = f"{s['student_id']} already belongs to {students[s['student_id']]['name']}."
    if not s["name"]:
        errors["name"] = "Enter the student's name."
    if not s["year"]:
        errors["year"] = f"Choose {', '.join(settings.YEAR_LEVELS[:-1])} or {settings.YEAR_LEVELS[-1]}: it is printed on the report."
    if not EMAIL_RE.match(s["parent_email"]):
        errors["parent_email"] = "Enter one valid email address, e.g. parent@gmail.com."
    if s["parent_email_2"] and not EMAIL_RE.match(s["parent_email_2"]):
        errors["parent_email_2"] = "Enter one valid email address, or leave this empty."
    elif s["parent_email_2"] and s["parent_email_2"] == s["parent_email"]:
        errors["parent_email_2"] = "This is the same as the first email."
    for f in ("name", "batch"):  # stops formulas running if the CSV is opened in Excel
        if s[f][:1] in ("=", "+", "-", "@"):
            errors[f] = "Can't start with = + - or @."
    return s, errors


def _year(raw) -> str:
    """"Year 5", "year5", "Y5" or "5" -> "Year 5". Anything else -> "" (an error)."""
    digits = "".join(c for c in (raw or "") if c.isdigit())
    year = f"Year {int(digits)}" if digits else ""
    return year if year in settings.YEAR_LEVELS else ""


def _batches(students: dict) -> list[str]:
    return sorted({s["batch"] for s in students.values() if s.get("batch")})


@app.get("/students/new", response_class=HTMLResponse)
def student_new(request: Request, id: str | None = None, next: str | None = None):
    students = storage.load_students()
    sid = id if id and re.fullmatch(rf"\d{{{settings.ID_DIGITS}}}", id) and id not in students else storage.next_student_id(students)
    return render(request, "student_form.html", s={"student_id": sid}, errors={}, creating=True,
                  batches=_batches(students), next=_safe_next(next))


@app.post("/students/new")
async def student_create(request: Request):
    form = await request.form()
    with storage.students_lock:
        students = storage.load_students()
        s, errors = _clean_student(form, students, None)
        if not errors:
            students[s["student_id"]] = s
            storage.save_students(students)
    nxt = _safe_next(form.get("next"))
    if errors:
        return render_status(request, "student_form.html", 400, s=s, errors=errors, creating=True,
                             batches=_batches(students), next=nxt)
    audit(request, "student-add", student=s["student_id"])
    return back(nxt or f"/students/{s['student_id']}?saved=1")


@app.get("/students/{student_id}/edit", response_class=HTMLResponse)
def student_edit(request: Request, student_id: str):
    students = storage.load_students()
    if student_id not in students:
        raise HTTPException(404)
    return render(request, "student_form.html", s=students[student_id], errors={}, creating=False,
                  batches=_batches(students), next=None)


@app.post("/students/{student_id}/edit")
async def student_update(request: Request, student_id: str):
    form = await request.form()
    with storage.students_lock:
        students = storage.load_students()
        if student_id not in students:
            raise HTTPException(404)
        s, errors = _clean_student(form, students, student_id)
        if not errors:
            students[student_id] = s
            storage.save_students(students)
    if errors:
        return render_status(request, "student_form.html", 400, s=s, errors=errors, creating=False,
                             batches=_batches(students), next=None)
    audit(request, "student-edit", student=student_id)
    return back(f"/students/{student_id}?saved=1")


@app.post("/students/{student_id}/delete")
def student_delete(request: Request, student_id: str):
    """Takes the student off the list. Their marked sheets stay on disk for the record."""
    with storage.students_lock:
        students = storage.load_students()
        s = students.pop(student_id, None)
        if s is None:
            raise HTTPException(404)
        storage.save_students(students)
    audit(request, "student-remove", student=student_id)
    return back(f"/students?removed={student_id}")


IMPORT_COLUMNS = ["student_id", "name", "year", "parent_name", "parent_email", "parent_email_2", "batch", "opt_out"]


@app.get("/students/import", response_class=HTMLResponse)
def student_import_form(request: Request):
    return render(request, "student_import.html", errors=[], done=None, columns=IMPORT_COLUMNS)


@app.post("/students/import")
def student_import(request: Request, file: UploadFile = File(...)):
    """CSV -> add new students / update existing ones. All rows must be valid or nothing changes."""
    raw = file.file.read(2 * 1024 * 1024 + 1)
    errors: list[str] = []
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text, errors = "", ["Save the file as 'CSV UTF-8' and try again."]
    if len(raw) > 2 * 1024 * 1024:
        errors = ["File is larger than 2 MB."]
    rows = list(csv.DictReader(io.StringIO(text))) if not errors else []
    header = [h.strip().lower() for h in (rows[0].keys() if rows else [])]
    if not errors and not {"name", "year", "parent_email"} <= set(header):
        errors = ["The first row must be the column names, including name, year and parent_email."]
    added = updated = 0
    with storage.students_lock:
        students = storage.load_students()
        staged = dict(students)
        seen = set()
        for n, row in enumerate(rows if not errors else [], start=2):
            row = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
            if not any(v.strip() for v in row.values()):
                continue  # blank line
            sid = row.get("student_id", "").strip() or storage.next_student_id(staged)
            row["student_id"] = sid
            if row.get("opt_out", "").strip().lower() in ("", "no", "n", "false", "0"):
                row.pop("opt_out", None)
            existing = sid in students
            s, errs = _clean_student(row, {k: v for k, v in staged.items() if k != sid}, None)
            if sid in seen:
                errs["student_id"] = f"{sid} appears twice in the file."
            for field, msg in errs.items():
                errors.append(f"Row {n} ({row.get('name', '').strip() or sid}): {msg}")
            if not errs:
                staged[sid] = s
                seen.add(sid)
                added += not existing
                updated += existing
        if rows and not errors:
            storage.save_students(staged)
    if errors or not rows:
        return render_status(request, "student_import.html", 400, columns=IMPORT_COLUMNS, done=None,
                             errors=errors or ["The file has no student rows."])
    audit(request, "student-import", added=added, updated=updated)
    return render(request, "student_import.html", errors=[], columns=IMPORT_COLUMNS,
                  done={"added": added, "updated": updated})


@app.get("/students/{student_id}", response_class=HTMLResponse)
def student_profile(request: Request, student_id: str):
    s = storage.load_students().get(student_id)
    if not s:
        raise HTTPException(404)
    results = [r for r in storage.results_for_student(student_id) if r["status"] != "Retake photo"]
    unsent = sum(r["status"] not in ("Sent",) for r in results)
    prog = marking.progress(student_id)
    sat = [p for p in prog if p["total"] is not None]
    series = [(sec["label"], sec["marks"], [p["sections"].get(sec["code"]) for p in prog])
              for sec in settings.SECTIONS]
    if settings.WRITING:
        series.append((settings.WRITING["label"], settings.WRITING["marks"], [p["writing"] for p in prog]))
    section_charts = [{"label": label, "marks": top, "latest": next((v for v in reversed(vals) if v is not None), None),
                       "svg": charts.line_chart([(p["title"], v) for p, v in zip(prog, vals)], top)}
                      for label, top, vals in series] if len(sat) >= 1 else []
    return render(request, "student.html", s=s, progress=prog, n_results=len(results), n_unsent=unsent,
                  max_total=settings.max_total(), section_charts=section_charts,
                  total_chart=charts.line_chart([(p["title"], p["total"]) for p in prog], settings.max_total()),
                  recurring=marking.recurring_weaknesses(prog), skills=marking.skill_summary(prog))


# ---------------------------------------------------------------- insights
@app.get("/insights", response_class=HTMLResponse)
def insights(request: Request, test: str | None = None):
    """The whole class on one mock: averages, bands, weakest skills and hardest questions.
    Only sheets a person has checked, with every Writing mark in, count."""
    keys = storage.load_keys()
    if test not in keys:
        test = _current_test(keys, storage.list_results()) if keys else None
    data = None
    if test:
        key = keys[test]
        students = storage.load_students()
        rs = [r for r in parent_reports.sheets(test)
              if r["status"] in marking.CHECKED and not marking.needs_writing(r) and not marking.unresolved_flags(r)]
        rows = []
        for r in rs:
            sc = marking.score(r, key)
            rows.append({"r": r, "sc": sc, "name": students.get(r.get("student_id"), {}).get("name") or r.get("student_id")})
        if rows:
            n = len(rows)
            totals = [x["sc"]["total"] for x in rows]
            sections = [{"label": sec["label"], "marks": sec["marks"],
                         "avg": sum(x["sc"]["sections"][sec["code"]]["scaled"] or 0 for x in rows) / n}
                        for sec in settings.SECTIONS]
            if settings.WRITING:
                sections.append({"label": settings.WRITING["label"], "marks": settings.WRITING["marks"],
                                 "avg": sum(x["sc"]["writing"]["mark"] for x in rows) / n})
            bands = [{"name": name, "n": sum(settings.band_for(t)[0] == name for t in totals)}
                     for _, name, _ in settings.BANDS]
            skill = {}
            for x in rows:
                for sk in x["sc"]["skills"]:
                    a = skill.setdefault(sk["skill"], [0, 0])
                    a[0] += sk["correct"]
                    a[1] += sk["total"]
            per_q = {}
            section_of = {}
            for sec in settings.SECTIONS:
                for item in key["sections"].get(sec["code"]) or []:
                    section_of[item["skill"]] = sec["label"]
                    per_q[(sec["code"], item["q"])] = {"section": sec["label"], "q": item["q"], "skill": item["skill"],
                                                       "answer": item["answer"], "right": 0, "picked": {}}
            for x in rows:
                ans = marking.final_answers(x["r"])
                for (code, q), d in per_q.items():
                    given = ans.get(f"{code}{q}")
                    d["right"] += given == d["answer"]
                    if given != d["answer"]:
                        d["picked"][given or "blank"] = d["picked"].get(given or "blank", 0) + 1
            hardest = sorted(per_q.values(), key=lambda d: (d["right"], d["section"], d["q"]))[:6]
            for d in hardest:
                d["common"] = max(d["picked"], key=d["picked"].get) if d["picked"] else None
            skills = sorted(({"skill": k, "section": section_of.get(k, ""), "correct": c, "total": t,
                              "pct": round(100 * c / t) if t else 0} for k, (c, t) in skill.items()),
                            key=lambda d: (d["pct"], d["skill"]))
            ranked = sorted(rows, key=lambda x: -x["sc"]["total"])
            data = {"n": n, "avg": sum(totals) / n, "high": max(totals), "low": min(totals), "bands": bands,
                    "sections": sections, "skills": skills, "hardest": hardest,
                    "ranked": [{"name": x["name"], "student_id": x["r"].get("student_id"), "total": x["sc"]["total"],
                                "band": settings.band_for(x["sc"]["total"])[0]} for x in ranked],
                    "waiting": len(parent_reports.sheets(test)) - n}
    return render(request, "insights.html", keys=keys, test=test, data=data, min_q=rules.MIN_Q)


# ---------------------------------------------------------------- reports
@app.get("/reports", response_class=HTMLResponse)
def reports(request: Request, test: str | None = None):
    keys = storage.load_keys()
    results = storage.list_results(test) if test else []
    rows = [r for r in results if r["status"] in PREVIEWABLE]
    order = {s: i for i, s in enumerate(STATUSES)}
    rows.sort(key=lambda r: (order[r["status"]], r.get("student_id") or ""))
    for r in rows:
        r["writing_mark"] = marking.writing_mark(r)
        r["writing_report"] = bool(writing_import.for_result(r))
    n = {st: sum(r["status"] == st for r in rows) for st in PREVIEWABLE}
    n["approvable"] = sum(r["status"] == "Verified" and not marking.needs_writing(r) for r in rows)
    n["to_verify"] = sum(r["status"] in ("Needs review", "Uploaded") for r in results)
    build = parent_reports.kick(test) if test in keys else None
    return render(request, "reports.html", keys=keys, test=test, rows=rows, n=n, build=build,
                  students=storage.load_students(), mail_ok=settings.mail_configured(),
                  n_writing=len(writing_import.all_for(test)) if test in keys else 0)


UNAVAILABLE_STATUS = {"waiting": 409, "building": 503, "failed": 500}


def _report_pdf(r: dict) -> Path:
    """The student's parent report from the latest build (never a stale one)."""
    if marking.needs_writing(r):
        raise HTTPException(409, "Enter the Writing mark first: a report is never built without it.")
    try:
        return parent_reports.current_pdf(r["test_id"], r["student_id"])
    except parent_reports.Unavailable as e:
        raise HTTPException(UNAVAILABLE_STATUS[e.state], e.message)


@app.post("/reports/{test_id}/build")
def report_build(request: Request, test_id: str):
    """Rebuild every report of the mock now (also retries a failed build)."""
    if test_id not in storage.load_keys():
        raise HTTPException(404)
    st = parent_reports.kick(test_id, force=True)
    audit(request, "build-reports", test=test_id, state=st["state"])
    return back(f"/reports?test={test_id}")


# ---------------------------------------------------------------- online results (Testmoz)
def _online_page(request: Request, test_id: str, status: int = 200, **ctx) -> HTMLResponse:
    key = storage.load_keys().get(test_id)
    if not key:
        raise HTTPException(404)
    online = [r for r in storage.list_results(test_id)
              if r.get("online") and r["status"] != "Retake photo"]
    ctx.setdefault("rows", None)
    return render_status(request, "online_upload.html", status, test=test_id, key=key,
                         students=storage.load_students(), subjects=online_import.sections(),
                         years=settings.YEAR_LEVELS, online=online, **ctx)


@app.get("/reports/{test_id}/online", response_class=HTMLResponse)
def online_results(request: Request, test_id: str):
    return _online_page(request, test_id)


@app.post("/reports/{test_id}/online", response_class=HTMLResponse)
def online_upload(request: Request, test_id: str, subject: str = Form(""), file: UploadFile = File(...)):
    """Read one Testmoz file for the subject the tutor chose, and show the check table. Nothing is saved yet."""
    keys = storage.load_keys()
    if test_id not in keys:
        raise HTTPException(404)
    key, subjects = keys[test_id], online_import.sections()
    if subject not in subjects:
        return _online_page(request, test_id, 400, error="Choose which subject this file is.")
    raw = file.file.read(online_import.MAX_FILE_BYTES + 1)
    try:
        rows = online_import.parse(raw)
    except ValueError as e:
        return _online_page(request, test_id, 400, error=f"{file.filename}: {e}.")
    checks = [online_import.check(r, key, subject) for r in rows]
    if not all(c["ok"] for c in checks):
        fits = online_import.best_subject(rows, key)
        bad = [f"{r['name']} ({c['right']}/{c['of']} on our key, Testmoz gave {r['earned']:g}/{r['possible']:g})"
               for r, c in zip(rows, checks) if not c["ok"]]
        hint = (f" It does fit {subjects[fits]}: did you mean that subject?" if fits else
                f" The questions in this Testmoz test are probably in a different order from the {key['title']} "
                f"{subjects[subject]} paper, or it is a different paper. Send the Testmoz answer key so the order "
                "can be set up.")
        return _online_page(request, test_id, 400,
                            error=f"Nothing saved: {file.filename} does not match the {key['title']} "
                                  f"{subjects[subject]} answer key for {', '.join(bad)}.{hint}")
    students = storage.load_students()
    out = []
    for i, (r, c) in enumerate(zip(rows, checks)):
        sid = online_import.match_student(r["name"], students)
        notes = [] if sid else ["No student on the list matches this name: choose one, or add them."]
        if sid and (sheet := online_import.existing_sheet(test_id, sid)):
            if sheet["status"] == "Sent":
                notes.append("This student's report was already emailed: it can't change here.")
            elif sheet.get("source") != "online" and (n := online_import.section_answered(sheet, subject)) >= 5:
                notes.append(f"Their scanned sheet already has {n} {subjects[subject]} answers: saving replaces them.")
                sid = None   # a double attempt: the tutor must choose on purpose
            elif subject in (sheet.get("online") or {}):
                notes.append("Replaces the online answers saved earlier.")
        out.append({**r, **c, "i": i, "student_id": sid, "notes": notes})
    token = online_import.stage(test_id, file.filename or "results.csv", raw, subject, out)
    audit(request, "online-upload", test=test_id, subject=subject, rows=len(out))
    return _online_page(request, test_id, rows=out, token=token, code=subject, file=file.filename)


@app.post("/reports/{test_id}/online/save")
async def online_save(request: Request, test_id: str):
    form = await request.form()
    token = form.get("token") or ""
    found = online_import.pending(test_id, token)
    if not found:
        return _online_page(request, test_id, 400, error="That upload has expired. Upload the file again.")
    data, d = found
    code, rows = data["code"], data["rows"]
    label = online_import.sections()[code]
    students = storage.load_students()
    picks, errors, new = {}, [], {}
    for row in rows:
        sid = (form.get(f"student_{row['i']}") or "").strip()
        if not sid:
            continue
        if sid == "new":
            year = form.get(f"year_{row['i']}") or ""
            email = (form.get(f"email_{row['i']}") or "").strip()
            if year not in settings.YEAR_LEVELS:
                errors.append(f"{row['name']}: choose a Year for the new student.")
                continue
            if email and not EMAIL_RE.match(email):
                errors.append(f"{row['name']}: {email} is not an email address.")
                continue
            new[row["i"]] = {"name": row["name"].title() if row["name"].isupper() else row["name"],
                             "year": year, "parent_email": email}
            picks[f"new{row['i']}"] = row["i"]
            continue
        if sid not in students:
            errors.append(f"{row['name']}: {sid} is not on the student list.")
        elif sid in picks:
            errors.append(f"{students[sid]['name']} is chosen for two rows ({rows[picks[sid]]['name']} and {row['name']}).")
        elif (s := online_import.existing_sheet(test_id, sid)) and s["status"] == "Sent":
            errors.append(f"{students[sid]['name']}: the report was already emailed, so it can't change here.")
        else:
            picks[sid] = row["i"]
    if errors:
        for row in rows:
            row["student_id"] = form.get(f"student_{row['i']}") or None
        return _online_page(request, test_id, 400, rows=rows, token=token, code=code, file=data["file"], errors=errors)
    if new:   # add the new students first, with the next free IDs
        for i, info in new.items():
            sid = storage.next_student_id(students)
            students[sid] = {**dict.fromkeys(storage.STUDENT_FIELDS, ""), "student_id": sid, **info}
            picks[sid] = picks.pop(f"new{i}")
            audit(request, "student-add", student=sid, via="online-results")
        storage.save_students(students)
    kept = online_import.keep_original(test_id, code, data["file"], (d / "file.csv").read_bytes())
    for sid, i in picks.items():
        row = rows[i]
        r = online_import.existing_sheet(test_id, sid) or online_import.blank_result(test_id, sid)
        was = r["status"]
        online_import.put(r, code, row["answers"], {
            "file": data["file"], "saved_as": kept, "name_in_file": row["name"], "right": row["right"],
            "of": row["of"], "testmoz": f"{row['earned']:g}/{row['possible']:g}", "at": storage.now_iso(),
            "by": _user(request)})
        if r.get("source") == "online":
            refresh_status(r)
            if r["status"] == "Uploaded" and not online_import.missing_sections(r):
                # every subject straight from Testmoz: nothing was read from a photo, nothing to check
                r["status"], r["verified_at"], r["verified_by"] = "Verified", storage.now_iso(), "Testmoz import"
        elif was in ("Verified", "Approved"):
            r["status"] = "Verified"      # the section came from Testmoz exactly; an approval must be given again
            _drop(r, "approved")
        else:
            refresh_status(r)
        storage.save_result(r)
        audit(request, "online-result", test=test_id, student=sid, subject=code, right=row["right"],
              upload=r["upload_id"], status=r["status"])
    online_import.drop_pending(test_id, token)
    parent_reports.kick(test_id)
    return back(f"/reports/{test_id}/online?saved={len(picks)}&subject={code}")


# ---------------------------------------------------------------- imported Writing reports
def _writing_changed(request: Request, test_id: str, student_id: str) -> list[str]:
    """After a Writing report is saved or removed: an approved sheet needs approving again.
    Returns the problems (a sheet already Sent can't change without a resend)."""
    out = []
    for r in storage.list_results(test_id):
        if r.get("student_id") != student_id:
            continue
        if r["status"] == "Approved":
            r["status"] = "Verified"
            _drop(r, "approved")
            storage.save_result(r)
    return out


def _sent(test_id: str, student_id: str) -> bool:
    return any(r.get("student_id") == student_id and r["status"] == "Sent" for r in storage.list_results(test_id))


def _writing_page(request: Request, test_id: str, status: int = 200, **ctx) -> HTMLResponse:
    key = storage.load_keys().get(test_id)
    if not key:
        raise HTTPException(404)
    students = storage.load_students()
    sheets = {r.get("student_id"): r for r in storage.list_results(test_id) if r.get("student_id")}
    have = writing_import.all_for(test_id)
    ctx.setdefault("rows", None)
    return render_status(request, "writing_upload.html", status, test=test_id, key=key, students=students,
                         sheets=sheets, have=have, max_mb=writing_import.MAX_FILE_BYTES // 2**20, **ctx)


@app.get("/reports/{test_id}/writing", response_class=HTMLResponse)
def writing_reports(request: Request, test_id: str):
    return _writing_page(request, test_id)


@app.post("/reports/{test_id}/writing", response_class=HTMLResponse)
def writing_upload(request: Request, test_id: str, files: list[UploadFile] = File(...)):
    """Read every uploaded report and show what was found. Nothing is saved until Save."""
    if test_id not in storage.load_keys():
        raise HTTPException(404)
    got = []
    for f in files[:80]:
        if not f.filename:
            continue
        got.append((f.filename, f.file.read(writing_import.MAX_FILE_BYTES + 1)))
    if not got:
        return _writing_page(request, test_id, 400, error="Choose one or more Word (.docx) or PDF files.")
    students = storage.load_students()
    prefer = {r.get("student_id") for r in storage.list_results(test_id)}
    token, rows = writing_import.stage(test_id, got, students, prefer)
    taken = {}
    for row in rows:   # two files for one student: the tutor must choose
        if row["student_id"]:
            taken.setdefault(row["student_id"], []).append(row["i"])
    for row in rows:
        if row["student_id"] and len(taken[row["student_id"]]) > 1:
            row["how"] = "two files matched this student: choose"
            row["clash"] = True
    audit(request, "writing-upload", test=test_id, files=len(rows))
    return _writing_page(request, test_id, rows=rows, token=token, prefer=prefer)


@app.post("/reports/{test_id}/writing/save")
async def writing_save(request: Request, test_id: str):
    form = await request.form()
    token = form.get("token") or ""
    found = writing_import.pending(test_id, token)
    if not found:
        return _writing_page(request, test_id, 400, error="That upload has expired. Upload the files again.")
    rows, d = found
    students = storage.load_students()
    picks, errors = {}, []
    for row in rows:
        sid = (form.get(f"student_{row['i']}") or "").strip()
        if not sid or row["error"] or not row["rep"]:
            continue
        if sid not in students:
            errors.append(f"{row['file']}: {sid} is not on the student list.")
        elif sid in picks:
            errors.append(f"{students[sid]['name']} is chosen for two files ({rows[picks[sid]]['file']} and {row['file']}).")
        elif _sent(test_id, sid):
            errors.append(f"{students[sid]['name']}: the report was already emailed, so its Writing can't change here.")
        else:
            picks[sid] = row["i"]
    if errors:
        for row in rows:
            row["student_id"] = form.get(f"student_{row['i']}") or None
        return _writing_page(request, test_id, 400, rows=rows, token=token, errors=errors,
                             prefer={r.get("student_id") for r in storage.list_results(test_id)})
    for sid, i in picks.items():
        row = rows[i]
        writing_import.save(test_id, sid, row["rep"], row["file"], (d / f"{i}.bin").read_bytes())
        _writing_changed(request, test_id, sid)
        audit(request, "writing-report", test=test_id, student=sid, file=row["file"], score=row["rep"]["score"])
    writing_import.drop_pending(test_id, token)
    parent_reports.kick(test_id)
    return back(f"/reports/{test_id}/writing?saved={len(picks)}")


@app.post("/reports/{test_id}/writing/{student_id}/remove")
def writing_remove(request: Request, test_id: str, student_id: str):
    if _sent(test_id, student_id):
        raise HTTPException(409, "Already emailed")
    try:
        if writing_import.remove(test_id, student_id):
            _writing_changed(request, test_id, student_id)
            audit(request, "writing-report-remove", test=test_id, student=student_id)
            parent_reports.kick(test_id)
    except ValueError:
        raise HTTPException(404)
    nxt = request.query_params.get("next") or ""
    return back(nxt if nxt.startswith("/review/") else f"/reports/{test_id}/writing?removed=1")


@app.get("/reports/{test_id}/writing/{student_id}/original")
def writing_original(test_id: str, student_id: str):
    try:
        p = writing_import.original(test_id, student_id)
    except ValueError:
        raise HTTPException(404)
    if not p:
        raise HTTPException(404)
    rep = writing_import.load(test_id, student_id) or {}
    name = re.sub(r'[^\w .()-]', "_", rep.get("source_file") or p.name)
    return FileResponse(p, filename=name, headers={"Cache-Control": "no-store"})


@app.post("/review/{test_id}/{upload_id}/writing-report")
def review_writing_report(request: Request, test_id: str, upload_id: str, file: UploadFile = File(...)):
    """One student's Writing report, from the sheet's check page (the sheet decides the student)."""
    from urllib.parse import quote_plus
    r = storage.load_result(test_id, upload_id)
    url = f"/review/{test_id}/{upload_id}"
    if r["status"] == "Sent":
        raise HTTPException(409, "Already sent")
    sid = r.get("student_id")
    students = storage.load_students()
    if sid not in students:
        return back(url + "?error=" + quote_plus("Set the student ID first, then upload the Writing report.") + "#writing")
    data = file.file.read(writing_import.MAX_FILE_BYTES + 1)
    try:
        if len(data) > writing_import.MAX_FILE_BYTES:
            raise ValueError("larger than 15 MB")
        rep = writing_import.parse_file(file.filename or "", data)
    except Exception as e:   # noqa: BLE001
        return back(url + "?error=" + quote_plus(f"Could not read {file.filename}: {e}") + "#writing")
    who, _ = writing_import.match(writing_import.names_in(rep, file.filename or ""), {sid: students[sid]})
    writing_import.save(test_id, sid, rep, file.filename or "report", data)
    _writing_changed(request, test_id, sid)
    audit(request, "writing-report", test=test_id, student=sid, file=file.filename, score=rep["score"])
    parent_reports.kick(test_id)
    note = "" if who else f"Note: the report names {rep.get('name') or '?'}, not {students[sid]['name']}. Check it is the right file."
    return back(url + ("?error=" + quote_plus(note) if note else "") + "#writing")


@app.get("/reports/{test_id}/responses.csv")
def report_responses(test_id: str):
    """The exporter's output in her responses format (what the report engine was given)."""
    try:
        rows = parent_reports.export_rows(test_id)
    except parent_reports.NotReady as e:
        raise HTTPException(409, " ".join(e.problems))
    return Response(parent_reports.to_csv(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{test_id}-responses.csv"',
                             "Cache-Control": "no-store"})


@app.get("/reports/{test_id}/{upload_id}/pdf")
def report_preview(request: Request, test_id: str, upload_id: str):
    r = storage.load_result(test_id, upload_id)
    if r["status"] not in PREVIEWABLE:
        raise HTTPException(400, "Resolve the review first")
    try:
        pdf = _report_pdf(r)
    except HTTPException as e:
        if e.status_code != 503:
            raise
        # still building: a page that reloads itself until the PDF is there
        return render_status(request, "building.html", 503, message=e.detail)
    return FileResponse(pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@app.get("/reports/{test_id}/{upload_id}/email", response_class=HTMLResponse)
def report_email_preview(test_id: str, upload_id: str):
    """The HTML email exactly as parents will see it (logo from /static instead of cid:)."""
    r = storage.load_result(test_id, upload_id)
    s = storage.load_students().get(r.get("student_id"), {})
    key = storage.load_key(test_id)
    summary = parent_reports.email_summary(test_id, r.get("student_id") or "")
    if not summary:
        raise HTTPException(409, "The report for this sheet isn't built yet.")
    ring = "data:image/png;base64," + base64.b64encode(mailer.ring_png(summary["total"], summary["max_total"])).decode()
    body = mailer.html_body(summary, s.get("parent_name", ""), "#preview-link", static_url("logo_on_navy.png"), ring)
    return HTMLResponse(_with_check_bar(body, s, summary, key["title"]))


def _with_check_bar(body: str, s: dict, summary: dict, title: str) -> str:
    """A bar above the previewed email: who it goes to and its subject, so staff can check before Send."""
    e = html.escape
    to = storage.parent_emails(s)
    redirect = settings.redirect_address()
    to_html = (", ".join(f"<strong>{e(a)}</strong>" for a in to) if to
               else '<strong style="color:#B3261E">No parent email on the student list: this cannot be sent</strong>')
    who = e(s.get("name") or "this student")
    note = ""
    if redirect is not None:
        note = (f'<div style="margin-top:8px;padding:8px 10px;background:#FFF4E8;border-radius:6px;color:#8A4B0F">'
                f'<strong>Test mode:</strong> parent emails are switched off, so this will actually go to '
                f'<strong>{e(redirect or "nobody (no test address set)")}</strong>.</div>')
    bar = (f'<div style="font-family:Arial,Helvetica,sans-serif;background:#FFFFFF;border-bottom:3px solid #243162;'
           f'padding:14px 18px;font-size:14px;line-height:1.6;color:#1F2433">'
           f'<div style="font-size:11px;letter-spacing:.08em;color:#7A8090;font-weight:bold">CHECK BEFORE SENDING</div>'
           f'<div><span style="display:inline-block;width:70px;color:#7A8090">To</span>{to_html}'
           f' <span style="color:#7A8090">(parent of {who})</span></div>'
           f'<div><span style="display:inline-block;width:70px;color:#7A8090">Subject</span>'
           f'<strong>{e(mailer.subject(summary))}</strong></div>'
           f'<div><span style="display:inline-block;width:70px;color:#7A8090">Attached</span>'
           f'{e(_safe_name(summary["name"]))} - {e(title)} Progress Report.pdf</div>{note}</div>')
    i = body.find(">", body.find("<body")) + 1
    return body[:i] + bar + body[i:]


@app.get("/r/{token}")
def parent_report_link(token: str):
    """The 'View the detailed report' button in a results email: the exact PDF that was emailed.
    No login (parents have none); the token is 32 random characters and only ever sent to that parent."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token):
        raise HTTPException(404)
    for r in storage.list_results():
        if token in (r.get("report_tokens") or []) and r.get("sent_pdf"):
            pdf = settings.DATA_DIR / r["sent_pdf"]
            if pdf.exists():
                name = r.get("sent_filename") or "report.pdf"
                return FileResponse(pdf, media_type="application/pdf", filename=name,
                                    content_disposition_type="inline",
                                    headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"})
    raise HTTPException(404, "This link has expired or is not valid. Please reply to the results email.")


@app.get("/reports/{test_id}/{upload_id}/corrections.pdf")
def report_corrections(test_id: str, upload_id: str):
    r = storage.load_result(test_id, upload_id)
    if r["status"] not in PREVIEWABLE:
        raise HTTPException(400, "Verify the sheet first")
    return FileResponse(_corrections_pdf(r), media_type="application/pdf",
                        headers={"Cache-Control": "no-store"})


def _corrections_pdf(r: dict) -> Path:
    return corrections.build_corrections(
        r, settings.REPORT_DIR / r["test_id"] / f"{r['student_id']}-corrections.pdf")


def _safe_name(text: str) -> str:
    name = "".join(c for c in text if c.isalnum() or c in " -_().")
    return re.sub(r"\.{2,}", ".", name).strip(" .") or "student"


@app.get("/reports/{test_id}/download.zip")
def report_zip(request: Request, test_id: str):
    """Every report + correction sheet for one mock, in one download (correction sheets are for
    staff: they go in the ZIP, never in parent emails)."""
    key = storage.load_key(test_id)
    students = storage.load_students()
    try:
        built = parent_reports.ready_dir(test_id)   # the whole mock, built and up to date
    except parent_reports.Unavailable as e:
        raise HTTPException(UNAVAILABLE_STATUS[e.state], e.message)
    buf = io.BytesIO()
    n = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in storage.list_results(test_id):
            if r["status"] not in PREVIEWABLE or not (built / f"{r['student_id']}.pdf").exists():
                continue   # not built yet: its sheet or Writing mark isn't ready
            who = _safe_name(f"{students.get(r['student_id'], {}).get('name', 'Unknown')} ({r['student_id']})")
            z.write(built / f"{r['student_id']}.pdf", f"{who} - {key['title']} Progress Report.pdf")
            z.write(_corrections_pdf(r), f"{who} - {key['title']} corrections.pdf")
            n += 1
        for fname, label in (("tutor_tags.csv", "Tutor - question tags"), ("tutor_subskills.csv", "Tutor - sub-skills")):
            if n and (built / fname).exists():
                z.write(built / fname, f"{label} - {key['title']}.csv")
    if not n:
        raise HTTPException(404, "No verified sheets for this mock yet")
    audit(request, "download-zip", test=test_id, count=n)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(key["title"])} reports.zip"'})


@app.get("/reports/{test_id}/tutor/{kind}.csv")
def report_tutor_csv(request: Request, test_id: str, kind: str):
    """Tutors only: every question's sub-skill tag per student (tags), or right/asked per sub-skill (subskills)."""
    if kind not in ("tags", "subskills"):
        raise HTTPException(404, "Unknown file")
    key = storage.load_key(test_id)
    try:
        built = parent_reports.ready_dir(test_id)
    except parent_reports.Unavailable as e:
        raise HTTPException(UNAVAILABLE_STATUS[e.state], e.message)
    path = built / f"tutor_{kind}.csv"
    if not path.exists():
        raise HTTPException(404, "Rebuild the reports to make this file")
    audit(request, "download-tutor-csv", test=test_id, kind=kind)
    name = "question tags" if kind == "tags" else "sub-skills"
    return Response(path.read_bytes(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="Tutor - {name} - {_safe_name(key["title"])}.csv"'})


@app.post("/reports/{test_id}/{upload_id}/approve")
def report_approve(request: Request, test_id: str, upload_id: str, undo: str | None = Form(None)):
    r = storage.load_result(test_id, upload_id)
    if undo:
        if r["status"] != "Approved":
            raise HTTPException(409, "Only an approved report can be un-approved")
        r["status"] = "Verified"
        _drop(r, "approved")
    else:
        if r["status"] != "Verified":
            raise HTTPException(409, f"Only a Verified report can be approved (this one is {r['status']})")
        if marking.needs_writing(r):
            raise HTTPException(409, "Enter the Writing mark before approving")
        r["status"], r["approved_at"], r["approved_by"] = "Approved", storage.now_iso(), _user(request)
    storage.save_result(r)
    audit(request, "unapprove" if undo else "approve", test=test_id, upload=upload_id,
          student=r.get("student_id"))
    return back(f"/reports?test={test_id}")


@app.post("/reports/{test_id}/approve-all")
def report_approve_all(request: Request, test_id: str):
    done, skipped = [], 0
    for r in storage.list_results(test_id):
        if r["status"] != "Verified":
            continue
        if marking.needs_writing(r):
            skipped += 1
            continue
        r["status"], r["approved_at"], r["approved_by"] = "Approved", storage.now_iso(), _user(request)
        storage.save_result(r)
        done.append(r["upload_id"])
    audit(request, "approve-all", test=test_id, count=len(done), skipped_no_writing=skipped)
    return back(f"/reports?test={test_id}&approved={len(done)}&skipped={skipped}")


def _send(r: dict, students: dict, request: Request | None) -> None:
    """Send one report and keep an exact copy of what the parent received."""
    s = students[r["student_id"]]
    key = storage.load_key(r["test_id"])
    pdf = _report_pdf(r)      # raises if the report isn't built and up to date
    sent_copy = settings.REPORT_DIR / r["test_id"] / "sent" / \
        f"{r['student_id']}-{time.strftime('%Y%m%d-%H%M%S')}.pdf"
    sent_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pdf, sent_copy)
    summary = parent_reports.email_summary(r["test_id"], r["student_id"])
    if not summary:
        raise HTTPException(409, "The report for this sheet isn't built yet.")
    token = secrets.token_urlsafe(24)          # the parent's private link to exactly this PDF
    r["sent_to"] = mailer.send_report(storage.parent_emails(s), summary, sent_copy, s.get("parent_name", ""),
                                      f"{settings.PUBLIC_URL}/r/{token}",
                                      filename=f"{_safe_name(s['name'])} - {key['title']} Progress Report.pdf")
    r.setdefault("report_tokens", []).append(token)
    r["sent_at"], r["status"], r["send_error"] = storage.now_iso(), "Sent", None
    r["sent_pdf"] = str(sent_copy.relative_to(settings.DATA_DIR))
    r["sent_filename"] = f"{_safe_name(s['name'])} - {key['title']} Progress Report.pdf"
    r["sent_score"] = marking.score(r, key)["total"]
    storage.save_result(r)
    audit(request, "send", test=r["test_id"], student=r["student_id"], to=r["sent_to"])


@app.post("/reports/{test_id}/{upload_id}/send")
def report_send(request: Request, test_id: str, upload_id: str):
    r = storage.load_result(test_id, upload_id)
    if r["status"] not in SENDABLE:
        raise HTTPException(400, "Approve the report before sending it")
    students = storage.load_students()
    if r.get("student_id") not in students:
        raise HTTPException(400, "This student is no longer on the student list. Add them back to send.")
    try:
        _send(r, students, request)
    except mailer.MailNotConfigured as e:
        raise HTTPException(503, f"Email not set up: {e}")
    return back(f"/reports?test={test_id}")


def _send_all_job(test_id: str, user: str) -> None:
    if not _send_all_lock.acquire(blocking=False):
        log.warning("send-all already running; ignoring second click")
        return
    try:
        students = storage.load_students()
        for r in storage.list_results(test_id):
            s = students.get(r.get("student_id"), {})
            if r["status"] != "Approved" or not s or s.get("opt_out"):  # not s: removed student
                continue
            try:
                _send(r, students, None)
            except Exception as e:  # record and carry on; tutor can retry one by one
                log.exception("send failed for %s", r["upload_id"])
                r["send_error"] = f"{e.__class__.__name__}: {e}"
                storage.save_result(r)
            time.sleep(settings.SEND_DELAY_SECONDS)
    finally:
        _send_all_lock.release()


@app.post("/reports/{test_id}/send-all")
def report_send_all(request: Request, test_id: str, tasks: BackgroundTasks):
    if not settings.mail_configured():
        raise HTTPException(503, "Email not set up")
    st = parent_reports.kick(test_id)
    if st["state"] != "ready":
        raise HTTPException(409, "The reports for this mock are not built and up to date yet (see the Reports page).")
    audit(request, "send-all", test=test_id)
    tasks.add_task(_send_all_job, test_id, _user(request))
    return back(f"/reports?test={test_id}&sending=1")


# ---------------------------------------------------------------- settings + files
@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, error: str | None = None):
    return render(request, "settings.html", writing_rubric=marking.writing_rubric(),
                  mail_ok=settings.mail_configured(),
                  redirect=settings.redirect_address(),
                  live=settings.live_state(),
                  can_go_live=_user(request) in settings.GO_LIVE_USERS,
                  error=error)


@app.post("/settings/live")
async def settings_live(request: Request):
    """The go-live switch: only GO_LIVE_USERS, typed confirmation to turn on, audited, reversible."""
    user = _user(request)
    if user not in settings.GO_LIVE_USERS:
        raise HTTPException(403, "Only the centre's admin login can switch parent emails on or off")
    form = await request.form()
    turn_on = form.get("action") == "on"
    if turn_on:
        if not settings.mail_configured():
            return back("/settings?error=Email+is+not+set+up+yet,+so+parent+emails+can't+start.")
        if (form.get("confirm") or "").strip().upper() != settings.GO_LIVE_PHRASE:
            return back(f"/settings?error=Type+{settings.GO_LIVE_PHRASE.replace(' ', '+')}+to+confirm.")
    before = settings.is_live()
    state = {"live": turn_on, "by": user, "at": storage.now_iso()}
    tmp = settings.LIVE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(settings.LIVE_FILE)
    audit(request, "go-live" if turn_on else "go-live-off", before=before, after=turn_on)
    return back("/settings?live=" + ("on" if turn_on else "off"))


PREVIEW_WIDTHS = {800, 1200}


@app.get("/files/{rel_path:path}")
def files(rel_path: str, w: int | None = None):
    path = (settings.DATA_DIR / rel_path).resolve()
    if not path.is_relative_to(settings.DATA_DIR.resolve()) or not path.is_file():
        raise HTTPException(404)
    if w in PREVIEW_WIDTHS and path.suffix.lower() in (".jpg", ".jpeg", ".png"):
        path = image_io.preview(path, w)
    # children's data: browser-only cache, never shared caches
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


def _pdf(pages: list[dict] | None, filename: str) -> Response:
    buf = io.BytesIO()
    make_sheet.draw(buf, pages)
    return Response(buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})


@app.get("/guide.pdf")
def mock_day_guide():
    buf = io.BytesIO()
    guide.build_guide(buf)
    return Response(buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="mock-day-guide.pdf"'})


@app.get("/sheets/blank.pdf")
def sheet_blank():
    return _pdf(None, "answer-sheet-blank.pdf")


@app.get("/students/{student_id}/sheet.pdf")
def sheet_for_student(student_id: str):
    """Name printed and ID bubbles pre-filled: removes mis-bubbled IDs."""
    s = storage.load_students().get(student_id)
    if not s:
        raise HTTPException(404)
    return _pdf([{"id": s["student_id"], "name": s["name"]}], f"answer-sheet-{student_id}.pdf")


# ---------------------------------------------------------------- sign in / out
def _client_ip(request: Request) -> str:
    """Caddy appends the real address to X-Forwarded-For; the last entry is the one it saw."""
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "?")


def _login_page(request: Request, status: int = 200, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, "login.html",
                                      {"error": None, "name": "", "next": None, **ctx}, status_code=status)


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str | None = None):
    if request.state.user:
        return back(_safe_next(next) or "/")
    return _login_page(request, next=_safe_next(next), no_users=not auth.load_users())


@app.post("/login")
def login(request: Request, name: str = Form(""), password: str = Form(""), next: str = Form("")):
    name, ip, nxt = name.strip().lower()[:40], _client_ip(request), _safe_next(next)
    if auth.locked(name, ip):
        audit(request, "login-locked", name=name, ip=ip)
        return _login_page(request, 429, name=name, next=nxt,
                           error=f"Too many wrong passwords. Try again in {auth.LOCK_MINUTES} minutes.")
    if not auth.check_password(name, password):
        auth.failed(name, ip)
        audit(request, "login-failed", name=name, ip=ip)
        return _login_page(request, 401, name=name, next=nxt, error="Wrong name or password.")
    auth.succeeded(name)
    request.state.user = name
    audit(request, "login", ip=ip)
    res = back(nxt or "/")
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    res.set_cookie(auth.COOKIE, auth.make_session(name), max_age=auth.SESSION_DAYS * 86400,
                   httponly=True, secure=secure, samesite="lax", path="/")
    return res


@app.post("/logout")
def logout(request: Request):
    audit(request, "logout")
    res = back("/login")
    res.delete_cookie(auth.COOKIE, path="/")
    return res


@app.get("/healthz")
def health():
    """For the uptime monitor. Checks the disk is writable and keys load."""
    probe = settings.DATA_DIR / ".healthz"
    probe.write_text(storage.now_iso())
    free_gb = shutil.disk_usage(settings.DATA_DIR).free / 1e9
    if free_gb < 1:
        raise HTTPException(503, f"low disk: {free_gb:.1f} GB free")
    return {"ok": True, "tests": len(storage.load_keys()), "free_gb": round(free_gb, 1)}
