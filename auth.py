"""Logins: the app's own sign-in page (replaces Caddy's browser pop-up).

- Passwords are stored as salted scrypt hashes (stdlib only) in data/users.json, mode 600.
  Add or change one with tools/set_password.py; nobody can read a password back out.
- A signed cookie keeps a tutor signed in for SESSION_DAYS. It carries a fingerprint of the
  user's password hash, so changing (or removing) a password signs that user out everywhere.
- Repeated wrong passwords lock the name and the address out for LOCK_MINUTES.
- The session key is generated on first use (data/session.key, mode 600). Replacing it signs
  everyone out.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

import settings

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
MIN_LENGTH = 8      # client asked for an easy-to-remember admin password (16 Dec 2026); wrong guesses still lock the login
SESSION_DAYS = 14
COOKIE = "marksense_session"
MAX_FAILURES, LOCK_MINUTES = 5, 30   # tighter, since passwords may be short
NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789._-")

_lock = threading.Lock()
_failures: dict[str, list[float]] = {}   # "user:<name>" / "ip:<addr>" -> times of recent failures


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _write_private(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(dk)}"


def _matches(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, dk = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(_unb64(dk)), maxmem=128 * 1024 * 1024)
        return hmac.compare_digest(got, _unb64(dk))
    except (ValueError, TypeError):
        return False


_DUMMY = None


def load_users() -> dict[str, str]:
    try:
        return json.loads(settings.USERS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def valid_name(name: str) -> bool:
    return 1 <= len(name) <= 40 and set(name) <= NAME_CHARS


def set_password(name: str, password: str) -> None:
    if not valid_name(name):
        raise ValueError("Login names use lower-case letters, digits, '.', '_' or '-'.")
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Use at least {MIN_LENGTH} characters.")
    with _lock:
        users = load_users()
        users[name] = hash_password(password)
        _write_private(settings.USERS_FILE, json.dumps(users, indent=1, sort_keys=True))


def remove_user(name: str) -> bool:
    with _lock:
        users = load_users()
        if users.pop(name, None) is None:
            return False
        _write_private(settings.USERS_FILE, json.dumps(users, indent=1, sort_keys=True))
        return True


def check_password(name: str, password: str) -> bool:
    """Same work whether or not the name exists, so timing doesn't reveal login names."""
    global _DUMMY
    stored = load_users().get(name)
    if stored is None:
        _DUMMY = _DUMMY or hash_password(secrets.token_hex(8))
        _matches(password, _DUMMY)
        return False
    return _matches(password, stored)


# ---------------------------------------------------------------- lock-out
def locked(name: str, ip: str) -> bool:
    cutoff = time.time() - LOCK_MINUTES * 60
    with _lock:
        for k in (f"user:{name}", f"ip:{ip}"):
            _failures[k] = [t for t in _failures.get(k, []) if t > cutoff]
        return any(len(_failures[k]) >= MAX_FAILURES for k in (f"user:{name}", f"ip:{ip}"))


def failed(name: str, ip: str) -> None:
    with _lock:
        for k in (f"user:{name}", f"ip:{ip}"):
            _failures.setdefault(k, []).append(time.time())


def succeeded(name: str) -> None:
    with _lock:
        _failures.pop(f"user:{name}", None)


# ---------------------------------------------------------------- sessions
def _key() -> bytes:
    path = settings.DATA_DIR / "session.key"
    with _lock:
        if not path.exists():
            _write_private(path, secrets.token_hex(32))
        return path.read_text().strip().encode()


def _fingerprint(stored: str) -> str:
    return hashlib.sha256(stored.encode()).hexdigest()[:16]


def make_session(name: str) -> str:
    stored = load_users()[name]
    body = _b64(json.dumps({"u": name, "exp": int(time.time()) + SESSION_DAYS * 86400,
                            "v": _fingerprint(stored)}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def session_user(cookie: str | None) -> str | None:
    """The signed-in user, or None (no cookie, tampered, expired, or password changed since)."""
    if not cookie or cookie.count(".") != 1:
        return None
    body, sig = cookie.split(".")
    want = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, want):
        return None
    try:
        data = json.loads(_unb64(body))
    except ValueError:
        return None
    stored = load_users().get(data.get("u"))
    if not stored or data.get("exp", 0) < time.time() or data.get("v") != _fingerprint(stored):
        return None
    return data["u"]
