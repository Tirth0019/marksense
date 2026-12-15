# MarkSense

Mock-test OMR marking and parent reports: phone photo → marked sheet → PDF report → email.

## Stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 (dev and server) | OpenCV, PDF and email all mature in one language |
| Web | FastAPI + Jinja2 templates, plain CSS | Server-rendered pages, no JS build step, works on a phone browser |
| Vision | OpenCV (headless on server) + NumPy | Corner detection, perspective warp, bubble fill ratio |
| Photos | Pillow | JPEG/PNG only (checked by content), EXIF rotation, resizing |
| PDF | ReportLab (sheet + report), Matplotlib (progress chart) | Exact mm control for the printed sheet |
| Storage | JSON + CSV files under `data/` | ~1,000 small files at this scale; one `tar` command backs it all up |
| Email | Gmail SMTP + app password | Sends from the client's own address |
| Hosting | Ubuntu 24.04, systemd, Caddy | Caddy gives automatic HTTPS; the app has its own sign-in page |
| Logins | `auth.py`, stdlib scrypt | Hashed passwords in `data/users.json`, signed session cookie, lock-out after repeated wrong passwords |

## Layout

```
app.py            web routes: dashboard, scan, review, students, reports, settings
settings.py       branding, test shape, reader thresholds; secrets from env only
layout.py         sheet geometry in mm, shared by make_sheet.py and omr_reader.py
make_sheet.py     draws omr_sheet.pdf (and pre-filled test sheets)
image_io.py       JPEG/PNG check, EXIF rotation, resize
omr_reader.py     find corners → warp → fill ratios → answer / blank / FLAGGED
marking.py        scores, skill gaps, progress across mocks
parent_reports.py exporter (checked sheets -> her responses format) + whole-mock report builds
report_engine/    the centre's own report generator (3-page parent PDF), her config/ CSVs and logo;
                  banks/ holds her question banks (copied by hand, never in git); see its README_DEVELOPER.md
corrections.py    correction sheet PDF (staff only: in the ZIP, never emailed)
mailer.py         Gmail sending, test-mode redirect, unsubscribe header
storage.py        students.csv, answer_keys/*.json, data/results/*.json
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
python -m unittest discover -s tests -t tests            # 111 tests, never touches real data
```

Report flow: **Needs review / Uploaded → Verified (a person checked every answer) → Approved
(needs the Writing mark) → Sent**. Only Approved reports are emailed, and only when someone presses
Send or Email approved. Preview the email itself at `/reports/<test>/<upload>/email`.

Parent report: the centre's generator in `report_engine/`. `parent_reports.py` exports a mock's checked
sheets in her `responses_TEMPLATE.csv` format (also downloadable as Responses CSV) and builds **every report
of the mock together**, once every sheet is checked and has its Writing mark, so class averages match on
every report. It runs in a background thread (about 1 s a student). A fingerprint of every input
(answers, Writing marks, names, years, engine, config, banks) is stored with the build: a report whose
inputs changed is never previewed, zipped or sent until it is rebuilt. Her bank is checked question by
question against the imported answer key before a build. School cut-offs are on (`SHOW_CUTOFFS`). The template is `REPORT_STYLE` (default `simple`, the Classic report the client approved on 15 Dec).

Scoring: each section's marks and the hand-entered Writing mark come from `settings.py`
(`SECTIONS[*]["marks"]`, `WRITING`), so the 400 split is a settings change. Answer keys come from her
question bank via `tools/import_bank.py` (see PRODUCTION.md §2).

The email sign-off is `EMAIL_SIGN_OFF` in `settings.py`. The enrolment link and offer line come from
`ENROL_URL` and `OFFER_TEXT` in `/etc/marksense.env` (restart to apply); empty leaves the line and the
"Book the next mock" button out of the email.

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
| 1.6 tips | `report_engine/config/tips.csv` (also the master skill list) |
| 1.7 students | `students.csv` (`opt_out` column) |
| 1.8 patterns | `tools/make_patterns.py 5` |
| 2.1–2.3 server | `deploy/server_setup.sh`, `deploy/marksense.service` |
| 2.4 HTTPS + login | `deploy/Caddyfile`, `auth.py`, `tools/set_password.py` |
| 2.5 phone photos | `image_io.py` |
| 2.6 backups | `deploy/backup.sh` |
| 2.7 email | `mailer.py`, "Email all ready" skips `opt_out` |
| 3.1 gate | `tools/compare_to_pattern.py mock_test_1` (must print PASS) |
| 3.3 tuning | `FILL_BLANK`, `FILL_MARKED`, `MIN_GAP` in `settings.py` |
| 3.4 progress | `marking.progress()`, `templates/student.html` (her report's progress page: backlog, from Mock 2) |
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
Bands from the client (v1.1, December 2026): Likely well prepared 245+, Some improvement needed 220–244, Alright, but needs
significant improvement 200–219, Developing under 200 (`BANDS_OUT_OF = 400`), judged on the total as printed (rounded).
v1.1 report: 4 pages in her palette; Writing = 5 criteria from `report_engine/config/writing_rubric.csv`; skill
descriptions and the weekly plan in `skill_descriptions.csv` and `weekly_plan.csv` (drafts for her approval).
Scoring confirmed: RC, QR, AR each correct ÷ 35 × 100, Writing out of 100 by hand, total 400.
Her report engine (v0.5.0) with her WhatsApp answers: 3 bands, Writing required, cut-offs hidden,
skill levels Strong 70%+ / Developing 45–69% / Needs focus under 45% (min 3 questions, `report_engine/rules.py`).
Backlog: progress across mocks on the report (her "from the 2nd mock" metrics), needed from Mock 2.
