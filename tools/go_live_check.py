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
check("logo present", settings.LOGO_FILE.exists(), f"add {settings.LOGO_FILE}")
skills = storage.load_skills()
check("every skill has a tip", all(v.strip() for v in skills.values()), "fill skills.json")
drafts = [k for k, v in skills.items() if v.strip().upper().startswith("DRAFT")]
check("practice tips approved by client", not drafts,
      f"{len(drafts)} tip(s) still marked DRAFT in skills.json - get her wording, remove 'DRAFT:'")

# Students
students = storage.load_students()
check("student list loaded", len(students) > 0, "load students.csv")
bad_ids = [s for s in students if not re.fullmatch(r"\d{6}", s)]
check("student IDs are 6 digits", not bad_ids, f"fix: {bad_ids[:5]}")
bad_mail = [s["student_id"] for s in students.values() if not EMAIL.match(s.get("parent_email", ""))
            or (s.get("parent_email_2") and not EMAIL.match(s["parent_email_2"]))]
check("parent emails look valid", not bad_mail, f"fix: {bad_mail[:5]}")
demo = [s for s in students if s.startswith("1000")] + \
       [r["upload_id"] for r in storage.list_results() if r["upload_id"].startswith("demo")]
check("no demo data", not demo, "remove demo students/results (seed_demo.py output)")

# Email + ops
placeholders = [n for n in ("ENROL_URL", "OFFER_TEXT") if "PLACEHOLDER" in getattr(settings, n)]
check("email wording from the client", not placeholders,
      f"replace the placeholder {', '.join(placeholders)} in settings.py (or set it to \"\" to leave it out)")
check("email login set (Brevo SMTP)", settings.mail_configured(),
      "set SMTP_USERNAME, SMTP_PASSWORD and MAIL_FROM in /etc/marksense.env")
check("service mode active", settings.SERVICE_MODE == "active",
      f"SERVICE_MODE is {settings.SERVICE_MODE!r} in /etc/marksense.env", warn_only=True)
check("parent emails switched on (Settings page)", settings.is_live(),
      "still in test mode - fine until the client's written OK (C13)", warn_only=True)
backups = sorted(Path("/backups").glob("marksense-*.tar.gz"))
fresh = backups and time.time() - backups[-1].stat().st_mtime < 36 * 3600
check("backup in last 36h", bool(fresh), "check cron + deploy/backup.sh", warn_only=not Path("/backups").exists())

for status, name, fix in results:
    print(f"{status:<5} {name}" + (f"  ->  {fix}" if fix else ""))
sys.exit(1 if any(s == "FAIL" for s, _, _ in results) else 0)
