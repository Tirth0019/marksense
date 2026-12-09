# MarkSense

Mock-test OMR marking and parent reports: phone photo → marked sheet → PDF report → email.

## Stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 (dev and server) | OpenCV, PDF and email all mature in one language |
| Web | FastAPI + Jinja2 templates, plain CSS | Server-rendered pages, no JS build step, works on a phone browser |
| Vision | OpenCV (headless on server) + NumPy | Corner detection, perspective warp, bubble fill ratio |
| Photos | Pillow + pillow-heif | iPhone HEIC, EXIF rotation, resizing |
| PDF | ReportLab (sheet + report), Matplotlib (progress chart) | Exact mm control for the printed sheet |
| Storage | JSON + CSV files under `data/` | ~1,000 small files at this scale; one `tar` command backs it all up |
| Email | Gmail SMTP + app password | Sends from the client's own address |
| Hosting | Ubuntu 24.04, systemd, Caddy | Caddy gives automatic HTTPS + basic_auth login in a few lines |

## Layout

```
app.py            web routes: dashboard, scan, review, students, reports, settings
settings.py       branding, test shape, reader thresholds; secrets from env only
layout.py         sheet geometry in mm, shared by make_sheet.py and omr_reader.py
make_sheet.py     draws omr_sheet.pdf (and pre-filled test sheets)
image_io.py       HEIC → JPEG, EXIF rotation, resize
omr_reader.py     find corners → warp → fill ratios → answer / blank / FLAGGED
marking.py        scores, skill gaps, progress across mocks
report.py         parent PDF
mailer.py         Gmail sending, test-mode redirect, unsubscribe header
storage.py        students.csv, answer_keys/*.json, data/results/*.json
skills.json       master skill list → practice tip
templates/ static/
tests/            unittest suite (stdlib only): reader, scoring, routes, approval flow, email
tools/            csv_to_keys, validate_keys, make_patterns, compare_to_pattern,
                  print_personalised, go_live_check, seed_demo
deploy/           systemd unit, Caddyfile, env example, backup.sh, server_setup.sh
```

## Run locally

```bash
python3.12 -m venv venv && source venv/bin/activate      # Windows: py -3.12 -m venv venv
pip install -r requirements.lock                         # exact tested versions
cp students.example.csv students.csv
python3 make_sheet.py                 # -> omr_sheet.pdf
python3 tools/seed_demo.py            # LOCAL ONLY: 10 demo mocks + students
uvicorn app:app --port 8000              # restart after code changes (--reload is flaky on Windows)
python -m unittest discover -s tests -t tests            # 86 tests, never touches real data
```

Report flow: **Needs review / Uploaded → Verified (a person checked every answer) → Approved
(needs the Writing mark) → Sent**. Only Approved reports are emailed, and only when someone presses
Send or Email approved. Preview the email itself at `/reports/<test>/<upload>/email`.

Scoring: each section's marks and the hand-entered Writing mark come from `settings.py`
(`SECTIONS[*]["marks"]`, `WRITING`), so the 400 split is a settings change. Answer keys come from her
question bank via `tools/import_bank.py` (see PRODUCTION.md §2).

Email wording lives in `settings.py` (`EMAIL_SIGN_OFF`, `ENROL_URL`, `OFFER_TEXT`); the last two are
placeholders and `go_live_check.py` fails until they are replaced.

Email (Brevo SMTP relay, port 587 + STARTTLS): `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM`,
`MAIL_FROM_NAME`, `REPLY_TO`, `DEV_EMAIL`. `SERVICE_MODE` = `active` | `readonly` | `paused`.
Test mode is the default. Real parents only get mail after a `GO_LIVE_USERS` login (default `shivanshi`)
presses **Start emailing parents** on Settings (typed confirmation, audited, reversible).

## Plan step → file

| Step | Where |
|---|---|
| 1.2 secrets | `settings.py`, `deploy/marksense.env.example` |
| 1.3 branding | `settings.py` (CENTRE_*, BRAND_COLOUR, SECTIONS labels), `static/logo.png` |
| 1.4 sheet | `layout.py`, `make_sheet.py` |
| 1.5 keys | `tools/csv_to_keys.py keys.csv tests.csv`, `tools/validate_keys.py` |
| 1.6 tips | `skills.json` |
| 1.7 students | `students.csv` (`opt_out` column) |
| 1.8 patterns | `tools/make_patterns.py 5` |
| 2.1–2.3 server | `deploy/server_setup.sh`, `deploy/marksense.service` |
| 2.4 HTTPS + login | `deploy/Caddyfile` |
| 2.5 phone photos | `image_io.py` |
| 2.6 backups | `deploy/backup.sh` |
| 2.7 email | `mailer.py`, "Email all ready" skips `opt_out` |
| 3.1 gate | `tools/compare_to_pattern.py mock_test_1` (must print PASS) |
| 3.3 tuning | `FILL_BLANK`, `FILL_MARKED`, `MIN_GAP` in `settings.py` |
| 3.4 progress | `marking.progress()`, `report.py`, `templates/student.html` |
| 4.1 scope trim | `SHOW_TESTS_TAB = False` |

## Test the reader without a printer

```bash
python3 tools/make_patterns.py 1
python3 make_sheet.py --fill patterns/sheet_1.json --out tmp.pdf
pdftoppm -r 150 -png tmp.pdf tmp && python3 omr_reader.py tmp-1.png
```

## Before production

Read **PRODUCTION.md**: server setup, mock-day process, go-live gate, incident playbook.

Confirmed with the client: 3 × 35 questions, options A–D, sender admin@strivetothrive.com.au.
Bands from the client: Excellent 235+, Good 210–234, Developing below 210 (`BANDS_OUT_OF = 400`).
Scoring confirmed: RC, QR, AR each correct ÷ 35 × 100, Writing out of 100 by hand, total 400.
Still open: her approval of the DRAFT skill tips (parents never see the prefix).
