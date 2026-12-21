# Installation — exact click order (zero-prior-knowledge)

## Before you begin

You need a Google account that owns the private response spreadsheet, a GitHub account with write access to the target repository, and the repository name/branch. Keep the spreadsheet private. Do not put mailbox addresses, tokens, secrets, or respondent data in GitHub. This package intentionally contains no project-specific email addresses or credentials.

## 1. Create the private Form and response spreadsheet

1. Open `https://forms.google.com` and sign in to the project account.
2. Click **Blank form**. Add required questions for right ascension (RA), declination (Dec), first name, last name, and consent. Make consent required; add no password question.
3. Open **Settings → Responses** and enable **Collect email addresses**. The response spreadsheet and its Queue/Delivery tabs must remain private.
4. Click **Responses → green Sheets icon → Create a new spreadsheet**. In the spreadsheet URL, copy the long ID between `/d/` and `/edit`; this is `SPREADSHEET_ID`.

## 2. Put the gateway code in Apps Script

5. In the response spreadsheet, click **Extensions → Apps Script**.
6. In the script editor, select the starter code and delete it. Open the supplied `apps_script.gs` locally, select all, copy, and paste into the Apps Script editor. Click **Save**. Apps Script does not import `.gs` from this ZIP; copy/paste is required.
7. In Apps Script, click **Project Settings** (gear) → **Script Properties** → **Add script property**. Add these one at a time:
   - `SPREADSHEET_ID` = the ID copied in step 4.
   - `PROJECT_EMAIL` = the private project/reviewer mailbox address.
   - `GITHUB_OWNER` = GitHub account or organization owning the repository.
   - `GITHUB_REPO` = repository name.
   - `GITHUB_BRANCH` = branch used by the workflow (normally `main`).
   - `GITHUB_TOKEN` = fine-grained GitHub personal access token restricted to this repository, with **Contents: Read and write**. Never paste it into source code or GitHub files.
   - `WORKER_SECRET` = a newly generated random secret of at least 32 characters.
   - `REVIEW_SECRET` = a different newly generated random secret of at least 32 characters.
8. Add property `TEST` is controlled by the source constant. Leave `const TEST = true` for testing; do not change it yet.
9. Click **Triggers** (clock) → **Add Trigger**. Choose function `onFormSubmit`; event source **From spreadsheet**; event type **On form submit**; click **Save** and authorize the requested Google permissions.
10. Submit one test form response. Open **Apps Script → Executions** and inspect the log. In TEST mode there must be no Queue write, email, GitHub commit, or verification. Confirm the respondent mailbox is not in logs.

## 3. Deploy the Apps Script Web App

11. In Apps Script, click **Deploy → New deployment**. Click the gear beside **Select type**, choose **Web app**.
12. Set **Execute as: Me** and **Who has access: Anyone**. The web app's worker endpoint requires `WORKER_SECRET`; review actions require `REVIEW_SECRET`. Click **Deploy** and authorize.
13. Copy the URL ending `/exec`. Return to **Project Settings → Script Properties** and add `WEB_APP_URL` = that URL.
14. Confirm the response spreadsheet is private. `Queue` and `Delivery` tabs are created on first use. Do not share them publicly.

## 4. Put the canonical verifier and workflow in GitHub

15. In GitHub, open the target repository. At its root, upload these package files: `verify.py`, `batch_verify.py`, `catalogue.csv`, and `decisions.csv`.
16. In GitHub, create directories `.github/workflows/` if absent. Upload `verify.yml` into `.github/workflows/verify.yml` (the source package path is `.github/workflows/verify.yml`).
17. Upload `README.md`, `INSTALL.md`, `CHANGELOG.md`, `MANIFEST.txt` only if desired. Do not upload the package ZIP as a substitute for extracting the files. Do not upload tests or schema files unless you want them in the repository.
18. Open **Settings → Secrets and variables → Actions → New repository secret**. Add `DISCO_GATEWAY_URL` = the `/exec` URL from step 13; add `DISCO_WORKER_SECRET` = exactly the `WORKER_SECRET` value from step 7.
19. Open **Settings → Actions → General → Workflow permissions** and allow read/write repository contents. The workflow uses GitHub's automatically provided `GITHUB_TOKEN`; do not create a token named `GITHUB_TOKEN`.
20. Check **Actions** and ensure the workflow named **DISCO batch verification** is enabled. Its schedule is every 15 minutes.

## 5. Configure and test periodic Apps Script triggers

21. In Apps Script, click **Triggers → Add Trigger**. Choose `sendDecisionEmails`, source **Time-driven**, type **Minutes timer**, interval **Every 15 minutes**; save and authorize. Add a second trigger for `fallbackWorker` with the same schedule.
22. Keep `TEST=true`. In GitHub, open **Actions → DISCO batch verification → Run workflow**. Confirm it claims no production data and makes no public catalogue writes. The gateway test mode must make claim/complete operations no-op.
23. Run the GitHub-package tests from the extracted folder (Python 3.10+, NumPy, and pytest required): `python -m pytest -q`; then `python -m py_compile verify.py batch_verify.py`. Apps Script-specific simulations and syntax checks are intentionally excluded from this GitHub-only package because its source is reserved for Package B.
24. Review the architecture, privacy notes, recovery process, and limitations in `README.md` and `docs/BORDERLINE.md`. Verify your public repository contains no secrets, mailbox addresses, personal data, or respondent emails.

## 6. Enable production only after review

25. In the Apps Script editor, change `const TEST = true` to `const TEST = false`; click **Save**. Confirm the web app deployment uses the saved version (manage deployments and edit/deploy a new version if required).
26. Submit a controlled real test candidate. Confirm the private Queue row is created and acknowledgement is sent. Confirm Actions performs canonical verification; only an Actions canonical `accepted` result may add a row to `catalogue.csv`.
27. To exercise crash recovery only in a test spreadsheet, claim a row, stop before completion, then set its `lease_until` to a past timestamp and run the next worker. Confirm the old owner cannot complete after a new owner claims it. Never expire a production lease while its owner may still be running.
28. Confirm decision emails and fallback behavior. A fallback acceptance must appear as `provisional-accept`, with `provisional:true` in `measured_values`, remain `awaiting-canonical`, and not appear in `catalogue.csv`. After Actions resumes, the row must be re-verified by `verify.py` before any catalogue write.

## What to paste where

- `apps_script.gs` → Apps Script editor, replacing all starter code (step 6).
- `verify.py` → GitHub repository root (step 15).
- `batch_verify.py` → GitHub repository root (step 15).
- `.github/workflows/verify.yml` → GitHub repository `.github/workflows/verify.yml` (step 16).
- `catalogue.csv`, `decisions.csv` → GitHub repository root (step 15).
- Script Properties in step 7 and `WEB_APP_URL` in step 13 → Apps Script **Project Settings → Script Properties**. These are typed property values, not pasted into source.
- `DISCO_GATEWAY_URL`, `DISCO_WORKER_SECRET` → GitHub **Actions repository secrets** (step 18).

The ZIP itself is for download/extraction. Apps Script cannot be installed by uploading the ZIP; paste the complete contents of `apps_script.gs` as directed above.
