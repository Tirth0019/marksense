"""The sign-in page: every page needs a login; passwords hashed; sessions signed and revocable."""
import json
import time
import unittest
from unittest import mock

import support
from support import call

import app
import auth
import settings


def cookie_from(res) -> str:
    """The session value from a Set-Cookie header ("" if it was cleared)."""
    raw = res.headers.get("set-cookie", "")
    value = raw.split(";", 1)[0].split("=", 1)[1] if raw.startswith(auth.COOKIE + "=") else ""
    return value.strip('"')


def with_cookie(method, url, value, data=None):
    """A request carrying only this session cookie (as a browser would)."""
    return call(app.app, method, url, data, user="", headers={"cookie": f"{auth.COOKIE}={value}"})


class SignInTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        auth._failures.clear()
        auth.set_password("shivanshi", "correct horse battery")

    def login(self, name="shivanshi", password="correct horse battery", **extra):
        return call(app.app, "POST", "/login", {"name": name, "password": password, **extra}, user="")

    def test_pages_need_a_login(self):
        res = call(app.app, "GET", "/students?batch=A", user="")
        self.assertEqual(res.status, 303)
        self.assertEqual(res.location, "/login?next=%2Fstudents%3Fbatch%3DA")
        self.assertEqual(call(app.app, "GET", "/", user="").location, "/login")
        for url in ("/reports", "/settings", "/guide.pdf", "/sheets/blank.pdf"):
            with self.subTest(url):
                self.assertEqual(call(app.app, "GET", url, user="").status, 303)
        self.assertEqual(call(app.app, "POST", "/students/new", {"name": "X"}, user="").status, 401)

    def test_login_page_static_and_healthz_are_open(self):
        page = call(app.app, "GET", "/login", user="")
        self.assertEqual(page.status, 200)
        self.assertIn('type="password"', page.text)
        self.assertIn('autocomplete="current-password"', page.text)
        self.assertEqual(call(app.app, "GET", "/healthz", user="").status, 200)
        self.assertEqual(call(app.app, "GET", "/static/style.css", user="").status, 200)

    def test_sign_in_sets_a_safe_cookie_and_goes_back(self):
        res = self.login(next="/reports?test=mock_test_1")
        self.assertEqual(res.status, 303)
        self.assertEqual(res.location, "/reports?test=mock_test_1")
        raw = res.headers["set-cookie"].lower()
        for flag in ("httponly", "samesite=lax", "path=/", "max-age="):
            self.assertIn(flag, raw)
        self.assertEqual(auth.session_user(cookie_from(res)), "shivanshi")
        page = with_cookie("GET", "/settings", cookie_from(res))
        self.assertEqual(page.status, 200)
        self.assertIn("Log out", page.text)
        self.assertIn("shivanshi", page.text)

    def test_cookie_is_secure_behind_https(self):
        self.assertNotIn("secure", self.login().headers["set-cookie"].lower())       # plain http (local)
        res = call(app.app, "POST", "/login", {"name": "shivanshi", "password": "correct horse battery"},
                   user="", headers={"x-forwarded-proto": "https"})                 # Caddy, on the server
        self.assertIn("secure", res.headers["set-cookie"].lower())

    def test_next_cannot_leave_the_site(self):
        for bad in ("//evil.example/x", "https://evil.example", "/\\evil.example"):
            with self.subTest(bad):
                self.assertEqual(self.login(next=bad).location, "/")

    def test_wrong_password_and_unknown_name(self):
        for name, pw in (("shivanshi", "wrong password!"), ("nobody", "correct horse battery")):
            with self.subTest(name):
                res = self.login(name, pw)
                self.assertEqual(res.status, 401)
                self.assertIn("Wrong name or password.", res.text)
                self.assertNotIn("set-cookie", res.headers)

    def test_name_is_not_case_sensitive(self):
        self.assertEqual(auth.session_user(cookie_from(self.login("  Shivanshi "))), "shivanshi")

    def test_lock_out_after_repeated_failures(self):
        for _ in range(auth.MAX_FAILURES):
            self.login(password="wrong password!")
        res = self.login()                                   # even the right password now waits
        self.assertEqual(res.status, 429)
        self.assertIn("Too many wrong passwords", res.text)
        auth._failures.clear()
        self.assertEqual(self.login().status, 303)

    def test_failures_are_audited_without_the_password(self):
        self.login(password="wrong password!")
        self.login()
        lines = [json.loads(x) for x in settings.LOG_FILE.read_text().splitlines()]
        self.assertEqual([x["action"] for x in lines[-2:]], ["login-failed", "login"])
        self.assertEqual(lines[-1]["user"], "shivanshi")
        self.assertNotIn("wrong password", settings.LOG_FILE.read_text())

    def test_tampered_forged_or_expired_cookies_are_refused(self):
        good = cookie_from(self.login())
        body, sig = good.split(".")
        forged_body = auth._b64(json.dumps({"u": "admin", "exp": 9999999999, "v": "x"}).encode())
        for bad in (body + ".AAAA", forged_body + "." + sig, "garbage", ""):
            with self.subTest(bad[:12]):
                self.assertIsNone(auth.session_user(bad))
                self.assertEqual(with_cookie("GET", "/settings", bad).status, 303)
        later = time.time() + (auth.SESSION_DAYS + 1) * 86400
        with mock.patch.object(auth.time, "time", lambda: later):
            self.assertIsNone(auth.session_user(good))

    def test_old_proxy_header_is_ignored(self):
        """X-Remote-User came from Caddy's basic_auth; anyone could send it now, so it means nothing."""
        res = call(app.app, "GET", "/settings", user="", headers={"x-remote-user": "shivanshi"})
        self.assertEqual(res.status, 303)
        res = call(app.app, "POST", "/settings/live", {"action": "on", "confirm": "START EMAILING"},
                   user="", headers={"x-remote-user": "shivanshi"})
        self.assertEqual(res.status, 401)
        self.assertFalse(settings.is_live())

    def test_password_change_or_removal_signs_out_everywhere(self):
        old = cookie_from(self.login())
        auth.set_password("shivanshi", "a brand new password")
        self.assertIsNone(auth.session_user(old))
        new = cookie_from(self.login(password="a brand new password"))
        self.assertEqual(auth.session_user(new), "shivanshi")
        auth.remove_user("shivanshi")
        self.assertIsNone(auth.session_user(new))

    def test_log_out_clears_the_cookie(self):
        res = with_cookie("POST", "/logout", cookie_from(self.login()))
        self.assertEqual(res.status, 303)
        self.assertEqual(res.location, "/login")
        self.assertEqual(cookie_from(res), "")

    def test_passwords_are_stored_hashed_and_private(self):
        text = settings.USERS_FILE.read_text()
        self.assertNotIn("correct horse", text)
        self.assertTrue(json.loads(text)["shivanshi"].startswith("scrypt$"))
        self.assertTrue(auth.check_password("shivanshi", "correct horse battery"))
        self.assertFalse(auth.check_password("shivanshi", "correct horse batterY"))

    def test_short_passwords_and_odd_names_are_refused(self):
        with self.assertRaises(ValueError):
            auth.set_password("tutor2", "short")
        with self.assertRaises(ValueError):
            auth.set_password("Bad Name", "long enough password")

    def test_no_logins_yet_says_how_to_add_one(self):
        settings.USERS_FILE.unlink()
        self.assertIn("set_password.py", call(app.app, "GET", "/login", user="").text)


if __name__ == "__main__":
    unittest.main()
