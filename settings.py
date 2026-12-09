"""All configuration in one place.

Branding and test shape live here as plain constants.
Secrets come ONLY from environment variables (/etc/marksense.env on the server,
a local .env you `export` yourself in development). Never put a password in this file.
"""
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
SKILLS_FILE = BASE_DIR / "skills.json"   # master skill list + practice tips

for _d in (UPLOAD_DIR, RESULT_DIR, REPORT_DIR, DEBUG_DIR, KEYS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- Branding (C3) -----------------------------------------------------------
CENTRE_NAME = "Strive to Thrive"
CENTRE_TAGLINE = "Your Journey to Success"
LOGO_FILE = BASE_DIR / "static" / "logo.jpg"   # full logo, approx 2.1 : 1
LOGO_ASPECT = 588 / 282
BRAND_COLOUR = "#002C45"     # navy (flyer header)
ACCENT_COLOUR = "#F8943A"    # orange (logo)
HIGHLIGHT_COLOUR = "#F5B731" # yellow badge
CENTRE_WEBSITE = "strivetothrive.com.au"
CENTRE_PHONE = "0485 026 470"
TIMEZONE = "Australia/Perth"  # Canning Vale WA

# --- Test shape (C2) ---------------------------------------------------------
# Internal codes stay fixed; only LABELS are shown to users.
# SECTIONS are the bubbled (OMR) sections, in sheet order. "marks" = what the section is
# scaled to on the report; "bank_names" = how her question bank names the section.
# How the total (400) is made up is SETTINGS ONLY: change "marks" here and WRITING below.
SECTIONS = [
    {"code": "RC", "label": "Reading Comprehension", "marks": 100, "bank_names": ["Reading"]},
    {"code": "QR", "label": "Quantitative Reasoning", "marks": 100, "bank_names": ["Quantitative Reasoning"]},
    {"code": "AR", "label": "Abstract Reasoning", "marks": 100, "bank_names": ["Abstract Reasoning"]},
]
# Writing is marked by hand and typed in by a tutor. Set WRITING = None if a mock has none.
WRITING = {"code": "WR", "label": "Writing", "marks": 100}
# PROVISIONAL: 3 x 100 + Writing 100 = 400 until she confirms the split.
# go_live_check.py FAILS while this is False.
SCORING_CONFIRMED = False
QUESTIONS_PER_SECTION = 35
OPTIONS = ["A", "B", "C", "D"]               # confirmed by client: 4 options
ID_DIGITS = 6


def max_total() -> float:
    return sum(s["marks"] for s in SECTIONS) + (WRITING["marks"] if WRITING else 0)


# --- Overall rating bands (her 3 bands) -------------------------------------
# Thresholds are on a total out of BANDS_OUT_OF. If she meant "out of 300", change only
# BANDS_OUT_OF: every total is scaled to it before banding, so nothing else changes.
BANDS_CONFIRMED = True
BANDS_OUT_OF = 400
BANDS = [  # (minimum total, label, pill colour)
    (235, "Excellent", "#D9F5E3"),
    (210, "Good", "#DCEBFF"),
    (0, "Developing", "#FFF1C7"),
]


def band_for(total: float, out_of: float | None = None) -> tuple[str, str]:
    """Band for a score out of `out_of` (default: the whole test)."""
    scaled = total * BANDS_OUT_OF / (out_of or max_total())
    for minimum, label, colour in BANDS:
        if scaled >= minimum:
            return label, colour
    return BANDS[-1][1], BANDS[-1][2]


# --- Skill analysis ----------------------------------------------------------
SKILL_MIN_QUESTIONS = 3   # fewer questions than this in one mock: never called a strength/weakness
SKILL_STRONG_PCT = 75     # at or above: a strength (when there are enough questions)
SKILL_WEAK_PCT = 60       # below: a weakness. In between is neither, so 74% is never "weak"
RECURRING_MIN_MOCKS = 2   # weak in at least this many mocks = a recurring weakness


# --- Reader thresholds (tuned on Day 3) --------------------------------------
# Fill ratio = share of dark pixels inside the bubble's inner circle.
FILL_BLANK = 0.18        # below this: clearly empty
FILL_MARKED = 0.45       # at or above this: clearly filled
# Anything between BLANK and MARKED is "ambiguous" -> flagged, never guessed.
MIN_GAP = 0.20           # top fill must beat runner-up by this much
MAX_LONG_SIDE = 3000     # shrink huge phone photos (step 2.5)

# --- Email (C9): Brevo SMTP relay -------------------------------------------
# Port 587 = STARTTLS (default). 465 = implicit TLS. Credentials only from the environment.
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp-relay.brevo.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")       # Brevo: the SMTP login shown in Brevo
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")       # Brevo: an SMTP key
MAIL_FROM = os.environ.get("MAIL_FROM", "admin@strivetothrive.com.au")  # a sender verified in Brevo
MAIL_FROM_NAME = os.environ.get("MAIL_FROM_NAME", CENTRE_NAME)
REPLY_TO = os.environ.get("REPLY_TO", "") or MAIL_FROM


def mail_configured() -> bool:
    return bool(SMTP_HOST and SMTP_USERNAME and SMTP_PASSWORD and MAIL_FROM)
# TEST MODE IS THE DEFAULT. Real parents only get mail when SEND_ALL_TO is
# explicitly set to the literal value "OFF" (step 4.6, after C13).
SEND_ALL_TO = os.environ.get("SEND_ALL_TO", "")
DEV_EMAIL = os.environ.get("DEV_EMAIL", "you@example.com")


# --- Parent email content -----------------------------------------------------
# PLACEHOLDERS until the client sends the real wording and link.
# go_live_check.py FAILS while either still contains "PLACEHOLDER".
EMAIL_SIGN_OFF = f"The {CENTRE_NAME} team"
ENROL_URL = "https://strivetothrive.com.au/PLACEHOLDER-enrol"
ENROL_BUTTON = "Book the next mock"
OFFER_TEXT = "PLACEHOLDER: the client's offer for the next mock goes here."


def redirect_address() -> str | None:
    """Where all mail goes in test mode, or None when live."""
    if SEND_ALL_TO.upper() == "OFF":
        return None
    return SEND_ALL_TO or DEV_EMAIL


# --- Ops ---------------------------------------------------------------------
# Hostname the dashboard is served on; POSTs from any other origin are refused (CSRF).
PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "")
SEND_DELAY_SECONDS = 2.0   # pause between emails in "Email all ready" (Gmail rate limits)
LOG_FILE = DATA_DIR / "audit.log"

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
