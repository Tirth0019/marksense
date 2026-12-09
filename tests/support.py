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
                  SERVICE_MODE="active", SERVICE_CONTACT="", PUBLIC_HOST="")

import settings  # noqa: E402

assert "marksense-test-" in str(settings.DATA_DIR), "settings was imported before tests/support.py"
settings.KEYS_DIR = TMP / "keys"
settings.STUDENTS_CSV = TMP / "students.csv"
settings.SKILLS_FILE = TMP / "skills.json"
settings.SEND_DELAY_SECONDS = 0

import storage  # noqa: E402

DATA_DIRS = ("UPLOAD_DIR", "RESULT_DIR", "REPORT_DIR", "DEBUG_DIR")


def reset() -> None:
    """Empty every data location (call in setUp)."""
    for d in [settings.DATA_DIR, settings.KEYS_DIR]:
        shutil.rmtree(d, ignore_errors=True)
    for name in DATA_DIRS:
        getattr(settings, name).mkdir(parents=True, exist_ok=True)
    settings.KEYS_DIR.mkdir(parents=True, exist_ok=True)
    settings.STUDENTS_CSV.unlink(missing_ok=True)
    settings.SKILLS_FILE.write_text(json.dumps({"Skill A": "Tip A", "Skill B": "Tip B"}))


def make_key(test_id: str, date: str, answer: str = "A", title: str | None = None,
             sections: tuple | None = None) -> dict:
    """Every question's answer is `answer`; skills alternate A/B. sections: only map these codes."""
    key = {"test_id": test_id, "title": title or test_id.replace("_", " ").title(), "date": date,
           "sections": {s["code"]: [{"q": q, "answer": answer, "skill": "Skill A" if q % 2 else "Skill B",
                                     "unit": f"Passage {1 + (q - 1) // 7}", "topic": "Topic"}
                                    for q in range(1, settings.QUESTIONS_PER_SECTION + 1)]
                        for s in settings.SECTIONS if sections is None or s["code"] in sections}}
    (settings.KEYS_DIR / f"{test_id}.json").write_text(json.dumps(key))
    return key


def make_result(test_id: str, upload_id: str, student_id: str, answer: str = "A",
                status: str = "Uploaded", flagged: tuple = (), writing: float | None = None) -> dict:
    qs = {f"{s['code']}{q}": {"answer": None if f"{s['code']}{q}" in flagged else answer,
                              "flagged": f"{s['code']}{q}" in flagged, "reason": "", "fills": {}}
          for s in settings.SECTIONS for q in range(1, settings.QUESTIONS_PER_SECTION + 1)}
    r = {"upload_id": upload_id, "test_id": test_id, "created_at": storage.now_iso(),
         "student_id": student_id, "questions": qs, "overrides": {}, "status": status, "error": None}
    if writing is not None:
        r["writing"] = writing
    storage.save_result(r)
    return r


def set_live(on: bool = True) -> None:
    """The Settings go-live switch, without going through the page."""
    settings.LIVE_FILE.write_text(json.dumps({"live": on, "by": "test", "at": storage.now_iso()}))


def add_student(sid: str, name: str, email: str = "p@x.com", **extra) -> None:
    students = storage.load_students()
    students[sid] = {"student_id": sid, "name": name, "parent_email": email, "batch": "Sat AM",
                     "opt_out": "", "parent_email_2": "", **extra}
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
    for k, (filename, content, ctype) in files.items():
        out += (f"--{boundary}{crlf}Content-Disposition: form-data; name=\"{k}\"; filename=\"{filename}\"{crlf}"
                f"Content-Type: {ctype}{crlf}{crlf}").encode() + content + crlf.encode()
    return out + f"--{boundary}--{crlf}".encode(), f"multipart/form-data; boundary={boundary}"


def call(app, method: str, url: str, data: dict | None = None, origin: str | None = "http://testserver",
         files: dict | None = None, user: str | None = None) -> Response:
    """Run one request through the ASGI app in-process (stdlib only; background tasks finish first).
    files: {"field": (filename, bytes, content_type)} sends multipart/form-data."""
    parts = urlsplit(url)
    if files:
        body, ctype = _multipart(data, files)
    else:
        body = urlencode(data or {}, doseq=True).encode() if method == "POST" else b""
        ctype = "application/x-www-form-urlencoded"
    headers = [(b"host", b"testserver"), (b"content-type", ctype.encode()),
               (b"content-length", str(len(body)).encode())]
    if origin:
        headers.append((b"origin", origin.encode()))
    if user:  # what Caddy's basic_auth puts in X-Remote-User
        headers.append((b"x-remote-user", user.encode()))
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
