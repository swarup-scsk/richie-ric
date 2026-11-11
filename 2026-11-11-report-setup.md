# Automated portfolio report - setup

A GitHub Actions job emails you a PDF portfolio report before the UK open
(07:00 London) and before the US open (13:00 London), Monday to Friday, and
keeps each PDF as a private 14-day Actions artifact. Deterministic (no LLM):
a performance snapshot, concentration / drawdown / cash findings, and
plan-anchored buy/sell *considerations* (matched to your own stops, trims and
buy zones - observations, not advice).

Files: `report_data.py` (headless data), `build_report.py` (entry point +
gate), `render_report_pdf.py` (PDF), `send_report.py` (email),
`requirements-report.txt`, `.github/workflows/portfolio-report.yml`.

## One-time setup (on GitHub, ~10 min)

### 1. Add repository secrets
Repo → Settings → Secrets and variables → Actions → New repository secret.
Add each of:

| Secret | Value |
| --- | --- |
| `TRADING212_API_KEY` | your read-only T212 key |
| `TRADING212_API_SECRET` | your T212 API secret |
| `ENVIRONMENT` | `live` (optional; defaults to live) |
| `TRADING_PLAN_JSON` | the **entire contents** of your `trading_plan.json` (paste the JSON) |
| `GMAIL_APP_PASSWORD` | a Gmail app password for `swarupkkar@gmail.com` (see below) |

The two email addresses are set in the workflow file, not as secrets
(from `swarupkkar@gmail.com`, to `swarup001@gmail.com`). Change them there if
needed.

### 2. Create the Gmail app password
On the sending Google account (`swarupkkar@gmail.com`): turn on 2-Step
Verification, then Google Account → Security → App passwords → create one for
"Mail". Paste the 16-character value into the `GMAIL_APP_PASSWORD` secret. A
normal Gmail login password will not work for SMTP.

### 3. Test it before trusting the schedule
Repo → Actions → "Portfolio report" → Run workflow. Leave "Run now regardless
of the time gate" ticked. Within a couple of minutes you should get the email
and see the PDF under the run's Artifacts. If it fails, open the run logs; the
"Build and send report" step prints plain-English errors.

## How the schedule handles British Summer Time
GitHub cron is UTC only. The workflow fires at 06:00, 07:00, 12:00 and 13:00
UTC on weekdays; `build_report.py` checks the real `Europe/London` time and
only proceeds when it is exactly 07:00 or 13:00 there, exiting quietly on the
other runs. So the timing stays correct across the spring/autumn clock change.

## Notes
- The T212 key stored here is read-only; nothing in this job can trade.
- PDFs are never committed to the repo (git-ignored) - email + private
  artifact only.
- If Yahoo data is flaky on a given run, the snapshot, concentration-by-weight
  and drawdown still work (those come from Trading 212); only sector,
  geography and 52-week-high context would be partial.
- This reuses the same `portfolio_facts` engine and plan-matching logic as the
  Today page, so the report and the app agree.
