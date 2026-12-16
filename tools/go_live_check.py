"""Run before switching off test mode (step 4.6) and before every mock day.

    python3 tools/go_live_check.py         # exit 1 if anything blocks go-live

Each check prints PASS / FAIL / WARN with what to do.
"""
import re
import sys
import time
from pathlib import Path

import _path  # noqa: F401
import settings
import storage
from validate_keys import validate

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
results = []
# deploy/backup.sh writes this world-readable stamp after every good backup. The backups in
# /backups stay root-only; the stamp only says when the last one was made.
BACKUP_STAMP = Path("/var/lib/marksense-backup/last-ok")


def backup_is_fresh(now: float | None = None, stamp: Path = BACKUP_STAMP, folder: Path = Path("/backups")) -> bool:
    now = time.time() if now is None else now
    try:
        if now - stamp.stat().st_mtime < 36 * 3600:
            return True
    except OSError:
        pass
    try:   # run as root: the backups themselves are readable
        backups = sorted(folder.glob("marksense-*.tar.gz"))
        return bool(backups) and now - backups[-1].stat().st_mtime < 36 * 3600
    except OSError:
        return False


def check(name, ok, fix, warn_only=False):
    results.append((("PASS" if ok else ("WARN" if warn_only else "FAIL")), name, "" if ok else fix))


# Content
key_warns: list[str] = []
key_errs = validate(key_warns)
check("answer keys valid", not key_errs, f"{len(key_errs)} problems - run tools/validate_keys.py")
check("answer keys complete (every section mapped, every mock dated)", not key_warns,
      f"{len(key_warns)} warning(s) - run tools/validate_keys.py", warn_only=True)
check("scoring split confirmed by client", settings.SCORING_CONFIRMED,
      "confirm how the total is made up, update SECTIONS/WRITING marks, set SCORING_CONFIRMED = True")
check("bands confirmed by client", settings.BANDS_CONFIRMED,
      "get her thresholds, update settings.BANDS, set BANDS_CONFIRMED = True")
check("web app and parent report use the same 4 bands", settings.bands_match_report(),
      "settings.BANDS must match report_engine/config/score_bands.csv")
check("logo present", settings.LOGO_FILE.exists(), f"add {settings.LOGO_FILE}")
skills = storage.load_skills()
check("every skill has a tip (report_engine/config/tips.csv)", skills and all(v.strip() for v in skills.values()),
      "fill tips.csv: one row per section + skill")


def _engine_matches(test_id):
    """The report engine's bank (report) says what the imported key (screen, corrections) says."""
    import parent_reports
    key = storage.load_key(test_id)
    if parent_reports._mock_row(key) is None:
        return f"{key['title']} missing from report_engine/config/mocks.csv"
    try:
        from report_engine import generate_report as eng
        inp = eng.load_inputs(key["title"], [], str(settings.ENGINE_BANKS_DIR), str(settings.ENGINE_CONFIG_DIR))
        parent_reports._check_bank(inp, key)
    except FileNotFoundError as e:
        return f"bank file missing: {e.filename}"
    except (ValueError, parent_reports.NotReady) as e:
        return str(e)
    return None


engine_errs = [e for e in (_engine_matches(t) for t in storage.load_keys()) if e]
check("report engine banks match every answer key", not engine_errs,
      "; ".join(engine_errs[:3]) + " - copy question_bank_*.csv into report_engine/banks/")
check("school cut-offs are the published ones", "Example" not in
      (settings.ENGINE_CONFIG_DIR / "school_cutoffs.csv").read_text(encoding="utf-8"),
      "school_cutoffs.csv still holds example values", warn_only=True)

# Students
students = storage.load_students()
check("student list loaded", len(students) > 0, "load students.csv")
bad_ids = [s for s in students if not re.fullmatch(rf"\d{{{settings.ID_DIGITS}}}", s)]
check(f"student IDs are {settings.ID_DIGITS} digits", not bad_ids, f"fix: {bad_ids[:5]}")
bad_mail = [s["student_id"] for s in students.values() if not EMAIL.match(s.get("parent_email", ""))
            or (s.get("parent_email_2") and not EMAIL.match(s["parent_email_2"]))]
check("parent emails look valid", not bad_mail, f"fix: {bad_mail[:5]}")
no_year = [s["student_id"] for s in students.values() if s.get("year") not in settings.YEAR_LEVELS]
check("every student has a Year (printed on the report)", not no_year, f"set Year for: {no_year[:5]}")
demo = [s for s in students if s in ("901", "902", "903")] + \
       [r["upload_id"] for r in storage.list_results() if r["upload_id"].startswith("demo")]
check("no demo data", not demo, "remove demo students/results (seed_demo.py output)")

# Email + ops
placeholders = [n for n in ("ENROL_URL", "OFFER_TEXT") if "PLACEHOLDER" in getattr(settings, n)]
check("email wording from the client", not placeholders,
      f"replace the placeholder {', '.join(placeholders)} in /etc/marksense.env (or leave it empty)")
import auth  # noqa: E402
logins = auth.load_users()
check("sign-in logins set up", bool(logins), "add one: tools/set_password.py NAME")
missing = [u for u in settings.GO_LIVE_USERS if u not in logins]
check("GO_LIVE_USERS can sign in", not missing, f"no login for {', '.join(missing)}: tools/set_password.py NAME")
check("email login set (Brevo SMTP)", settings.mail_configured(),
      "set SMTP_USERNAME, SMTP_PASSWORD and MAIL_FROM in /etc/marksense.env")
check("service mode active", settings.SERVICE_MODE == "active",
      f"SERVICE_MODE is {settings.SERVICE_MODE!r} in /etc/marksense.env", warn_only=True)
check("parent emails switched on (Settings page)", settings.is_live(),
      "still in test mode - fine until the client's written OK (C13)", warn_only=True)
check("backup in last 36h", backup_is_fresh(), "check cron + deploy/backup.sh (run it once: sudo bash deploy/backup.sh)",
      warn_only=not (Path("/backups").exists() or BACKUP_STAMP.exists()))

for status, name, fix in results:
    print(f"{status:<5} {name}" + (f"  ->  {fix}" if fix else ""))
sys.exit(1 if any(s == "FAIL" for s, _, _ in results) else 0)
