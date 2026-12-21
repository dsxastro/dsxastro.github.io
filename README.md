# DISCO / DSX — batch verification setup

All public entries remain candidates until verified. The scientific threshold/schema are unchanged. **The queue itself is now a restricted Google Sheet, not a public Git-tracked CSV.** This avoids rewriting a growing queue file on every form submission. The public repository contains `catalogue.csv` and `decisions.csv` only.

## Architecture

```text
Google Form
  └─ spreadsheet submit trigger (Apps Script door)
       ├─ validates consent, names and coordinates
       ├─ one Gaia DR3 TAP cone check (3 arcsec)
       ├─ adds a private Queue row; emails “received, processing”
       └─ no ZTF query and no per-submission GitHub commit

Private Google Sheet ── atomic LockService lease ──┬─ GitHub Actions every 15 min
                                                   │    ├─ claim <=50 rows
                                                   │    ├─ verify with <=3 worker threads
                                                   │    └─ one commit: catalogue.csv + decisions.csv
                                                   └─ Apps Script fallback if stale
                                                        └─ <=4-minute resumable slices

Apps Script email trigger polls public decisions.csv, joins seq to private Delivery tab,
claims each email at-most-once, then emails submitter or project reviewer.
```

### Data contracts and privacy

- `catalogue.csv` header remains exactly `seq,id,ra,dec,dip_depth,dip_duration,wise_excess,submitted_by,literature_discoverer,date,status`.
- `decisions.csv` header: `seq,status,reason,measured_values`. One latest decision per `seq`; measured values are JSON encoded within the CSV field.
- Queue data is in the private Sheet tab `Queue`, created by Apps Script. Its fixed columns are `seq,id,ra,dec,submitted_by,gaia_source_id,status,created_at,lease_owner,lease_until,attempts,precheck_status,precheck_reason,decision_status,decision_reason,measured_values,review_state,respondent_email,submission_key,ack_state`. This replaces the proposed `queue/queue.csv`; the queue is intentionally not public. It contains lease fields and the respondent email. The Actions claim response deliberately omits the email.
- `Delivery` is a private Sheet tab holding email recipients and delivery state. Neither tab should be shared publicly.
- `submitted_by` is First name + Last name only. No email address is written to any GitHub file.
- `seq` is assigned on form submission as `DSX-YYYY-NNNN`; numbers are not reused within the year, including for rejected/reviewed submissions.
- The old root/nightly workflow is removed. Use only `.github/workflows/verify.yml`.

### Verification and limits

The batch worker reuses `verify.py`; its five criteria, thresholds and status semantics remain unchanged. A transient HTTP 503 or timeout gets one retry after a two-second delay; other failures become `review` with the error measured in `measured_values`. A run accepts at most 50 queue rows. The workflow runs three parallel object verifications, leaving one slot for the single-object Apps Script fallback, so the intended combined ceiling is four in-flight verification objects/IRSA request paths. The worker's hard daily claim cap is 1,200; Apps Script fallback is capped at 80/day.

**The canonical Python verifier in GitHub Actions is the sole write authority for `catalogue.csv`; the Apps Script fallback is read-only with respect to scientific truth.** The fallback and human-review UI are not catalogue authorities: a reviewer-approved acceptance is also routed to `awaiting-canonical`. The fallback is a bounded JavaScript port and emits only provisional decisions. A fallback `accepted` becomes `provisional-accept` in `decisions.csv`, is marked `provisional:true` inside `measured_values`, remains in `awaiting-canonical` review, and is never emailed as accepted or written to `catalogue.csv`. When Actions returns, it claims every `awaiting-canonical` row and re-verifies it with `verify.py`; only that canonical result may update the catalogue. A provisional rejection remains a rejection for submitter messaging, is marked `provisional:true` for audit, and does not alter catalogue contents. Other fallback outcomes remain review/pending as applicable. Apps Script cannot run for 45 minutes in one execution: the fallback stops at four minutes and resumes on later 15-minute triggers. It is recovery capacity, not a 1,000/day substitute for Actions.

GitHub Contents API updates require a read for the current file SHA plus a conditional PUT; a conflict triggers a re-read/retry. GitHub Actions uses one Git commit for both public CSVs. The private Sheet lease claim is atomic under `LockService`; a lease lasts 90 minutes. A valid lease is never reclaimed. Expired work can be retried, while CSV upserts by `seq` and a 3-arcsecond positional check prevent duplicate catalogue rows.

Email uses **at-most-once** delivery: the private outbox row is changed to `sending` before Gmail is called. This prevents duplicate messages, but a crash after that marker and before Gmail acceptance can lose an email. Do not blindly reset `sending`; inspect Gmail Sent first, then manually mark `sent` or reset to `pending`. This is the unavoidable trade-off without a transactional/idempotent email API.

A single public `decisions.csv` grows continuously. GitHub/Apps Script file-size and API limits mean this file cannot grow forever at 1,000/day. Archive old decisions and adjust the email poller before it approaches the repository/API response limit; this implementation does not claim indefinite 1,000/day scaling.

### Failure modes and recovery

- **Action fails after claiming:** rows remain `processing` until `lease_until`. Do not edit them during a valid lease. After 90 minutes, the next claim may recover them. A rerun is safe: public files are upserted by sequence and email outbox keys are unique.
- **Fallback vs Actions race:** `LockService` serializes claim writes; a row with a valid lease is skipped. A stale worker cannot complete rows after ownership changes.
- **Git push/commit fails:** do not mark queue rows done. The lease expires; re-run Actions manually using **Actions → DISCO batch verification → Run workflow**. The next run re-reads current repository files and upserts results.
- **Email row stuck at `sending`:** inspect Gmail Sent and then manually update the private Delivery tab as described above; never reset automatically.
- **Review email:** YES/NO links contain `REVIEW_SECRET`, but GET only renders a confirmation page; the decision is applied on POST. If a link is invalid, check the Web App deployment URL and secret property.
- **Actions unavailable:** the fallback begins after a queued row is over two hours old or the latest repository commit is over two hours old. It processes only work without a live lease. After Actions return, manually run the workflow to drain backlog.
- **Gaia TAP unavailable/no source:** the source check failure is recorded as a precheck rejection; no ZTF requests are made for that row.

### Concurrency controls

- Workflow setting: `batch_verify.py --workers 3`; do not exceed 3 while the Apps Script fallback is enabled. Lower to 1–2 to reduce load. With fallback disabled, the batch can be raised to at most 4.
- One Action workflow at a time (`concurrency.group`), batch cap 50, daily claim cap 1,200.
- Apps Script fallback: one candidate at a time, 4-minute execution budget, 80/day cap, and 90-minute lease.
- IRSA retry: one retry per object for 503/timeouts only. To lower pressure, reduce worker count or batch cap; do not remove the cap or retry bound.

## Installation checklist — exact order

### 1. Prepare the Form and private spreadsheet

1. Open `https://forms.google.com` while signed into the project account → **Blank form**.
2. Add required fields: `RA (degrés)` (or `RA (degrees)`), `Dec (degrés)` (or `Dec (degrees)`), `Prénom`/`First name`, `Nom`/`Last name`, and a required single-option checkbox `Consentement`/`Consent`. Any non-empty consent answer counts as checked. Do not ask for a password.
3. Form **Settings → Responses** → enable **Collect email addresses**. Keep the response Sheet private.
4. Open **Responses → green Sheets icon → Create a new spreadsheet**. Note the spreadsheet ID from its URL.

### 2. Install Apps Script

5. In the response Sheet, click **Extensions → Apps Script**. Replace the editor contents with `apps_script.gs` and click **Save**.
6. In Apps Script, open **Project Settings (gear) → Script Properties → Add script property**. Add:
   - `SPREADSHEET_ID` — response Sheet ID
   - `PROJECT_EMAIL` — the private project/reviewer mailbox address (set only in Script Properties; do not paste into repository files)
   - `GITHUB_OWNER` — `dsxastro`
   - `GITHUB_REPO` — `dsxastro.github.io`
   - `GITHUB_BRANCH` — `main`
   - `GITHUB_TOKEN` — a fine-grained PAT for only this repo, **Contents: Read and write**
   - `WORKER_SECRET` — random secret of at least 32 characters
   - `REVIEW_SECRET` — separate random secret of at least 32 characters
7. Keep `const TEST = true`. In Apps Script, click **Triggers (clock) → Add Trigger**. Choose `onFormSubmit`, source **From spreadsheet**, event type **On form submit** → **Save** and authorize.
8. Submit a test form response. Check **Apps Script → Executions → Logs**. In TEST mode, there is no queue write, email, GitHub commit, or verification; logs omit the respondent email.

### 3. Deploy the secured gateway/review Web App

9. Click **Deploy → New deployment → Select type (gear) → Web app**. Set **Execute as: Me** and **Who has access: Anyone**; the worker API still requires `WORKER_SECRET`, and review actions require `REVIEW_SECRET`. Click **Deploy** and authorize.
10. Copy the deployed URL ending in `/exec`. In **Project Settings → Script Properties**, add `WEB_APP_URL` with that value.
11. Keep the response Sheet and `Queue`/`Delivery` tabs private. The tabs are created on first use.

### 4. Configure GitHub Actions

12. In GitHub, open `https://github.com/dsxastro/dsxastro.github.io` → **Settings → Secrets and variables → Actions → New repository secret**. Add `DISCO_GATEWAY_URL` (the `/exec` URL) and `DISCO_WORKER_SECRET` (same value as the Apps Script property).
13. Upload/commit `.github/workflows/verify.yml`, `batch_verify.py`, `verify.py`, `catalogue.csv`, and `decisions.csv` at the repository root (workflow under `.github/workflows/`). Delete the obsolete `nuit.yml` workflow if it exists. Keep the repository's default branch `main`.
14. In **Settings → Actions → General → Workflow permissions**, allow read and write permissions. The workflow uses the automatically supplied `GITHUB_TOKEN`; do not create a `GITHUB_TOKEN` repository secret.
15. Open **Actions → DISCO batch verification → Run workflow**. While `TEST=true`, claim/complete operations are logged/no-op. Confirm the workflow does not create public rows.

### 5. Install periodic email and fallback triggers; enable production

16. In Apps Script, **Triggers → Add Trigger** for `sendDecisionEmails`, source **Time-driven**, type **Minutes timer**, interval **Every 15 minutes**. Repeat for `fallbackWorker`.
17. Ensure GitHub Actions scheduled workflow is enabled; cron is every 15 minutes. Use **Actions → Run workflow** for manual batches.
18. Only after auditing logs, confirming secrets, and checking the test spreadsheet, change `TEST` to `false` and save. The first live form submit performs Gaia TAP, queues privately, and acknowledges. Emails/commits are then real.
19. For a simulated crash test, claim rows, stop before completion, set their `lease_until` to a past timestamp in the private Queue tab, then run the next worker; it should reclaim them with a new owner. Never shorten a production lease while a worker may still be running.

### Secret handling

Never put PATs, `WORKER_SECRET`, or `REVIEW_SECRET` in code or Git. The PAT belongs only in Apps Script Script Properties; `WORKER_SECRET` is in Script Properties and GitHub Actions Secrets; GitHub Actions' built-in `GITHUB_TOKEN` is supplied by GitHub. Revoke/replace the PAT immediately if exposed. Configure repository permission `Contents: Read and write` only, with 90-day expiry where available.
