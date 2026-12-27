# DORA Pipeline

A GitHub Actions-powered DORA metrics dashboard for Focus Bear, deployed to **Cloudflare Pages** with data stored in **Cloudflare R2**.

## Architecture

```
GitHub Actions cron (daily at 12:00 UTC)
  → Python scripts generate: dora.json, dora.sqlite, repo_summary*.csv
  → Upload data files to Cloudflare R2 (PRIVATE bucket — no public access)
  → Vite build (fetches data from /api/data/* at runtime)
  → Deploy to Cloudflare Pages (incl. functions/ Pages Function)
  → Cloudflare Access provides OTP email authentication

Browser → /api/data/dora.json
  → Cloudflare Access gate (OTP email) injects a signed JWT
  → Pages Function (functions/api/data/[file].ts) verifies the JWT
  → on success, streams the file from the PRIVATE R2 bucket binding
```

### Why a Pages Function instead of a public bucket?

The R2 bucket is **private** — its `r2.dev` public access is disabled. Data is
served only through the Access-gated Pages Function, which verifies the
Cloudflare Access JWT (`Cf-Access-Jwt-Assertion`) on every request before
touching R2. This means the raw data files are never reachable without passing
the OTP email gate — a frontend-only password would not provide that guarantee.

## Live Site

`https://dora-pipeline-cya.pages.dev` (protected by Cloudflare Access — OTP via email).
Cloudflare assigned the `-cya` subdomain; `dora-pipeline.pages.dev` is an old, unrelated site with no data.

## Required GitHub Secrets

Add these in **Settings → Secrets → Actions**:

| Secret | Description |
|--------|-------------|
| `GH_API_READ_TOKEN` | GitHub PAT with `read:org` + `repo` + `read:project` (fine-grained: Contents, Issues, Pull requests, Actions read + org Projects read). Secret names can't use the reserved `GITHUB_` prefix |
| `CLOUDFLARE_API_TOKEN` | CF API token with Pages + R2 write permissions |
| `CLOUDFLARE_ACCOUNT_ID` | Your Cloudflare account ID |
| `R2_BUCKET_NAME` | R2 bucket name, e.g. `dora-pipeline-data` |
| `VITE_R2_BASE_URL` | Path to the Access-gated data API: `/api/data` |
| `OWNER` | GitHub org/user (e.g. `Focus-Bear`) |
| `REPO` | GitHub repo name (e.g. `mobile-app`) |
| `SENTRY_TOKEN` | Sentry API token |
| `SENTRY_ORG` | Sentry org slug |
| `SENTRY_PROJECT` | Sentry project slug |

> ⚠️ `GH_TOKEN` and `GH_REPO_TOKEN` are no longer used. Replace with `GH_API_READ_TOKEN`.

## Cloudflare Setup (One-Time)

### 1. Create R2 Bucket (PRIVATE)

1. Cloudflare Dashboard → **R2** → **Create Bucket** → name: `dora-pipeline-data`
2. **Keep public access DISABLED.** Under the bucket's **Settings → Public access**,
   make sure the `r2.dev` URL is **not** enabled and there is no custom public domain.
   The data must only be reachable through the Pages Function.
3. No CORS policy is needed — the browser fetches data from the same origin
   (`/api/data/*`), not directly from R2.

The bucket is bound to the Pages Function as `DORA_BUCKET` via `wrangler.toml`.

### 2. Create Cloudflare Pages Project

Either:
- Cloudflare Dashboard → **Pages** → **Create Project** → Connect to Git → select `Focus-Bear/dora_pipeline`
- Or let the workflow create it automatically via `wrangler pages deploy`

Project name must be: `dora-pipeline`

### 3. Enable Cloudflare Access (Password Protection)

1. Cloudflare Dashboard → **Zero Trust** → **Access** → **Applications** → **Add Application**
2. Type: **Self-hosted**
3. Name: `DORA Pipeline`
4. Domain: `dora-pipeline-cya.pages.dev`
5. Policy: Add rule → Action: **Allow** → Include: emails ending in `@focusbear.io`
6. Authentication method: **One-time PIN** (OTP via email)
7. Save
8. Open the application's **Overview** and copy the **Application Audience (AUD) tag** —
   you need it for the Pages Function env vars below.

### 4. Configure the Pages Function env vars

The data API Pages Function (`functions/api/data/[file].ts`) verifies the Access
JWT and needs two variables. Set them under
**Pages → dora-pipeline → Settings → Environment variables** (Production):

| Variable | Value |
|----------|-------|
| `CF_ACCESS_TEAM_DOMAIN` | Your Zero Trust team domain, e.g. `https://focusbear.cloudflareaccess.com` (no trailing slash) |
| `CF_ACCESS_AUD` | The Application Audience (AUD) tag from step 3.8 |

If either is missing the function **fails closed** (returns 500) and serves no data.

### 5. Create Cloudflare API Token

1. Cloudflare Dashboard → **Profile** → **API Tokens** → **Create Token**
2. Permissions needed:
   - `Cloudflare Pages: Edit`
   - `R2 Storage: Edit`
3. Copy token → add as `CLOUDFLARE_API_TOKEN` in GitHub secrets

## Local Development

```bash
# Install dependencies
npm ci

# Create local env (leave VITE_R2_BASE_URL empty to use local dora.json)
cp .env.local.example .env.local

# Place a local dora.json in the project root for dev
# Then run dev server
npx vite

# Build for production
npx vite build
```

## Data Upload (Manual)

```bash
export CLOUDFLARE_API_TOKEN=...
export CLOUDFLARE_ACCOUNT_ID=...
export R2_BUCKET_NAME=dora-pipeline-data

# Dry run first
bash scripts/upload-to-r2.sh --dry-run

# Then upload
bash scripts/upload-to-r2.sh
```

## Dev report and repo summary metrics (`cliq_notify.py`, `repo_summary.py`)

The daily Zoho Cliq #scrum post is the weekly-goals report: every goal in
`weekly_goals.json`, judged over the last 7 days and sorted into two sections.

- **Off track** comes first, then **On track**. Each goal is in exactly one of
  them, with the numbers behind the verdict. An empty section is a sentence
  ("Off track: nothing. Every goal is on track."), not an empty heading.
- A team's line shows its **PRs merged against its goal, and its PRs open
  now**. The goal decides the section; open PRs are context and have no goal.
- **Roadmap progress** (all teams) is issues dev complete (moved into Ready for
  QA) against issues added (new issues) plus QA failed (fixes that failed
  re-test, and bugs found by QA). More added and QA failed than dev complete
  reads "behind by N" and is off track.
- A goal whose figure could not be read is listed under **No data, not
  judged** and counts in neither section. A repo whose fetch failed puts its
  own goals there, and every all-team total with them.

`python cliq_notify.py --detailed` sends the long per-repo dev report instead.
There every figure is shown as **last 24 hours / last 7 days**, and the post
opens with a one-line key that explains each figure. The dashboard's "Overall
Velocity Report" page shows the 7- or 30-day figures (with the window before as
"prev") from `repo_summary_7d.csv` / `repo_summary_30d.csv`. Per repo, plus
totals:

| Section | Figure | Source |
|---------|--------|--------|
| 1. Dev velocity | PRs merged | GitHub search `is:pr is:merged merged:<window>`, per repo |
| | To QA: issues moved into Ready for QA | The repo's board status-change history |
| | PRs open now (draft / approved split on the dashboard) | GitHub search `is:pr is:open`, per repo |
| 2. Product backlog | Open issues nobody has started, now vs 24 h and 7 days ago | The repo's board: open issues whose Status is not an in-development, QA or closed column, plus the repo's open issues on no board (`is:issue is:open no:project`). The earlier counts are rebuilt from the status-change history and the issues' opened / closed dates |
| | Joined the backlog, and left it ("added" and "started or closed" in the detailed report) | Joined: issues in the backlog now that were not in it when the window began (new and not started yet, or moved back or reopened). Left: issues in it then that are not now (picked up, or closed). The dashboard gives the result in words, e.g. "Backlog shrank by 158" |
| 3. QA velocity | Tested, passed, failed | The repo's board: issues whose Status moved out of a QA column into its passed / QA Failed column in the window |
| 4. New issues vs QA failed | New issues | GitHub search `is:issue created:<window>`, per repo, **less** the bugs found by QA |
| | QA failed | Fixes that failed re-test (as in QA velocity) **plus** bugs found by QA: issues filed in the window straight into the board's QA Failed column |
| 5. QA backlog | Issues in Ready for QA now, vs 24 h and 7 days ago | The repo's board: current Status; past counts are rebuilt from the status-change history |
| | How long each has waited, median, oldest | Time since the board item's Status value was last set |
| Appendix | Days since last release | Per platform, see below |

**Why bugs found by QA are not "new issues".** QA files most of the bugs it
finds straight into the board's QA Failed column (on the web dashboard board
that was 59 of the 60 issues filed in the week to 16 Nov 2026). Counted as new
issues they made "new issues" look like a flood of incoming reports, so they
are counted under QA failed instead. `issues_created` in the CSVs still counts
every issue filed; `issues_new` and `issues_found_by_qa` hold the split.

All search counts for a repo come from one batched GraphQL query; board data
comes from Projects v2 (`ProjectV2ItemStatusChangedEvent` timeline events).

**What counts as product backlog.** The question this section answers is "are
we getting through the backlog?", so it counts open issues nobody has picked
up. Each repo lists the board columns that mean work has started
(`in_development`), is with QA (`qa`) or will not be done (`closed`) in `REPOS`;
an open issue in any other column, with no Status, or on no board at all is
backlog. It is defined by exclusion so new timeframe / version columns count
without a code change. QA Failed is not backlog: the work has started and is
going round again. A lower number than last week means progress; "joined" and
"left" show whether that came from doing work or from fewer issues being
filed.

**Why "joined the backlog" is not "new issues filed".** In the week to 25 Dec
2026, 146 new issues were filed and 105 joined the backlog. A new issue that
is started or closed before the window ends is not in the backlog, so it never
counts as joined (Backend: 86 filed, 46 joined). An older issue that is moved
back or reopened joins without being filed that week, so joined can also be
the larger number (Mac: 11 filed, 18 joined). Left minus joined is always the
change in the not-started count: 263 left, 105 joined, so the backlog shrank
by 158, from 1351 to 1193.

The same issue can sit on two boards (a Mac issue on the Windows board), and is
then counted on both. Open issues whose board card is archived are left out:
they are finished work nobody closed.

**Status history batch size.** GitHub silently drops
`ProjectV2ItemStatusChangedEvent` nodes when too many issues are asked for in
one GraphQL request: 25 per request returns everything, 50 returns none, with
no error. `TIMELINE_BATCH_SIZE` stays below that; if every "vs 7d ago" figure
flattens out, check it first.

**What counts as a QA result.** There is no `qa-failed` label in any Focus Bear
repo, so QA results come from board Status only. A move counts only when it
comes out of the board's QA stage: its Ready for QA column or a column QA works
in, such as QA in Progress or For Dev QA (a failure may also come out of the
passed column). Each repo lists these columns in `REPOS`
(`qa.ready` / `qa.testing` / `qa.passed` / `qa.failed`). This leaves out bulk
board clean-ups, which GitHub records with no status history, and issues filed
straight into QA Failed, which are reported separately as bugs found by QA.
Linux and BearlyMail have no QA Failed column, and the browser extension board
has no QA columns, so their failure figures show as `–`.

The QA queue is per board, so an issue from another repo filed on a repo's board
is counted on that board. Closed issues still in Ready for QA are counted: the
merge closes the issue before QA has checked it.

### Reproducing the report

One command, read-only (GitHub queries only; nothing is posted without
`CLIQ_WEBHOOK_TOKEN`):

```bash
pip install -r requirements.txt
GH_API_READ_TOKEN=$(gh auth token) python cliq_notify.py --dry-run --backlog-csv qa_backlog.csv
```

It prints the Cliq message and writes `qa_backlog.csv`: every issue waiting in
Ready for QA on every board, oldest first, with its link. `--days N` replaces
the 7-day window with an N-day one; add `--detailed` for the long report, which
always shows the last 24 hours too. It takes about 3 minutes.

Release signal per repo (`release_velocity.py`; falls back to GitHub Releases, then tags):

| Repo | Signal |
|------|--------|
| Mac | Newest item in the Sparkle appcast (`downloads.focusbear.io/update/mac/new/latest-version.xml`). GitHub Releases there are per-build QA builds, not user releases |
| Windows | `Last-Modified` of `downloads.focusbear.io/update/windows/update.ini`, the file the app polls |
| Mobile | App Store lookup API `currentVersionReleaseDate` (iOS; Google Play has no public API) |
| Web Dashboard | Last successful `s3-deployment-prod.yaml` run on `main` |
| Backend | Last successful `github-aws-prod-deployment.yaml` / `github-aws-hotfix-deploy.yaml` run |
| Linux | Last successful `build-deb.yml` run on `main` |
| BearlyMail | Last successful `deploy-trigger.yml` (Trigger Production Deploy) run on `main` |

To write the dashboard CSVs locally (leave `CLIQ_WEBHOOK_TOKEN` unset so
nothing is posted), and to run the tests:

```bash
GH_API_READ_TOKEN=$(gh auth token) python repo_summary.py
python -m unittest discover -s tests -t .
```

## Triggering Manually

Go to **Actions** → **DORA Metrics Pipeline** → **Run workflow**.
