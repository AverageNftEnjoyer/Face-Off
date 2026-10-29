# 03. Supabase storage (public buckets, anon keys, no Row Level Security)

**Verdict:** Not exposed (but must stay that way). Face-Off has no Supabase, no object storage, no
Vercel Blob, and the browser never talks to Neon. Every file the site serves is generated display
data that is meant to be public. Two things to tighten: the database credential Vercel holds has
full owner rights when the build only needs to read, and nothing stops a future build step from
putting a private file into `public/`.
**Severity if exploited:** High. If the database credential leaked, someone could rewrite every data
file in Neon (`data_files`). The site would then publish whatever they wrote, and the ledger's
history would be in doubt. Browser-side exposure today is Low: the only site-issued secret a browser
holds is a beta key, and that key unlocks an empty endpoint.

## In plain English

Tools like Lovable and Bolt often build an app on Supabase. Supabase is a database with a built-in
web API, plus file "buckets". The browser gets a public "anon key" and talks to the database
directly. That is safe only when every table has Row Level Security (RLS) rules saying who may read
or write which rows, and every bucket is private unless meant to be public. Vibe-coded apps often
skip those rules. Anyone who opens dev tools can copy the anon key and download or overwrite the
whole database: users' emails, addresses, sometimes other API keys.

Face-Off is built differently. The browser gets one pre-built page and a few static JSON files. It
never holds a database key and never talks to the database. The database (Neon) is reached only by
GitHub Actions and the Vercel build, using a secret the browser never sees. So the Supabase attack
has nothing to aim at today. The real questions for Face-Off are these:
1. Is anything private sitting in the public web folder?
2. Is the one database password kept as weak as it can be?
3. When accounts, a paid tier, Live Edge and a chatbot come, will the browser stay away from the
   database?

## How the attack works

- **Mechanism.** Supabase (and PostgREST, the Neon Data API, Firebase) exposes tables over HTTPS. The
  client ships a public key (`anon`), and the server maps that key to a Postgres role (`anon`).
  Whatever that role can SELECT, INSERT, UPDATE or DELETE, any visitor can too. RLS policies are the
  only row-level filter, and tables are open to the role unless RLS is enabled and a policy is
  written. Storage buckets work the same way: a "public" bucket, or a missing policy on
  `storage.objects`, means anyone can list or download every file.
- **CVE-2025-48757 (Lovable).** Researchers scanned 1,645 showcased Lovable apps. 170 of them (303
  endpoints) had Supabase tables readable or writable with only the anon key copied from the page.
  The leaks included emails, home addresses, payment data and third-party API keys. NVD scores it
  9.3 Critical. Lovable disputes it as a customer misconfiguration, which is the point: the
  platform made the unsafe default easy.
- **Equivalents.** Neon's Data API (PostgREST-style) uses the same model: role grants plus RLS,
  `authenticated` and `anonymous` roles. Vercel has its own version of this leak too. If "Build Logs
  and Source Protection" is turned off, `/_src` and `/_logs` on any deployment make its source and
  build logs public.
- **The static-site version.** A build copies a private file into the folder the web host serves,
  for example a research report, a `.env` or a raw data dump. It is then readable by URL even
  though nothing links to it.

## Does it apply to Face-Off?

### No Supabase, no object storage, no Blob

- Grep across every `.py .html .json .yml .sh .js .toml .txt` file outside `data/raw/pages`,
  `public/` and `out/` for `supabase`, `@vercel/blob`, `BLOB_READ_WRITE`, `s3.amazonaws`,
  `r2.cloudflarestorage`, `firebase`, `storage.googleapis`, `neon.tech` and `neondatabase` found one
  hit: a fake Neon URL inside a test (`tests/test_db_schema.py:62`). No storage SDK, no bucket, no
  Blob token anywhere.
- `requirements.txt` holds only `psycopg[binary]==3.3.6` (pinned). `api/requirements.txt` is empty
  on purpose, so functions bundle no database driver.
- The data store is Neon Postgres. It is reached only through `db/pgconn.py` (`DATABASE_URL`) by
  GitHub Actions (`.github/workflows/*.yml`, for example `daily-refresh.yml:87`, `ci.yml:48`) and by
  the Vercel build (`scripts/vercel-build.sh`: `datasync pull --build`).

### The browser never talks to Neon or any storage

Every network call in `viewer/template.html`:

| Line | Call | Credential |
|---|---|---|
| 4814 | `fetch(url)`: matchup grid shards `pairs/<v>/...` (same origin) | none |
| 7324 / 7522 | notes API `/api/notes_api`, `status.json`, `ctx/`, `sim/` (same origin) | none |
| 6020 | `fetch("/api/edge_api", {Authorization: Bearer <beta key>})` | the visitor's beta key |
| 9886 / 9907 | `api.anthropic.com` / `api.openai.com` chat | the visitor's own key (BYOK), not the site's |
| 10212 | Discord webhook POST (only URLs matching `DISCORD_RE`, 9633) | the visitor's own webhook |
| 7-8 | Google Fonts | none |

There is no database host, no Postgres URL and no storage URL in the template.

**Built page scan.** I scanned `out/index.html` (local build, 2026-10-26, 4.2 MB) and the
published notes snapshot `out/notes/inputs-a3f18924612e.json` for secret patterns: `sk-`,
`sk-ant-`, `postgres://`, `neon.tech`, JWTs, `AKIA...`, `ghp_...`, Discord webhook URLs,
`FACEOFF_*`, `DATABASE_URL`, `prediction_ledger`, `cc_registry`/`cc_decisions`,
`market_prices`/`market_map` and `label:hash`. Every count was 0. "Polymarket" appears 6 times, all
in the Terms and Privacy text (template 4200, 4216, 4260, 4381, 6043).

### What the browser holds (all its own, none site-owned)

- **`faceoff.beta`** (template 6016, 6023): the beta key in plain `localStorage`. It is disclosed in
  the Privacy Policy (4399). It is checked server-side on every request (`api/_beta.py`: SHA-256 plus
  constant-time compare, fails closed), and today it unlocks only an empty comparison. Risk: any XSS
  on the origin can read it.
- **BYOK AI key and Discord webhook** (template 9620-9720): sealed with AES-GCM in a `localStorage`
  blob (`faceoff.vault.v1`). The key is a non-extractable AES key in IndexedDB `faceoff-vault`, or is
  derived from a passphrase (PBKDF2, 310k rounds). This is well done. In device mode, though,
  script running on the page (XSS) can still ask Web Crypto to decrypt. Non-extractable stops
  copying the key out, not using it. These are the visitor's own keys, never the site's.
- Settings only: `faceoff.favs`, `faceoff.tos` plus cookie `faceoff_tos`, `faceoff.tiers`,
  `fo.mx`, `fo.spoil`, `fo.picks`, `fo.pscore`, `faceoff.ai.v1` (the key itself is stripped by
  `aiSave`, 9640), `faceoff.alerts.v1` (the webhook is stripped, 9645).

### What is publicly served, and whether it should be

`vercel.json` sets `"outputDirectory": "public"`. Only that folder is served statically, plus the two
functions. `public/` is gitignored and rebuilt on every deploy by `scripts/vercel-build.sh`, whose
writers are:

| Served path | Writer | Contents | Should be public? |
|---|---|---|---|
| `/index.html` | `viewer/build_viewer.py` | the page plus inlined `DATA` (predictions, Elo, stats, walk-forward/backtest track record) | yes (the product) |
| `/img/<hash>.*` | `build_viewer.ImageWriter` | logos, maps, flags, event art | yes |
| `/pairs/<v>/...` | `build_viewer.pair_shards` (1003) | matchup grids | yes |
| `/notes/<v>/core.json`, `/notes/<v>/<YYYY>q<N>.json` (split by quarter since 2026-10-28; was `/notes/inputs-<v>.json`) | `build_viewer.py:1121-1129` | the notes snapshot (808 KB; 366 KB packed since 2026-10-28, `series` / `lineups` under `inputs.packed`). Keys: `as_of, config, facts, freshness, inputs{aliases, fixtures, lineups, names, overrides, roster_state, series, squads, teams}, recaps, rules, schema, summaries, tool_version`. Facts carry `source_url` (hltv.org only); summaries carry `model` and `generated_at` | yes, by design. Everything in it is already shown on the page. No cost, token, prompt or budget fields (scan: 0) |
| `/ctx/index.json`, `/ctx/teams/<slug>.json` (703 files) | `context/context_export.py` | team context, S/A plus B-tier series | yes (the site shows every team's S/A+B data) |
| `/sim/index.json`, `/sim/teams/<slug>.json` | `viewer/sim_build.py` | simulator odds | yes |
| `/status.json` | `viewer/write_status.py` | `generated_at, data_through, data_hash, results[], watch[]` | yes |

**Not served** (outside `public/`, or excluded from function bundles by `vercel.json`
`excludeFiles`):

- `data/`: the ledger, `ledger_*`, `cc_*`, `calibration.json`, `notes_manifest*` (costs),
  `notes_summary_log.jsonl`, `refresh_status.json`, `.datasync.json`.
- `viewer/data-bundle.json` and `viewer/ledger-inputs.json`.
- `viewer/notes-inputs.json`: only inside the notes function bundle, not served as a file.
- `docs/`, including `docs/research/*` (Polymarket research), `docs/live-edge/` and `docs/security/`.
- `.env`, `db/`, `edge/`, `api/*.py` source.
- Beta labels and hashes: they live only in the Vercel env var `FACEOFF_BETA_KEYS`, never in a file.
- Polymarket prices: only in Neon `market_map`/`market_prices`, and nothing in `viewer/` reads them
  (grep of `build_viewer.py`, `build_bundle.py`, `write_status.py`, `sim_build.py`,
  `context_export.py` and `stats_build.py` for ledger, cc_, calibration, polymarket, market_, beta,
  notes_manifest or summary_log: 0 hits).

The GitHub repo is **PRIVATE** (`gh repo view`), so `docs/` and the code are not public that way
either.

### Functions

- `api/notes_api.py` reads only its snapshot. Its remote fallback fetches
  `https://{VERCEL_URL|VERCEL_PROJECT_PRODUCTION_URL}/notes/<12 hex>/{core|<YYYY>q<N>}.json` (shard names checked against `notes.SHARD_NAME`). The host
  comes from Vercel's environment, not the request, and the version is validated as 12 hex (125), so
  there is no SSRF.
- `api/edge_api.py` has no database access. Its CORS is pinned to `FACEOFF_SITE_ORIGIN` (27, 42),
  with `private, no-store`.
- Neither function imports `pgconn`. But Vercel environment variables are available to functions
  at runtime too, so `DATABASE_URL` is present in their environment even though no function uses
  it.

### The credential that matters: `DATABASE_URL`

- There is one secret, used everywhere: the GitHub Actions secret and the Vercel env var. The cut-over
  doc says Vercel gets "the same pooled Neon URL, for Production and Preview"
  (`docs/database/data-in-neon.md:75`). The fake URL in `tests/test_db_schema.py:62` and the
  migrations suggest the role is the owner (`neondb_owner`). The migrations create only one
  restricted role, `faceoff_ledger_writer` (NOLOGIN, `db/migrations/0002_prediction_ledger.sql:147-153`).
- The Vercel build only needs to **read** (`datasync pull --build`), yet it holds a credential that
  can write `data_files` and every other table. Vercel also runs `pip install` of a third-party
  wheel on every build. A leaked owner URL means full read/write on Neon, and that is the
  "anon key with no RLS" outcome, for whoever holds it.
- Not verified, because the Neon console and MCP were not available to me: whether Neon's **Data
  API** (HTTP access to tables) is enabled on the project. If it was ever switched on, tables
  without RLS would be reachable over HTTPS with its JWT/anon role. Nothing in the repo uses it.

### Live checks (faceoffcs.com, about 25 requests in all)

- `curl https://faceoffcs.com/` returned `HTTP/1.1 403 Forbidden`, `X-Vercel-Mitigated: challenge`,
  `Server: Vercel`. A browser User-Agent got the same 403.
- Headless Chromium (Playwright) also got the Vercel Security Checkpoint, so its in-page `fetch` of
  21 paths all returned 403 from the edge firewall. Those paths were `/status.json`,
  `/ctx/index.json`, `/sim/index.json`, `/data/matches.json`, `/data/ledger_metrics.json`,
  `/data/.datasync.json`, `/viewer/notes-inputs.json`, `/viewer/data-bundle.json`,
  `/viewer/ledger-inputs.json`, `/.env`, `/.git/config`, `/ARCHITECTURE.md`, `/vercel.json`,
  `/requirements.txt`, `/api/_beta.py`, `/api/_beta`, `/api/notes_api.py`, `/api/edge_api`,
  `/ctx/`, `/pairs/` and `/notes/`.
- So **I could not confirm live** that those paths return 404 at the origin. The conclusion rests
  on the config (`outputDirectory: public`) and the build writers above. Vercel's bot challenge
  (Attack Challenge Mode or a firewall rule) was active at 2026-10-28 00:08 UTC. Jack should
  re-check these paths from a normal browser (see the fix plan). Note that the challenge also blocks
  crawlers and link-preview bots while it is on.
- DNS: `faceoffcs.com` resolves to `216.198.79.1` (Vercel).

### Could not verify (dashboard settings)

- Vercel → Settings → Security: "Build Logs and Source Protection" should be **on** (the default).
  If it is off, `/_src` and `/_logs` are public.
- Vercel → Deployment Protection on preview URLs. Previews are disabled in git
  (`git.deploymentEnabled`), but `DATABASE_URL` is still scoped to Preview.
- The Neon Data API toggle and the actual role behind `DATABASE_URL`.

## Fix plan

1. **Give the Vercel build a read-only Neon role** (highest value).
   - Add a migration `db/migrations/0007_build_reader.sql` that creates `faceoff_build_reader LOGIN`
     with `USAGE` on the schema and `SELECT` on `data_files` only (plus `context_records` and
     `context_meta` only if the build's `context_export` reads them: check
     `context/context_export.py`). `REVOKE ALL ... FROM PUBLIC` stays as in 0002.
   - Set the role's password in the Neon console and put that URL in Vercel's `DATABASE_URL` for
     Production only. Remove the Preview scope.
   - Keep the owner URL in GitHub Actions only, and consider a second, narrower role for
     `live-refresh.yml`.
   - Mark the Vercel variable "Sensitive".
   - Update `docs/database/data-in-neon.md:75`, `db/DATA_DICTIONARY.md` and ARCHITECTURE (Data
     files/Automation), with a change log line.
   - *Verify:* a Vercel build succeeds. Then try, once, from a scratch script with the reader URL:
     `INSERT INTO data_files ...` must fail with `permission denied`.
2. **Allowlist `public/` in the build** (the guardrail that keeps this item "not exposed").
   - Add a check (extend `checks/page_smoke.py`, or add `checks/public_files.py`, run as the last
     step of `scripts/vercel-build.sh` and in `ci.yml`) that walks `public/` and fails unless every
     file matches: `index.html`, `status.json`, `img/<hex>.<ext>`, `pairs/<v>/**.json`,
     `notes/<12hex>/core.json` and its quarter files, `ctx/**.json`, `sim/**.json`.
   - It should also fail on any `.env*`, `.md`, `.py`, `.jsonl`, `.sql` or `ledger*` name, or a
     file over a size cap.
   - *Verify:* touch `public/ledger_metrics.json` in a scratch build and the check must fail; a
     normal build passes.
3. **Check the Vercel and Neon dashboard settings once** (Jack, two minutes).
   - Vercel → Security: Build Logs and Source Protection **on**.
   - Deployment Protection: Standard (previews behind Vercel login).
   - Neon → Data API **disabled** (or, if ever enabled, RLS on every table and no grants to
     `anonymous`).
   - *Verify:* in a private browser window, `https://faceoffcs.com/_src` should redirect to a Vercel
     login, not show files.
4. **Re-run the live path check from a real browser** while the challenge is off, or after passing
   it. Open `https://faceoffcs.com/data/matches.json`, `/viewer/data-bundle.json`, `/.env`,
   `/api/_beta.py` and `/ARCHITECTURE.md`. Each must be 404 (or the site's 404 page), never content.
   `/api/edge_api` with no header must be 401.
5. **Optional, low.** Move the beta key from `localStorage` to `sessionStorage` by default, with
   "remember" opt-in as the vault does. That shrinks the window for XSS theft once Live Edge data
   sits behind it. If storage changes, the Privacy Policy Section 3 line (template 4399) must change
   with it.

## Future risk

- **Accounts or a paid tier.** Do not put a browser-side database client in the page (Supabase JS,
  `@neondatabase/serverless`, the Neon Data API with an anon key) to "save a backend". Keep the rule
  that the browser only talks to `/api/*` functions, and that functions use a narrow role per job.
  - If a Data API or Supabase is ever adopted: enable RLS on every table before the first row, deny
    by default, grant nothing to `anon` except intended public reads, and add a CI check that queries
    `pg_tables` for `rowsecurity = false` in exposed schemas.
  - User data (emails, subscriptions) must never be written to `data_files`. Everything there is
    published into the build.
- **Payments.** Stripe keys live only in Vercel env (secret key) or as the publishable key in the
  page. Webhooks need signature verification, and a payment row is never writable from the client.
- **Live Edge.** Market prices and edges must come only from `api/edge_api.py` behind the beta or
  paid gate. They must never be written into `public/` (pairs, ctx, notes or status), because static
  files have no auth. The allowlist in step 2 enforces this.
  - The function will need database reads. Give it its own SELECT-only role on `market_*`, not the
    owner URL.
- **Chatbot (server-side Ask mode).** The site's OpenAI or Anthropic key must stay server-side in a
  function. Never ship it to the page, unlike today's BYOK where the visitor's own key is used.
  Database tools for the bot use a read-only role, with no raw SQL from model output.
- **File uploads (if ever).** Use private buckets with presigned, short-lived URLs. Never a public
  bucket.

## Sources

- NVD / CVE-2025-48757 (Lovable, insufficient RLS): https://cvefeed.io/vuln/detail/CVE-2025-48757 and https://www.sentinelone.com/vulnerability-database/cve-2025-48757/
- Superblocks, "Lovable Vulnerability Explained: How 170+ Apps Were Exposed": https://www.superblocks.com/blog/lovable-vulnerabilities
- PT Security advisory PT-2025-23236: https://dbugs.ptsecurity.com/vulnerability/PT-2025-23236
- Supabase docs, Row Level Security: https://supabase.com/docs/guides/database/postgres/row-level-security
- Supabase docs, Storage access control: https://supabase.com/docs/guides/storage/security/access-control
- Neon Data API access control: https://neon.com/docs/data-api/access-control
- Neon RLS guide: https://neon.com/docs/guides/neon-rls
- Vercel build features (`/_src`, `/_logs` protection): https://vercel.com/docs/builds/build-features
- Vercel security settings (Build Logs and Source Protection): https://vercel.com/docs/project-configuration/security-settings
- Vercel changelog, build logs redact sensitive env values: https://vercel.com/changelog/build-logs-now-redact-sensitive-environment-variable-values
- OWASP Secrets Management Cheat Sheet (least privilege per credential): https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
