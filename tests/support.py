"""Shared test setup. Import this FIRST in every test module.

Points every data path at a throwaway folder before settings is imported, so tests
never touch the real students.csv, answer_keys/ or data/.
"""
import asyncio
import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="marksense-test-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ.update(MARKSENSE_DATA_DIR=str(TMP / "data"), SEND_ALL_TO="", DEV_EMAIL="dev@test.local",
                  SMTP_HOST="smtp.test.local", SMTP_PORT="587", SMTP_USERNAME="", SMTP_PASSWORD="",
                  MAIL_FROM="centre@test.local", MAIL_FROM_NAME="Test Centre", REPLY_TO="office@test.local",
                  SERVICE_MODE="active", SERVICE_CONTACT="", PUBLIC_HOST="",
                  ENROL_URL="", OFFER_TEXT="")

import settings  # noqa: E402

assert "marksense-test-" in str(settings.DATA_DIR), "settings was imported before tests/support.py"
import auth  # noqa: E402

auth.SCRYPT_N = 2 ** 4          # fast hashes in tests (the stored hash records its own cost)
TEST_PASSWORD = "test-password-1"
settings.KEYS_DIR = TMP / "keys"
settings.STUDENTS_CSV = TMP / "students.csv"
settings.ENGINE_BANKS_DIR = TMP / "engine" / "banks"
settings.ENGINE_CONFIG_DIR = TMP / "engine" / "config"
settings.TIPS_FILE = settings.ENGINE_CONFIG_DIR / "tips.csv"
settings.SEND_DELAY_SECONDS = 0
REAL_ENGINE_CONFIG = ROOT / "report_engine" / "config"

import parent_reports  # noqa: E402
import storage  # noqa: E402

parent_reports.BACKGROUND = False   # builds run inside the call, so tests see the result
parent_reports.AUTO = False         # ...and only when a test asks (each build takes ~1 s a student)
BANK_FILES = {"RC": "question_bank_READING.csv", "QR": "question_bank_QR.csv", "AR": "question_bank_AR.csv"}
BANK_COLUMNS = ["question_id", "section", "paper", "question", "answer", "unit", "topic", "subtopic",
                "skill", "difficulty", "steps", "format"]
PAPER = {"RC": "Reading Paper", "QR": "QR Paper", "AR": "AR Paper"}
_bank: dict = {}    # code -> {paper: rows}
_mocks: dict = {}   # title -> mocks.csv row

DATA_DIRS = ("UPLOAD_DIR", "RESULT_DIR", "REPORT_DIR", "DEBUG_DIR")


def reset() -> None:
    """Empty every data location (call in setUp)."""
    for d in [settings.DATA_DIR, settings.KEYS_DIR]:
        shutil.rmtree(d, ignore_errors=True)
    for name in DATA_DIRS:
        getattr(settings, name).mkdir(parents=True, exist_ok=True)
    settings.KEYS_DIR.mkdir(parents=True, exist_ok=True)
    settings.STUDENTS_CSV.unlink(missing_ok=True)
    # the report engine: her real centre / band / cut-off config, test tips, banks from make_key()
    shutil.rmtree(TMP / "engine", ignore_errors=True)
    settings.ENGINE_BANKS_DIR.mkdir(parents=True)
    shutil.copytree(REAL_ENGINE_CONFIG, settings.ENGINE_CONFIG_DIR, ignore=shutil.ignore_patterns("tips.csv"))
    _write_csv(settings.TIPS_FILE, ["section", "skill", "tip"],
               [{"section": sec["label"], "skill": sk, "tip": f"Tip {sk[-1]}"}
                for sec in settings.SECTIONS for sk in ("Skill A", "Skill B")])
    _bank.clear()
    _mocks.clear()
    _write_engine()


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    import csv
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def _write_engine() -> None:
    for code, name in BANK_FILES.items():
        _write_csv(settings.ENGINE_BANKS_DIR / name, BANK_COLUMNS,
                   [r for rows in _bank.get(code, {}).values() for r in rows])
    _write_csv(settings.ENGINE_CONFIG_DIR / "mocks.csv", ["mock", "date", "reading_paper", "qr_paper", "ar_paper"],
               list(_mocks.values()))


def _engine_key(key: dict) -> None:
    """Her bank + mocks.csv saying exactly what the key says (paper N for mock_test_N)."""
    n = storage.mock_number(key["test_id"])
    papers = {}
    for sec in settings.SECTIONS:
        items = key["sections"].get(sec["code"])
        if not items:
            continue
        paper = papers[sec["code"]] = f"{PAPER[sec['code']]} {n}"
        prefix = parent_reports.PREFIX[sec["code"]]
        _bank.setdefault(sec["code"], {})[paper] = [
            {"question_id": f"{prefix}-P{n}-Q{i['q']:02d}", "section": sec["label"], "paper": paper,
             "question": i["q"], "answer": i["answer"], "unit": i.get("unit", ""), "topic": i.get("topic", ""),
             "subtopic": "", "skill": i["skill"], "difficulty": 1 + i["q"] % 3, "steps": 1, "format": ""}
            for i in items]
    _mocks[key["title"]] = {"mock": key["title"], "date": key.get("date") or "TBC",
                            "reading_paper": papers.get("RC", ""), "qr_paper": papers.get("QR", ""),
                            "ar_paper": papers.get("AR", "")}
    _write_engine()


def make_key(test_id: str, date: str, answer: str = "A", title: str | None = None,
             sections: tuple | None = None) -> dict:
    """Every question's answer is `answer`; skills alternate A/B. sections: only map these codes."""
    key = {"test_id": test_id, "title": title or test_id.replace("_", " ").title(), "date": date,
           "sections": {s["code"]: [{"q": q, "answer": answer, "skill": "Skill A" if q % 2 else "Skill B",
                                     "unit": f"Passage {1 + (q - 1) // 7}", "topic": "Topic"}
                                    for q in range(1, settings.QUESTIONS_PER_SECTION + 1)]
                        for s in settings.SECTIONS if sections is None or s["code"] in sections}}
    (settings.KEYS_DIR / f"{test_id}.json").write_text(json.dumps(key))
    _engine_key(key)
    return key


def make_result(test_id: str, upload_id: str, student_id: str, answer: str = "A",
                status: str = "Uploaded", flagged: tuple = (), writing: float | None = None) -> dict:
    qs = {f"{s['code']}{q}": {"answer": None if f"{s['code']}{q}" in flagged else answer,
                              "flagged": f"{s['code']}{q}" in flagged, "reason": "", "fills": {}}
          for s in settings.SECTIONS for q in range(1, settings.QUESTIONS_PER_SECTION + 1)}
    r = {"upload_id": upload_id, "test_id": test_id, "created_at": storage.now_iso(),
         "student_id": student_id, "questions": qs, "overrides": {}, "status": status, "error": None}
    if writing is not None:
        set_writing(r, writing)
    storage.save_result(r)
    return r


def split_writing(total: float) -> dict:
    """A Writing total spread over the rubric's criteria (halves allowed, each within its maximum)."""
    import marking
    rubric = marking.writing_rubric()
    left, out = float(total), {}
    for i, c in enumerate(rubric):
        share = left if i == len(rubric) - 1 else min(c["max"], round(left / (len(rubric) - i) * 2) / 2)
        out[c["key"]] = share
        left -= share
    assert abs(sum(out.values()) - total) < 1e-9 and all(0 <= v <= c["max"] for v, c in zip(out.values(), rubric)), total
    return out


def set_writing(r: dict, total: float | None) -> dict:
    """Give a result this Writing total, as a tutor would: every criterion filled in."""
    import marking
    if marking.writing_rubric():
        r["writing_rubric"] = split_writing(total) if total is not None else {}
        r["writing"] = marking.writing_mark(r)
    else:
        r["writing"] = total
    return r


def writing_form(total: float) -> dict:
    """The check page's Writing fields for this total."""
    return {f"w_{k}": f"{v:g}" for k, v in split_writing(total).items()}


def set_live(on: bool = True) -> None:
    """The Settings go-live switch, without going through the page."""
    settings.LIVE_FILE.write_text(json.dumps({"live": on, "by": "test", "at": storage.now_iso()}))


def add_student(sid: str, name: str, email: str = "p@x.com", **extra) -> None:
    students = storage.load_students()
    students[sid] = {"student_id": sid, "name": name, "parent_email": email, "batch": "Sat AM",
                     "opt_out": "", "parent_email_2": "", "year": "Year 5", **extra}
    storage.save_students(students)


# ---------------------------------------------------------------- tiny ASGI client
class Response:
    def __init__(self, status: int, headers: dict, body: bytes):
        self.status, self.headers, self.body = status, headers, body

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    @property
    def location(self) -> str:
        return self.headers.get("location", "")


def _multipart(data: dict | None, files: dict) -> tuple[bytes, str]:
    boundary = "----marksense-test-boundary"
    crlf = "\r\n"
    out = b""
    for k, v in (data or {}).items():
        out += (f"--{boundary}{crlf}Content-Disposition: form-data; name=\"{k}\"{crlf}{crlf}{v}{crlf}").encode()
    parts = [(k, one) for k, f in files.items() for one in (f if isinstance(f, list) else [f])]
    for k, (filename, content, ctype) in parts:  # a list = several files in one field
        out += (f"--{boundary}{crlf}Content-Disposition: form-data; name=\"{k}\"; filename=\"{filename}\"{crlf}"
                f"Content-Type: {ctype}{crlf}{crlf}").encode() + content + crlf.encode()
    return out + f"--{boundary}--{crlf}".encode(), f"multipart/form-data; boundary={boundary}"


def call(app, method: str, url: str, data: dict | None = None, origin: str | None = "http://testserver",
         files: dict | None = None, user: str = "tutor", headers: dict | None = None) -> Response:
    """Run one request through the ASGI app in-process (stdlib only; background tasks finish first).
    files: {"field": (filename, bytes, content_type) or a list of them} sends multipart/form-data.
    user: signed in as this login (created with TEST_PASSWORD if new); "" = not signed in.
    headers: extra request headers, e.g. {"cookie": ...}."""
    parts = urlsplit(url)
    if files:
        body, ctype = _multipart(data, files)
    else:
        body = urlencode(data or {}, doseq=True).encode() if method == "POST" else b""
        ctype = "application/x-www-form-urlencoded"
    extra = headers
    headers = [(b"host", b"testserver"), (b"content-type", ctype.encode()),
               (b"content-length", str(len(body)).encode())]
    if origin:
        headers.append((b"origin", origin.encode()))
    if user:  # a real session cookie, as the sign-in page sets it
        if user not in auth.load_users():
            auth.set_password(user, TEST_PASSWORD)
        headers.append((b"cookie", f"{auth.COOKIE}={auth.make_session(user)}".encode()))
    for k, v in (extra or {}).items():
        headers.append((k.lower().encode(), v.encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "scheme": "http", "path": parts.path, "raw_path": parts.path.encode(),
             "query_string": parts.query.encode(), "root_path": "", "headers": headers,
             "client": ("127.0.0.1", 1234), "server": ("testserver", 80)}
    out = {"status": 0, "headers": {}, "body": b""}
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
            out["headers"] = {k.decode().lower(): v.decode() for k, v in msg["headers"]}
        elif msg["type"] == "http.response.body":
            out["body"] += msg.get("body", b"")

    asyncio.run(app(scope, receive, send))
    return Response(out["status"], out["headers"], out["body"])
