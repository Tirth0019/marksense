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
SECTIONS = [
    {"code": "RC", "label": "Reading Comprehension"},
    {"code": "QR", "label": "Quantitative Reasoning"},
    {"code": "AR", "label": "Abstract Reasoning"},
]
QUESTIONS_PER_SECTION = 35
OPTIONS = ["A", "B", "C", "D"]               # confirmed by client: 4 options
ID_DIGITS = 6
# Report total is "out of 300": each section scaled to this many marks.
MARKS_PER_SECTION = 100

# --- Overall rating bands (total out of 300) --------------------------------
# PROVISIONAL - the client has not confirmed these yet (item 4).
# go_live_check.py refuses to pass while BANDS_CONFIRMED is False.
BANDS_CONFIRMED = False
BANDS = [  # (minimum total, label, pill colour)
    (255, "Excellent", "#D9F5E3"),
    (210, "Good", "#DCEBFF"),
    (150, "Developing", "#FFF1C7"),
    (0, "Needs support", "#FDE2E1"),
]


def band_for(total: float, out_of: float = 300) -> tuple[str, str]:
    scaled = total * 300 / out_of
    for minimum, label, colour in BANDS:
        if scaled >= minimum:
            return label, colour
    return BANDS[-1][1], BANDS[-1][2]


# --- Reader thresholds (tuned on Day 3) --------------------------------------
# Fill ratio = share of dark pixels inside the bubble's inner circle.
FILL_BLANK = 0.18        # below this: clearly empty
FILL_MARKED = 0.45       # at or above this: clearly filled
# Anything between BLANK and MARKED is "ambiguous" -> flagged, never guessed.
MIN_GAP = 0.20           # top fill must beat runner-up by this much
MAX_LONG_SIDE = 3000     # shrink huge phone photos (step 2.5)

# --- Email (C9) --------------------------------------------------------------
GMAIL_ADDRESS = os.environ.get("GMAIL_ADDRESS", "admin@strivetothrive.com.au")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
# Google Workspace: smtp.gmail.com:465 (default). Microsoft 365: smtp.office365.com:587.
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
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

# --- Feature flags (step 4.1 scope trim) -------------------------------------
SHOW_TESTS_TAB = False   # paid add-on; keep hidden for delivery
