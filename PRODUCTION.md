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

1. **Band thresholds.** Propose these and ask her to reply "OK" or give changes:
   Excellent 255+, Good 210–254, Developing 150–209, Needs support below 150 (out of 300).
   Until she confirms, `go_live_check.py` fails on purpose.
2. **Is `admin@` on Google Workspace or Microsoft 365?** Run `dig MX strivetothrive.com.au`.
   - `google.com` in the result: create an app password (2-step verification must be on).
   - `outlook.com` in the result: Microsoft 365. Set `SMTP_HOST=smtp.office365.com`, `SMTP_PORT=587`.
     Her admin must enable "Authenticated SMTP" for that mailbox.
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

```bash
python3 tools/csv_to_keys.py keys.csv tests.csv   # her template -> answer_keys/*.json
python3 tools/validate_keys.py                     # must say "All keys valid"
```
- [ ] Every skill in the keys has a tip in `skills.json`. Draft the tips and send them for her approval (C5).
- [ ] `students.csv`: 6-digit unique IDs, valid parent emails, batch = "Year 4" / "Year 5" or her batch names.
- [ ] Edit `settings.BANDS` once she replies, then set `BANDS_CONFIRMED = True`.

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
- [ ] `/etc/marksense.env`: add `GMAIL_APP_PASSWORD` once she creates it, then `systemctl restart marksense`.
- [x] Her DNS: **A record** `marks` → `170.64.218.72` (live; Let's Encrypt certificate issued, auto-renews).
- [x] `/etc/caddy/Caddyfile` from `deploy/Caddyfile` with an `admin` login. The password is on the server
      only: `ssh marksense cat /root/marksense-logins.txt`.
- [ ] One line per tutor: `caddy hash-password`, add `name <hash>` under `basic_auth`, then
      `sudo -u caddy caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy`.
      Validate **as the caddy user**: run as root it creates a root-owned log file and the reload fails.
- [ ] Copy `students.csv`, `answer_keys/` and `skills.json` to `/opt/marksense`, then
      `chown -R marksense:marksense /opt/marksense`.
- [ ] Turn on the provider's **weekly snapshots** as a second backup copy.

**Verify:** HTTP redirects to HTTPS. A wrong password gets 401. `/files/...` asks for a login.
`systemctl restart marksense` and a full `reboot` both bring the site back by themselves.

## 4. Monitoring (20 min, free)

- [ ] UptimeRobot (free): a keyword monitor on `https://marks.strivetothrive.com.au/healthz` with a monitoring
      login, alerting your phone and email. It catches the site going down, a full disk and an expired certificate.
- [ ] Each morning of a mock day: `journalctl -u marksense --since today | grep -i error`.
- [ ] `data/audit.log` records every upload, review, discard and send, with the tutor's login name.
      This is your answer to "who sent that?".

## 5. Mock-day operations (the process the code is built around)

**Friday before (T-2)**
```bash
python3 tools/print_personalised.py --batch "Year 4"   # name printed, ID pre-bubbled
python3 tools/print_personalised.py --batch "Year 5"
python3 make_sheet.py                                  # 20 blank sheets for walk-ins
# or from the website: Students -> a student -> "Print sheet", and "Download blank sheet"
python3 tools/go_live_check.py                         # everything PASS except bands/live mode if pending
```
Print at **100% / Actual size**, one-sided. Pre-bubbled IDs remove the most common real-world error:
children bubbling their ID wrongly.

**Walk-ins:** at the desk, the tutor taps **Students → + Add student** (the next free ID is filled in),
then prints their sheet from the student page, or writes and bubbles that ID on a blank sheet.
An unknown ID on a scanned sheet also offers **"Add as a new student"** on the review page.

**After the test:** tutors photograph sheets on the desk by the window, all four corners in view,
and upload in batches of 10–20. Work the **Needs review** list to zero. Then:
1. On **Reports**, preview reports (PDF, and "Email" for the message itself) and press **Approve**
   on each one you're happy with. **Approve all** exists, but only after you've read a few.
   Any correction made after approving puts the report back to Ready.
2. Send one approved report to yourself first.
3. Press **Email approved**. Only Approved reports go; Ready ones never do. It runs in the
   background and pauses 2 s between emails. Both parent emails get the same message.
   Refresh to watch progress. Failures show in red and can be resent one by one.

Keep the paper sheets for at least 4 weeks. They are the evidence if a parent disputes a mark.

## 6. Go-live gate (all must be true)

- [ ] `tools/compare_to_pattern.py` reports **zero silent errors** on her 5 sample sheets plus your 10 hard photos.
- [ ] `tools/go_live_check.py` reports no FAIL (this includes replacing the placeholder `ENROL_URL` and
      `OFFER_TEXT` in `settings.py` with her wording, or setting them to `""`).
- [ ] Tested on real phones: print `tools/make_patterns.py` sheets, fill them, photograph with an iPhone
      and an Android, upload **from the phone**, and `compare_to_pattern.py` prints PASS. Check the
      review page with a real scan on a phone.
- [ ] She has signed off the sample report (C12) and given written OK to email parents (C13).
- [ ] A restore from last night's backup has been tested.
- [ ] Then set `SEND_ALL_TO=OFF`, run `systemctl restart marksense`, and tag the release.

## 7. Deploying a change later

```bash
ssh SERVER
cd /opt/marksense && sudo -u marksense git fetch --tags && sudo -u marksense git checkout v1.x.y   && sudo -u marksense venv/bin/pip install -r requirements.lock
sudo systemctl restart marksense && curl -su admin https://marks.strivetothrive.com.au/healthz
```
Never deploy on a mock day. If something breaks: `git checkout <previous tag>` and restart.

## 8. Incident playbook

| Symptom | First move |
|---|---|
| Site down | `systemctl status marksense caddy`, then `journalctl -u marksense -n 100` |
| Many "Retake photo" | Usually lighting or a corner out of view. Show tutors the photo guide again |
| A parent disputes a mark | Open the result: photo, flattened sheet, fill %, any tutor override and who made it (`audit.log`). Correct the answer, then **Resend** |
| Wrong answer in a key after reports went out | Fix the key, run `validate_keys.py`. Scores recompute; resend the affected reports with a short note. Earlier sent PDFs stay under `data/reports/<test>/sent/` |
| Emails in spam | She marks the first one "not spam" and adds the address to contacts; ask parents to do the same |
| App password revoked (password change) | Create a new one and update `/etc/marksense.env`, then restart |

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
- **Test mode is the default:** parents only receive mail after an explicit `SEND_ALL_TO=OFF`.
