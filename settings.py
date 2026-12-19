"""All configuration in one place.

Branding and test shape live here as plain constants.
Secrets come ONLY from environment variables (/etc/marksense.env on the server,
a local .env you `export` yourself in development). Never put a password in this file.
"""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# --- Paths -------------------------------------------------------------------
DATA_DIR = Path(os.environ.get("MARKSENSE_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"        # original + normalised photos
RESULT_DIR = DATA_DIR / "results"        # one JSON per (test, student)
REPORT_DIR = DATA_DIR / "reports"        # generated PDFs
DEBUG_DIR = DATA_DIR / "debug"           # warped sheets with overlays
KEYS_DIR = BASE_DIR / "answer_keys"      # mock_test_N.json
STUDENTS_CSV = BASE_DIR / "students.csv"
# The parent report engine (the client's generator, report_engine/). Her question banks are copied
# into ENGINE_BANKS_DIR by hand (they hold the answers, never in git); config/ holds her CSVs.
ENGINE_DIR = BASE_DIR / "report_engine"
ENGINE_BANKS_DIR = ENGINE_DIR / "banks"
ENGINE_CONFIG_DIR = ENGINE_DIR / "config"
TIPS_FILE = ENGINE_CONFIG_DIR / "tips.csv"   # her master skill list + one practice tip per skill

for _d in (UPLOAD_DIR, RESULT_DIR, REPORT_DIR, DEBUG_DIR, KEYS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- Branding (C3) -----------------------------------------------------------
CENTRE_NAME = "Strive to Thrive"
CENTRE_TAGLINE = "Your Journey to Success"
LOGO_FILE = BASE_DIR / "static" / "logo.jpg"   # full logo, approx 2.1 : 1
LOGO_ON_NAVY = BASE_DIR / "static" / "logo_on_navy.png"   # white text, see-through: for the navy email header
LOGO_ASPECT = 588 / 282
BRAND_COLOUR = "#243162"     # Deep Navy (her palette, Dec 2026)
ACCENT_COLOUR = "#F5953E"    # Vibrant Orange
LINK_COLOUR = "#376BDF"      # Bright Blue
HIGHLIGHT_COLOUR = "#F5B731" # yellow badge
CENTRE_WEBSITE = "strivetothrive.com.au"
CENTRE_PHONE = "0485 026 470"
TIMEZONE = "Australia/Perth"  # Canning Vale WA

# --- Test shape (C2) ---------------------------------------------------------
# Internal codes stay fixed; only LABELS are shown to users.
# SECTIONS are the bubbled (OMR) sections, in sheet order. "marks" = what the section is
# scaled to on the report; "bank_names" = how her question bank names the section.
# How the total (400) is made up is SETTINGS ONLY: change "marks" here and WRITING below.
# "context": the correction-sheet column (heading, bank field). Reading shows the passage
# ("unit"); QR/AR units are problem titles or "Question N", so they show the topic.
SECTIONS = [
    {"code": "RC", "label": "Reading Comprehension", "marks": 100, "bank_names": ["Reading"],
     "context": ("Passage", "unit")},
    {"code": "QR", "label": "Quantitative Reasoning", "marks": 100, "bank_names": ["Quantitative Reasoning"],
     "context": ("Topic", "topic")},
    {"code": "AR", "label": "Abstract Reasoning", "marks": 100, "bank_names": ["Abstract Reasoning"],
     "context": ("Topic", "topic")},
]
# Writing is marked by hand and typed in by a tutor. Set WRITING = None if a mock has none.
WRITING = {"code": "WR", "label": "Writing", "marks": 100}


def load_writing_rubric() -> list[dict]:
    """The Writing criteria (key, label, max) from report_engine/config/writing_rubric.csv, shared with
    the parent report. The Writing mark = the sum of the criteria. Empty file = one plain Writing mark.
    Swap in the centre's real rubric by editing that CSV: no code change (maxima must add up to WRITING marks)."""
    import csv
    path = ENGINE_CONFIG_DIR / "writing_rubric.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{"key": r["key"].strip(), "label": r["criterion"].strip(), "max": float(r["max"])}
                for r in csv.DictReader(f) if r.get("key", "").strip()]
# CONFIRMED by the client (2026-12-09): RC, QR and AR are each correct / 35 x 100; Writing is
# out of 100, entered by hand. Every question is worth the same, no negative marking, blank = 0.
SCORING_CONFIRMED = True
QUESTIONS_PER_SECTION = 35
OPTIONS = ["A", "B", "C", "D"]               # confirmed by client: 4 options
# Two or more bubbles filled on one question: marked WRONG automatically, not flagged (client, 15 Dec 2026).
# The answer is stored as MULTIPLE_MARK, which never matches a key. Set False to flag them for a person again.
MULTIPLE_IS_WRONG = True
MULTIPLE_MARK = "*"
ID_DIGITS = 3            # student IDs are 3 digits (client, 16 Dec 2026): 101-899; 9xx = demo


def max_total() -> float:
    return sum(s["marks"] for s in SECTIONS) + (WRITING["marks"] if WRITING else 0)


# --- Overall rating bands (her 4 bands, CONFIRMED in her December 2026 feedback) ---------------
# 245+ Likely well prepared, 220-244 Some improvement needed, 200-219 Developing, under 200 Building foundations (client 19 Dec); was: Alright, but needs significant
# improvement, under 200 Developing; on the total out of 400 as printed (rounded: 244.6 -> 245).
# The parent report reads report_engine/config/score_bands.csv; a test keeps the two identical.
BANDS_CONFIRMED = True
BANDS_OUT_OF = 400
BANDS = [  # (minimum total, label, pill colour)
    (245, "Likely well prepared", "#DDF3E6"),
    (220, "Some improvement needed", "#E3EAFB"),
    (200, "Developing", "#FDEBD8"),
    (0, "Building foundations", "#F3E3E3"),
]


def bands_match_report() -> bool:
    """settings.BANDS and the parent report's score_bands.csv say the same thing."""
    import csv
    try:
        with open(ENGINE_CONFIG_DIR / "score_bands.csv", newline="", encoding="utf-8") as f:
            report = [(int(r["min_total"]), r["band"]) for r in csv.DictReader(f)]
    except (OSError, KeyError, ValueError):
        return False
    return sorted(report, reverse=True) == [(m, name) for m, name, _ in BANDS]


def band_for(total: float, out_of: float | None = None) -> tuple[str, str]:
    """Band for a score out of `out_of` (default: the whole test), judged on the total as printed
    (rounded, report_engine.rules.shown_total), so a printed "245" is never the band below."""
    from report_engine.rules import shown_total
    scaled = shown_total(total * BANDS_OUT_OF / (out_of or max_total()))
    for minimum, label, colour in BANDS:
        if scaled >= minimum:
            return label, colour
    return BANDS[-1][1], BANDS[-1][2]


# --- Skill analysis ----------------------------------------------------------
# The skill levels (Strong 70%+, Developing 45-69%, Needs focus under 45%, judged only with 3+
# questions) have ONE home: report_engine/rules.py, shared by the parent report and the web pages.
RECURRING_MIN_MOCKS = 2   # "Needs focus" in at least this many mocks = a recurring weakness

# --- Parent report -------------------------------------------------------------
# School cut-offs on the report (chart, "marks to the next tier", tier in the goal box). Off: her
# On by default: report_engine/config/school_cutoffs.csv holds the published 2027 Year 7 entry cut-offs
# (DoE Round 1). Turn off with SHOW_CUTOFFS=off in /etc/marksense.env.
SHOW_CUTOFFS = os.environ.get("SHOW_CUTOFFS", "off").strip().lower() in ("1", "on", "true", "yes")  # client 18 Dec: no list
# Which parent report: "full" (5 pages, every chart), "simple" (Classic: clean document),
# "cards" (Dashboard), "letter" (a letter to the parent) or "sidebar" (Scorecard with a navy sidebar).
REPORT_STYLES = ("full", "simple", "cards", "letter", "sidebar")
# The client chose "simple" (Classic) on 15 Dec 2026: it is the default, no server setting needed.
REPORT_STYLE = os.environ.get("REPORT_STYLE", "simple").strip().lower()
if REPORT_STYLE not in REPORT_STYLES:
    REPORT_STYLE = "simple"
YEAR_LEVELS = ["Year 4", "Year 5", "Year 6"]   # printed on the report; every year sits the same papers (Year 6 added 15 Dec: on her contact list)


# --- Reader thresholds (retuned 16 Dec 2026 on real phone photos) -----------
# Fill = how much darker than the paper the inside of a bubble is (0 = paper, 1 = black ink).
# On real photos an empty bubble reads about 0.05-0.20 (printed letter) and a filled one 0.6-0.95.
FILL_BLANK = 0.24        # below this: clearly empty (real empties: up to ~0.21)
FILL_MARKED = 0.45       # at or above this: clearly filled
# Anything between BLANK and MARKED is "ambiguous" -> flagged, never guessed.
MIN_GAP = 0.25           # top fill must beat runner-up by this much
MAX_LONG_SIDE = 3000     # shrink huge phone photos (step 2.5)

# --- Email (C9): Brevo SMTP relay -------------------------------------------
# Port 587 or 2525 = STARTTLS (587 default). 465 = implicit TLS. DigitalOcean blocks 587 and 465: the server uses 2525. Credentials only from the environment.
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp-relay.brevo.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")       # Brevo: the SMTP login shown in Brevo
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")       # Brevo: an SMTP key
MAIL_FROM = os.environ.get("MAIL_FROM", "admin@strivetothrive.com.au")  # a sender verified in Brevo
MAIL_FROM_NAME = os.environ.get("MAIL_FROM_NAME", CENTRE_NAME)
REPLY_TO = os.environ.get("REPLY_TO", "") or MAIL_FROM


def mail_configured() -> bool:
    return bool(SMTP_HOST and SMTP_USERNAME and SMTP_PASSWORD and MAIL_FROM)
# TEST MODE IS THE DEFAULT. Real parents only get mail after a GO_LIVE_USERS login presses
# "Start emailing parents" on the Settings page (typed confirmation, audited, reversible).
# The switch lives in DATA_DIR/live_mode.json, so it survives restarts and deploys.
# In test mode every email goes to SEND_ALL_TO, or else DEV_EMAIL; with neither, nothing is sent.
SEND_ALL_TO = os.environ.get("SEND_ALL_TO", "")
DEV_EMAIL = os.environ.get("DEV_EMAIL", "you@example.com")
GO_LIVE_USERS = [u.strip() for u in os.environ.get("GO_LIVE_USERS", "shivanshi").split(",") if u.strip()]
GO_LIVE_PHRASE = "START EMAILING"
LIVE_FILE = DATA_DIR / "live_mode.json"


# --- Parent email content -----------------------------------------------------
# ENROL_URL and OFFER_TEXT come from /etc/marksense.env (restart to apply). Empty leaves that line,
# and the "Book the next mock" button, out of the email. go_live_check.py FAILS if either says PLACEHOLDER.
EMAIL_SIGN_OFF = f"The {CENTRE_NAME} team"
# Who signs the results email (client 16 Dec 2026)
SIGNER_NAME = os.environ.get("SIGNER_NAME", "Shivan Bhargava")
SIGNER_TITLE = "Founder & Academic Director"
SIGNER_CENTRE = "Strive to Thrive Education Centre"
ENROL_URL = os.environ.get("ENROL_URL", "").strip()
ENROL_BUTTON = "Book the next mock"
OFFER_TEXT = os.environ.get("OFFER_TEXT", "").strip()


def live_state() -> dict:
    """{"live": bool, "by": login, "at": iso time} from the go-live switch."""
    try:
        state = json.loads(LIVE_FILE.read_text())
        return state if isinstance(state, dict) else {"live": False}
    except (OSError, ValueError):
        return {"live": False}


def is_live() -> bool:
    return live_state().get("live") is True


def redirect_address() -> str | None:
    """None when live. In test mode: the test address ("" if none is set: then nothing is sent).
    SEND_ALL_TO=OFF no longer means live (the Settings switch replaced it)."""
    if is_live():
        return None
    test_to = SEND_ALL_TO if SEND_ALL_TO.upper() != "OFF" else ""
    return test_to or DEV_EMAIL or ""


# --- Ops ---------------------------------------------------------------------
# Hostname the dashboard is served on; POSTs from any other origin are refused (CSRF).
PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "")
# Where the "View the detailed report" button in the results email points.
PUBLIC_URL = (os.environ.get("PUBLIC_URL", "").rstrip("/")
              or (f"https://{PUBLIC_HOST}" if PUBLIC_HOST else "https://marks.strivetothrive.com.au"))
SEND_DELAY_SECONDS = 2.0   # pause between emails in "Email all ready" (Gmail rate limits)
LOG_FILE = DATA_DIR / "audit.log"
USERS_FILE = DATA_DIR / "users.json"    # logins (scrypt hashes); tools/set_password.py

# --- Service mode (agreed in writing; see PRODUCTION.md "Service mode") -------
#   active   normal
#   readonly view and download only: no uploads, edits or emails; a banner explains why
#   paused   every page shows a "Service paused" notice; /healthz still works
SERVICE_MODE = os.environ.get("SERVICE_MODE", "active").strip().lower()
if SERVICE_MODE not in ("active", "readonly", "paused"):
    SERVICE_MODE = "readonly"  # a typo must never silently mean "active" or lock everyone out
SERVICE_CONTACT = os.environ.get("SERVICE_CONTACT", "")  # shown in the banner / pause notice

# --- Feature flags (step 4.1 scope trim) -------------------------------------
SHOW_TESTS_TAB = False   # paid add-on; keep hidden for delivery
