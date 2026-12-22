# MarkSense: production runbook (Strive to Thrive)

**Hard deadline: Sunday 20 December, 10:00 Perth time.** The free GATE mock (Years 4 and 5,
Canning Vale) runs that morning. Sheets must be **printed by Saturday 19 Dec**, so the system has to
be live, tested and signed off by **Thursday 17 Dec** at the latest. Delivery on the 20th is too late.

Confirmed: 3 sections × 35 questions, options **A–D**, sender `admin@strivetothrive.com.au`,
logo and colours (navy `#002C45`, orange `#F8943A`, yellow `#F5B731`).
Still open: answer keys and skills (due tomorrow), student list and tutor logins (due tomorrow),
**band thresholds** (not answered).

---

## 0. Ask the client today (items that block you)

1. ~~Band thresholds~~ **Confirmed 2026-12-09:** each of RC, QR, AR = correct ÷ 35 × 100; Writing out of
   100 by hand; no negative marking, blank = 0; Likely well prepared 245+, Some improvement needed 220–244, Developing 200–219, Building foundations under 200 (out of 400). Writing = 5 criteria, each out of 20, entered on the check page.
2. **Email** goes through Brevo (see §3). She needs a Brevo account with strivetothrive.com.au authenticated.
3. **Walk-ins on the 20th.** It is a *free* mock, so expect children who are not on any list.
   Ask her to close registration on **Friday 18 Dec** so you can print personalised sheets.
   Walk-ins get a blank sheet and a new ID at check-in (see section 5).
4. Is the 20 Dec paper **Mock 1** of the 10? What are the dates of the other nine?

## 1. Repo hygiene (30 min)

- [x] `git init`, first commit, push to a **private** repo (github.com/Tirth0019/marksense). Tag every deploy (`v1.0.0`, `v1.0.1` …).
- [ ] `main` is what runs in production. Make changes on a branch, test locally, merge, then deploy.
- [ ] Never commit `students.csv`, `data/` or `.env` (already in `.gitignore`).
- [x] Exact versions pinned in `requirements.lock` (Python 3.12, same as Ubuntu 24.04). Deploy with
      `pip install -r requirements.lock`. Regenerate it whenever `requirements.txt` changes.
- [ ] Run the tests before every merge to `main`: `python -m unittest discover -s tests -t tests` (all must pass).

## 2. Content (when her files arrive)

Her question bank (`question_id,section,paper,question,answer,unit,topic,subtopic,skill,difficulty,steps,format`)
goes in through `tools/import_bank.py`. Which paper is in which mock comes from a small mapping CSV
(copy `mocks_template.csv`: `mock,title,date,RC,QR,AR`, one paper name per section, empty = not marked yet).
```bash
python3 tools/import_bank.py --mocks mocks.csv question_bank_READING.csv --dry-run   # check only
python3 tools/import_bank.py --mocks mocks.csv question_bank_READING.csv            # writes answer_keys/
python3 tools/validate_keys.py                     # errors must be 0; WARN = a section not mapped yet
```
The bank keeps unit (passage), topic, subtopic, difficulty, steps and format in each key; the
correction sheet shows the passage. Nothing is written if any row has a problem, and existing keys
are only replaced with `--force`. Never commit the bank or `answer_keys/*.json`.
Checked 2026-12-09: Reading (10 papers), QR (Papers 1–9) and AR (Paper 1) import with no errors.
- [x] **Mock 1 imported** (v0.4.0): Reading Paper 1 + QR Paper 1 + AR Paper 1, 2026-12-20 (`mocks.csv`).
      Later mocks wait for AR Papers 2–10, QR Paper 10 and the dates. A mock with no date is allowed:
      mocks are then ordered by number, and an undated mock is never announced in an email.
      On the server: copy the bank CSVs to `/tmp`, then
      `sudo -u marksense venv/bin/python tools/import_bank.py --mocks mocks.csv /tmp/question_bank_*.csv`
      (add `--force` to replace an existing mock), then delete the copies in `/tmp`.
- [x] Parent report = her generator (v0.5.0), in `report_engine/`. Her `config/tips.csv` is the skill list and the
      tips (20 skills); `skills.json` and my DRAFT tips are retired. Her WhatsApp answers override her zip:
      4 bands, Writing required, cut-offs hidden (`SHOW_CUTOFFS`, off since 18 Dec), Classic template (`REPORT_STYLE=simple`, the default since 15 Dec), her skill levels in `rules.py`.
- [ ] **Her banks on the server**: copy `question_bank_READING.csv`, `_QR.csv` and `_AR.csv` into
      `/opt/marksense/report_engine/banks/` (`chown marksense`). Not in git. `go_live_check.py` checks
      every mock's key against them question by question; a build refuses a mismatch. When a bank changes,
      re-import the keys **and** copy the bank.
- [x] Scoring confirmed (`SCORING_CONFIRMED = True`). The split is settings only: `SECTIONS[*]["marks"]`, `WRITING`.
- [ ] Sample for sign-off: `python tools/sample_report.py` runs her 6 sample students through the real
      pipeline (exporter → her engine) and writes their reports + correction sheets to `samples/`
      (not in git: they contain real answers). It also checks the exporter reproduces her sample CSV exactly.
- [ ] `students.csv`: 3-digit unique IDs (101-899), valid parent emails, **Year** = "Year 4" or "Year 5" (required:
      printed on the report). Import CSVs need a `year` column (4, 5, Y5 or Year 5).
- [x] Bands confirmed. `settings.BANDS` and `report_engine/config/score_bands.csv` must agree (a test checks).

## 3. Server (Day 2, about 3 hours)

DigitalOcean droplet, **Sydney**, Ubuntu 24.04 (stay on 24.04: ignore the `do-release-upgrade` offer).
Live: `170.64.218.72` (1 GB RAM + 2 GB swap, $6/month). Your laptop: `ssh marksense`
(key `~/.ssh/marksense_ed25519`). If swap is busy on mock day, resize the droplet to 2 GB (same IP).

```bash
# from your laptop
scp deploy/server_setup.sh marksense:
ssh marksense 'bash server_setup.sh git@github.com:Tirth0019/marksense.git'   # stops, prints a deploy key
#   add it read-only: gh repo deploy-key add key.pub --repo Tirth0019/marksense --title marksense-droplet
ssh marksense 'bash server_setup.sh git@github.com:Tirth0019/marksense.git'   # run again: installs
```
The script adds 2 GB swap, locks SSH to keys only, turns on the firewall and automatic security
updates, installs Caddy from its official repo, clones the private repo with a read-only deploy key
(as the `marksense` user), sets the timezone to Perth, installs the app as a systemd service and
adds the nightly backup cron job. It is safe to re-run.

Then:
- [x] Server set up 2026-12-09 (`v0.2.0` + setup fixes): 38 tests pass on the server, reboot-safe.
- [x] `/etc/marksense.env`: test mode (`SEND_ALL_TO` empty, `DEV_EMAIL` = your address), `PUBLIC_HOST` set.
      `GO_LIVE_USERS` (default `shivanshi`) = the logins that see the "Start emailing parents" switch.
- [x] `/etc/marksense.env` switched to Brevo variables (v0.3.0): `SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=587`,
      `MAIL_FROM`, `MAIL_FROM_NAME`, `REPLY_TO`, `SERVICE_MODE=active`, `SERVICE_CONTACT`.
- [x] `SMTP_USERNAME` / `SMTP_PASSWORD` added 2026-12-09; SMTP login tested OK. **`SMTP_PORT=2525`**: DigitalOcean
      blocks outgoing 587 and 465 (connections time out), Brevo's 2525 works with STARTTLS.
      Her key was shared over WhatsApp: ask her to make a fresh Brevo SMTP key after the 20th and delete the old one.
- [ ] One test email in test mode: SPF, DKIM and DMARC PASS in Gmail "Show original", lands in the inbox, PDF attached.
- [x] Her DNS: **A record** `marks` → `170.64.218.72` (live; Let's Encrypt certificate issued, auto-renews).
- [x] `/etc/caddy/Caddyfile` from `deploy/Caddyfile` (HTTPS only). Edit it, then
      `sudo -u caddy caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy`.
      Validate **as the caddy user**: run as root it creates a root-owned log file and the reload fails.
- [x] Sign-in page (v1.0.0) replaced Caddy's pop-up login. Logins `admin`, `shivanshi` and `helpdesk` kept
      their passwords (moved from `/root/marksense-logins.txt`, which still holds them: root only).
- [ ] Add a tutor, change or reset a password (at least 10 characters; signs that person out everywhere):
      `cd /opt/marksense && sudo -u marksense venv/bin/python tools/set_password.py NAME`.
      `--remove` takes a login away, `--list` shows the names. Passwords are stored hashed in
      `data/users.json`; nobody can read one back, so a forgotten password is reset, not looked up.
- [ ] Copy `students.csv` and `answer_keys/` to `/opt/marksense` (banks: see §2), then
      `chown -R marksense:marksense /opt/marksense`.
- [ ] Turn on **DigitalOcean Backups** for the droplet (Droplet → Backups → Enable) as a second copy. Only you can do this in the panel.

**Verify:** HTTP redirects to HTTPS. Any page without signing in goes to `/login`. A wrong password says so;
8 wrong in 15 minutes locks that name and address out for 15 minutes.
`systemctl restart marksense` and a full `reboot` both bring the site back by themselves.

## 4. Monitoring (20 min, free)

- [ ] UptimeRobot (free): a keyword monitor on `https://marks.strivetothrive.com.au/healthz` (keyword `"ok":true`,
      no login needed), alerting your phone and email. It catches the site going down, a full disk and an expired certificate.
- [ ] Each morning of a mock day: `journalctl -u marksense --since today | grep -i error`.
- [ ] `data/audit.log` records every upload, review, discard and send, with the tutor's login name.
      This is your answer to "who sent that?".

## 5. Mock-day operations (the process the code is built around)

Staff guide: **Dashboard → Mock-day guide** (`/guide.pdf`, one page: printing, photos, the five
steps, statuses, what to do if email fails, who to contact). Set `SERVICE_CONTACT` so it names you.

**Friday before (T-2)**
```bash
python3 tools/print_personalised.py --batch "Year 4"   # name printed, ID pre-bubbled
python3 tools/print_personalised.py --batch "Year 5"
python3 make_sheet.py                                  # 20 blank sheets for walk-ins
# or from the website: Students -> a student -> "Print sheet", and "Download blank sheet"
python3 tools/go_live_check.py                         # no FAIL; WARN for live mode is fine until she switches it on
```
Print at **100% / Actual size**, one-sided. Pre-bubbled IDs remove the most common real-world error:
children bubbling their ID wrongly.

**Walk-ins:** at the desk, the tutor taps **Students → + Add student** (the next free ID is filled in),
then prints their sheet from the student page, or writes and bubbles that ID on a blank sheet.
An unknown ID on a scanned sheet also offers **"Add as a new student"** on the review page.

**After the test:** tutors photograph sheets on the desk by the window, all four corners in view,
and upload in batches of 10–20. Statuses: **Needs review / Uploaded → Verified → Approved → Sent**.
Nothing is ever sent automatically.
1. On **Scan**, open each sheet (**Fix** for Needs review, **Check** for Uploaded). The page shows the
   photo and **every** answer; blank, multiple and unclear ones are highlighted. Compare, correct,
   enter the Writing mark if you have it, and press **Save and mark verified**.
2. On **Reports**, enter any missing **Writing** marks. The parent reports are built **for the whole mock at
   once**, when every sheet is checked and has its Writing mark (a card on Reports says what is still missing;
   about a second per student). Any later change marks them out of date and they rebuild by themselves.
   Preview the report, correction sheet and email, then **Approve**. **Approve all** approves only
   Verified reports that have a Writing mark. Changing answers after approval sends the sheet back to
   Uploaded; changing the Writing mark sends it back to Verified.
3. Send one approved report to yourself first. **Download all (ZIP)** gives every report and
   correction sheet for the mock (for printing or her records).
4. Press **Email approved**. Only Approved reports go. It runs in the
   background and pauses 2 s between emails. Both parent emails get the same message.
   Refresh to watch progress. Failures show in red and can be resent one by one.

Keep the paper sheets for at least 4 weeks. They are the evidence if a parent disputes a mark.

## 6. Go-live gate (all must be true)

- [ ] `tools/compare_to_pattern.py` reports **zero silent errors** on her 5 sample sheets plus your 10 hard photos.
- [ ] `tools/go_live_check.py` reports no FAIL.
- [x] Email offer line and "Book the next mock" button left out (v0.5.2): `ENROL_URL` / `OFFER_TEXT` are empty.
      If she sends her link and offer, add `ENROL_URL=...` and `OFFER_TEXT="..."` (quoted) to
      `/etc/marksense.env` and `sudo systemctl restart marksense`. No release needed.
- [ ] Tested on real phones: print `tools/make_patterns.py` sheets, fill them, photograph with an iPhone
      and an Android, upload **from the phone**, and `compare_to_pattern.py` prints PASS. Check the
      review page with a real scan on a phone.
- [ ] She has signed off the sample report (C12) and given written OK to email parents (C13).
- [ ] A restore from last night's backup has been tested.
- [x] Deploy and tag **v1.0.0** (2026-12-10). **Code frozen** until Tirth is back: no deploys. Env changes
      (`/etc/marksense.env` + restart) and logins (`tools/set_password.py`) need no release.
- [x] Band rule decided (2026-12-10, not waiting on her): bands are judged on the total **as printed**
      (rounded), so 244.6 prints 245 and is Likely well prepared.
- [ ] She switches parent emails on herself: log in as `shivanshi` → **Settings → Parent emails** → type
      `START EMAILING` → **Start emailing parents**. It is recorded in `audit.log` (`go-live`), survives
      restarts and deploys (`data/live_mode.json`), and **Stop emailing parents** turns it back off.
      This replaces `SEND_ALL_TO=OFF`, which no longer does anything.

## 7. Deploying a change later

```bash
ssh SERVER
cd /opt/marksense && sudo -u marksense git fetch --tags && sudo -u marksense git checkout v1.x.y   && sudo -u marksense venv/bin/pip install -r requirements.lock
sudo systemctl restart marksense && curl -su admin https://marks.strivetothrive.com.au/healthz
```
Before every deploy: all tests pass locally, the release is tagged, and `/healthz` answers after the restart.
Never deploy on a mock day. If something breaks: `git checkout <previous tag>` and restart.

### Service mode (agreed with the client in writing, visible to her, never hidden)

`SERVICE_MODE` in `/etc/marksense.env`, then `systemctl restart marksense`. Each change is written to `data/audit.log`.

| Value | Effect |
|---|---|
| `active` | Normal |
| `readonly` | View and download only. Uploads, edits and emails are refused, and a banner says "Account on hold, please contact `SERVICE_CONTACT`" |
| `paused` | Every page shows a polite "Service paused" notice with `SERVICE_CONTACT`. Data is untouched; `/healthz` still works |

A typo in the value means `readonly`, never `active` and never a lock-out.

## 8. Incident playbook

| Symptom | First move |
|---|---|
| Site down | `systemctl status marksense caddy`, then `journalctl -u marksense -n 100` |
| Many "Retake photo" | Usually lighting or a corner out of view. Show tutors the photo guide again |
| A parent disputes a mark | Open the result: photo, flattened sheet, fill %, any tutor override and who made it (`audit.log`). Correct the answer, then **Resend** |
| Wrong answer in a key after reports went out | Fix the bank, re-import the key (`--force`) **and** copy the bank to `report_engine/banks/`, run `go_live_check.py`. Reports rebuild; resend the affected ones with a short note. Earlier sent PDFs stay under `data/reports/<test>/sent/` |
| Emails in spam | She marks the first one "not spam" and adds the address to contacts; ask parents to do the same |
| Email login fails | Create a new SMTP key in Brevo, update `SMTP_PASSWORD` in `/etc/marksense.env`, then restart |

## What makes this "smooth" (already in the code)

- **No silent misreads:** unclear bubbles are flagged, never guessed. Same rule for the student ID.
- **Duplicates caught:** a second sheet for the same student and test goes to review.
- **Sent is final:** a report cannot be quietly edited after sending. A correction means a resend,
  and an exact copy of every PDF sent is kept.
- **A report only shows mocks up to its own date**, so a resent Mock 3 report never shows Mock 4.
- **Bulk send is safe:** runs in the background, a double click won't send twice, it is throttled,
  skips opted-out families, and records failures.
- **Uploads don't block anyone:** the reader runs in a worker thread, so ten tutors can upload together.
- **CSRF protection:** POSTs are only accepted from the dashboard's own pages.
- **Test mode is the default:** parents only receive mail after the admin login switches parent emails
  on in Settings (typed confirmation, audited). In test mode with no test address, nothing is sent at all.

## Online results: Testmoz (from 22 Dec 2026)

Some students sit a paper online. **Reports -> choose the mock -> Online results (Testmoz)**: choose the
subject (Testmoz files don't say), upload that subject's Testmoz results CSV, check the table, Save.
Every row is marked against that subject's answer key and must give exactly Testmoz's own points, so a
wrong subject or a Testmoz test in a different question order is refused (nothing saved). Names are
matched to the student list ("Mahi.B" -> Mahi Bhargava); unknown names can be added as new students.
One sheet per student per mock: an online subject goes into the student's scanned sheet (replacing that
section; refused by default if the paper section has answers) or into an online-only sheet, which is
Verified automatically once all three subjects are in. Then it is an ordinary sheet: scaled tables,
reports and emails as usual. Files kept in `data/online_results/<test>/files/` (backed up with data/).
Code: `online_import.py`, routes in `app.py`, `templates/online_upload.html`, tests `tests/test_online_results.py`.

## Scaled scores (Mock 1 Reading only, from 20 Dec 2026)

Client: Mock 1 Reading is reported on her raw -> scaled table, `report_engine/config/score_scaling.csv`
(mock, section, correct, scaled /100; her points 35->100, 34->92, 33->86, 32->80, 31->75, 30->71, 28->64,
25->55, 20->42, 15->30, straight lines between, 0->0). Every other mock and section stays % right. The
report, email, bands, correction sheet and screens all use it (`load_scaling()` in generate_report.py,
`marking.scaling()`). To scale another paper, add its rows; to stop, delete them. Reports rebuild themselves.

## Reports are built per student (from 20 Dec 2026)

Client: a student's report is built as soon as **their** sheet is checked and has its Writing mark. A sheet
that isn't ready (unchecked, no Writing mark, no year, off the list, or two sheets for one student) is listed
on the Reports page as "Not in the reports yet" and never holds up anyone else. Reports show **no class
averages** (`SHOW_CLASS = False` in `report_engine/rules.py`). Code: `split()` in `parent_reports.py`.

## Writing: the centre's own reports (from 20 Dec 2026, any mock)

The centre marks Writing in ChatGPT (her "GATE Writing Assessment & Reporting Guide") and sends one
report per student, Word (.docx) or PDF. On the website: **Reports -> choose the mock -> Upload Writing
reports**, select all the files, check the matches in the table (change a student, or "Don't save"),
press **Save**. One student's report can also be uploaded or removed on that sheet's check page.
A saved report's score is the Writing mark; the report becomes the Writing pages of the parent report
(after the 3 priorities, before the weekly plan, which gets a Writing task). A student without one keeps
the rubric boxes. Saving or removing a report un-approves an Approved sheet; an emailed one can't change.
Files: `data/writing_reports/<test>/<student_id>.json` + `originals/` (backed up with data/).
Code: `writing_import.py`, routes in `app.py`, `templates/writing_upload.html`,
`writing_report_pages()` in `report_engine/simple_report.py`. Tests: `tests/test_writing_upload.py`.

Deploying this the first time: `pip install python-docx pdfminer.six` in the server venv (both in
requirements.txt; regenerate requirements.lock on the Mac), restart. Command-line alternative:
`sudo -u marksense venv/bin/python tools/import_writing_reports.py --test mock_test_1 /tmp/writing/* --dry-run`.
A PDF must be saved from Word/ChatGPT (has text); a scanned or photographed PDF can't be read.
