# 06. Open database

**Verdict:** Partly exposed. The connection string has not leaked anywhere I could find: not in git
history, the working tree, build output, the live page's sources, shell histories or Claude
transcripts. Error messages are redacted. Two things are still exposed:
1. **One all-powerful credential is used everywhere.** `neondb_owner` is a member of
   `neon_superuser`, with CREATEROLE, CREATEDB and BYPASSRLS. That one URL sits in the local
   `.env`, in the GitHub secret that 8 workflows use (CI on pull requests included), and in Vercel
   for Production and Preview, where it is also visible to the serverless functions at runtime.
   The Vercel build and CI also *apply schema migrations* to production with it.
2. **Neon's Data API (an HTTPS REST front door to the database) is switched on.** It answers on
   the internet. The `authenticated` role has SELECT/INSERT/UPDATE/DELETE on **every** table, and
   no table has Row-Level Security. No code uses the Data API. Whether anyone outside can get a
   token it accepts depends on its auth-provider setting in the Neon console, which I could not
   see. Until that is checked or the API is turned off, treat it as a possible open write path to
   the whole database.

**Severity if exploited:** High. With either path an attacker can read everything, rewrite
`data_files` (which every Vercel build publishes as the site), append fake rows to the public
prediction ledger, and drop tables (recoverable only inside Neon's history window). With the owner
URL they can also create roles to keep access and run up the Neon bill. There is no personal data
today, which is the only reason this is not Critical.

## In plain English

Your data lives in a Postgres database at Neon. Anyone on the internet can *reach* it: that is
normal for Neon, and the lock is the password inside `DATABASE_URL`. "Open database" attacks happen
in two ways. Either there is no real lock (a database or REST API that answers without a password,
or one any stranger can get, like Firebase rules set to "anyone"), or the key gets copied somewhere
public (committed to git, printed in a build log, baked into the web page, shown in an error).

For Face-Off the key has stayed private. But it is a master key: whoever holds it can do anything,
including deleting the database. It is copied into five places, and some of them (the website
build, the tests that run on every pull request) only ever need to *read*. On top of that, a second
door (Neon's "Data API") is open, and behind it everything is set to "logged-in users may read,
change and delete every table". Whether a stranger can count as "logged in" depends on a setting
you need to look at in the Neon console.

What an attacker would get today: your match data, model outputs, the private research reports in
the `archive/` files, and Polymarket price history. That is mostly public data but it is your work.
More importantly they could **change** what the site shows: rewrite `matches.json` or the notes,
and the next deploy publishes it. They could also plant fake entries in the "receipts" ledger that
is meant to prove the model's record. There are no user emails or payments to steal today. Once
accounts and payments exist, the same gap would expose them.

## How the attack works

- **Unauthenticated or weakly authenticated databases on the internet.** Attackers scan the whole
  IPv4 space (Shodan, Censys) for MongoDB/Elasticsearch/Redis/Postgres ports and log in with no
  password or a default one. The 2017 "MongoDB apocalypse" wiped ~27,000 databases and left ransom
  notes. The 2020 "Meow" bot deleted thousands of open Elasticsearch/Mongo instances outright.
  Postgres-specific campaigns brute-force weak `postgres` passwords, then use `COPY ... FROM
  PROGRAM` to run commands on the host (e.g. the PG_MEM cryptominer, Aqua Security, 2024).
- **Backend-as-a-service REST layers with permissive rules.** Firebase/Supabase/Neon Data API put an
  HTTP API directly over the tables. The API itself has no permission layer: access is whatever the
  database GRANTs and RLS policies allow. Real cases: Firebase databases left in "test mode"
  (`.read/.write: true`) exposed 100M+ records across thousands of apps (Comparitech/Appthority).
  In 2025 the Lovable/"vibe-coded" app wave shipped Supabase projects with RLS off, so any visitor
  holding the public anon key could read or write every row (CVE-2025-48757, 170+ apps). Neon's
  own Data API docs say: "The Data API has no permission layer of its own", and enabling it with
  default grants "grants all permissions on public tables to authenticated users".
- **Leaked connection strings.** A `DATABASE_URL` committed to a repo (GitHub secret-scanning finds
  millions of leaked secrets a year, and bots scrape new public commits within minutes), shipped in
  a client bundle, printed by `set -x` or a crash traceback in CI logs, or exposed through
  `/.env` on a web server. One string gives full access, because most apps connect as the
  owner/superuser role.
- **Over-privileged roles turn a small leak into a total loss.** If the leaked or stolen URL is the
  owner role, the attacker can also DROP, disable triggers, create new login roles (persistence) and
  read every schema. Least-privilege roles (OWASP Database Security Cheat Sheet) limit what one
  stolen credential can do.

## Does it apply to Face-Off?

### Where `DATABASE_URL` is used

| Place | How | Needs write? |
|---|---|---|
| Local `.env` (repo root) | read by `db/pgconn.py:42-65` | yes (Jack's pushes, migrations) |
| GitHub secret `DATABASE_URL` (set 2026-10-18; `gh secret list`) | `daily-refresh.yml` (12 steps, e.g. :87, :188, :250, :257), `live-refresh.yml` (:74, :98, :111, :119, :163), `notes-facts.yml` (:77, :118), `matchup-reads.yml` (:68, :73, :93), `roster-edit.yml:44` (job-wide), `ledger-bootstrap.yml:30` (job-wide), `validate.yml:55`, `ci.yml:48, :55, :109` | refreshes: DML on data tables. `validate.yml`, `ci.yml`: **read only** |
| Vercel env `DATABASE_URL`, "Production and Preview" (`docs/database/data-in-neon.md:75-76`) | `scripts/vercel-build.sh:2`: `datasync pull --build`, `context_export.py` | **read only** |
| Vercel Functions runtime | Vercel gives project env vars to Functions as well as the build; `api/notes_api.py`, `api/edge_api.py`, `api/_beta.py` never read it (grep: no `DATABASE`/`pgconn` in `api/`) | none |

CI's `ledger-postgres` job uses a throwaway local Postgres service (`ci.yml:69-84`) for its DB tests,
never Neon, except for the data pull at `:109`. That part is good.

### Leak checks (all negative)

- `.env` is gitignored (`.gitignore:17-18`, `git check-ignore` confirms) and not tracked
  (`git ls-files` has no env/secret files).
- I took the real password, endpoint id and full URL from `.env` in memory, never printed them, and
  searched for them in: all 355 commits' patches (`git log --all -p`), every working-tree file
  (`out/`, `public/`, `viewer/`, `data/` included), `C:\Users\Jack\.claude` (3,183 files, the
  Claude Code transcripts included), PowerShell PSReadLine history, and `D:\Temp\claude` (10,243
  files). **Zero hits everywhere.** The `postgresql://…` strings in history are test fixtures
  (`ep-cool-1…`, `example.com`, `127.0.0.1:1`), not the real host or password.
- Built pages `out/index.html` and `public/index.html` contain no `neon.tech`, `postgresql://`,
  `DATABASE_URL` or `neondb`.
- Error paths are redacted: `pgconn.redact()` (`db/pgconn.py:83-104`) masks the URL, any userinfo
  and the bare password. It is used by `connect()` (:187, :205), `as_db_error` (:115-125),
  `pgsync.py` (:296, :369, :375, :388), `backtest.py:307` and `datasync.py:316` (DBError messages
  only). `edge/market_record.py:216` stores a `DBError` text (already redacted) in
  `market_record_runs.error`. psycopg's own error messages name host and user, never the password.
  GitHub Actions also masks the exact secret value in logs. No workflow uses `set -x` (grep).
- `ledger/ledger_store.py:60` uses the URL only as an in-memory cache key.
- Live site: `curl https://faceoffcs.com/`, `/.env`, `/db/pgconn.py`, `/data/.datasync.json` all
  returned `403` with the **Vercel Security Checkpoint** challenge page, so I could not read the
  live files from a script. Static output is only `public/` (`vercel.json` `outputDirectory`), and
  `.env`/`db/` are not in it, so these paths cannot be served. That is confirmed from the build
  layout, not from a live response.

### What the credential can do (read-only inspection, `BEGIN READ ONLY`, nothing changed)

- `current_user = neondb_owner`. `pg_roles`: `rolcreaterole, rolcreatedb, rolcanlogin,
  rolbypassrls, rolreplication = true`. Member of `neon_superuser` (Neon's admin role) and of
  `faceoff_ledger_writer`. It owns database `neondb` and every table.
- The URL points at the **pooled** endpoint, with `sslmode=require` and `channel_binding=require`
  (good: TLS plus SCRAM channel binding, so it resists man-in-the-middle). `password_encryption =
  scram-sha-256`. The password is a 16-character random `npg_…` value, which cannot be brute-forced
  in practice. (`pg_stat_ssl` shows `ssl=false` only because Neon's proxy terminates TLS before
  the compute.)
- `statement_timeout = 0` for this role (no limit).
- The only least-privilege piece in place is `faceoff_ledger_writer` (NOLOGIN, `SELECT, INSERT` on
  `prediction_ledger`, `db/migrations/0002_prediction_ledger.sql:139-153`). The ledger also has
  triggers that refuse UPDATE/DELETE/TRUNCATE (`prediction_ledger_no_rewrite`, `_no_truncate`).
  The owner, though, can drop or disable those triggers, so they guard against bugs, not against
  someone holding the owner URL.

### The Data API (the open second door)

Evidence that Neon's Data API (PostgREST) is enabled on this database:
- schema `pgrst` (owner `neon_service`) with `pgrst.pre_config()`: `db_schemas = 'public'`,
  `db_anon_role = 'anonymous'`, `jwt_role_claim_key = '.role'`;
- roles `authenticator` (LOGIN), `anonymous`, `authenticated`; extension `pg_session_jwt`; schema
  `auth` with `auth.user_id()` / `auth.uid()`;
- **`authenticated` has `INSERT, SELECT, UPDATE, DELETE` on all 16 tables and views in `public`**
  (`information_schema.role_table_grants`). Default privileges from `neondb_owner` give it the same
  rights on every future table, sequence and function. That is the "Grant public schema access"
  option;
- **no table has RLS** (`relrowsecurity` false everywhere, `pg_policies` empty);
- `anonymous` has USAGE on `public` but no table grants.

Live check, one unauthenticated request to this project's Data API URL (built from the endpoint id
in `.env`; the URL is not written here):
```
GET https://<endpoint>.apirest.<region>.aws.neon.tech/neondb/rest/v1/data_files?select=path&limit=1
-> 400 {"message":"missing authentication credentials: required authorization bearer token in JWT format"}
```
and one request with a made-up, unsigned token:
```
Authorization: Bearer <junk JWT, kid "none">
-> 400 {"message":"jwk not found"}
```
So the API is live on the internet, refuses requests that have no token, and checks tokens against
a JWKS. **What I could not verify** is which auth provider (if any) is configured under Neon
Console → Data API → Settings → Authentication, and whether anyone can sign up with it. There is
no `neon_auth` schema, which suggests Neon Auth's user store was never provisioned. If a provider
with open sign-up is configured, any stranger who signs up gets a token with
`role = authenticated` and full read/write on every table. Nothing in the repo uses the Data API
(grep for `apirest`, `rest/v1`: none), so it is pure attack surface.

### Migrations run from read-only places

`context/context_store.py:80-82` and `ledger/ledger_store.py:64-66` call `migrate.migrate(conn)`
on every connection, and `db/pgsync.py:305-310` does the same. `migrate.migrate()` (`db/migrate.py:69-91`)
**executes any migration file in the checkout that the database has not recorded**. So:
- The **Vercel build** (`vercel-build.sh` → `context_export.py` → context store) and **CI**
  (`ci.yml:52-59`, which runs on every `pull_request`) apply DDL to production Neon as the owner.
- A pull request from a same-repo branch that adds `db/migrations/0007_*.sql` would run that SQL on
  production during CI, **before review or merge**. Fork PRs get no secrets
  (`ci.yml:36` comment, GitHub default). Today only Jack has write access (collaborators:
  `AverageNftEnjoyer` only) and work happens on main, so this is a latent risk, not an active one.
- This is also why a read-only role can't simply be dropped into the build today: it would fail
  at `migrate`'s INSERT. That needs the small code change in the fix plan.

### Other settings

- **IP allow-list:** none. Neon's IP Allow is a Scale-plan feature. GitHub-hosted runners and Vercel
  builders use changing IP ranges, so an allow-list would block the pipeline. **Not advisable**
  now. The strong password plus TLS is the real control; least privilege is the next one.
- **Backups / point-in-time restore:** Neon keeps WAL history for instant restore. The window is
  Free 6 h, Launch 1 day by default (7 max), Scale 1 day (30 max). `docs/HANDOFF.md:270-271`
  ("only if Jack wants to go back to Neon's Free plan") says the project is on a paid plan,
  probably Launch, so likely a **1-day** window unless it was raised. I could not see it. The
  prediction ledger is meant to be a permanent append-only record. If it is wiped and the problem
  is noticed after the window, it is gone. (`ledger_checkpoint.json` holds only the chain head,
  146 bytes, not the rows.)
- **Branch protection (Neon):** the project has one branch (`neon.branch_id` setting). Neon's
  "protected branch" option is not in use as far as I can tell; I could not check.
- **GitHub branch protection:** `gh api .../branches/main/protection` → `403 Upgrade to GitHub Pro`.
  The comment at `ci.yml:3-6` ("With branch protection requiring this check …") is not true today.
  (This belongs to the CI/supply-chain item, but it matters here because CI holds the owner URL.)

### Is anything in the tables sensitive?

- `edge_alerts`: 0 rows. Columns are match, side, model probability, price, gap and outcome. No
  user column.
- `market_map` (68 rows) / `market_prices` (11,472 rows): public Polymarket identifiers and prices.
- `market_record_runs`: run id, mode, workflow run, ok, summary, and `error` (redacted DB or
  Polymarket error text).
- `prediction_ledger` (2,218 rows): model calls, inputs snapshot, hashes, outcome. `source` keys are
  `commit, build, file, model_version, input_hash, data_hash, generated_at`. `status_by` holds
  random UUIDs (disposition ids), not people.
- `data_files` (998 files): the site's data, Liquipedia page cache (`raw/`), and `archive/` (22
  private research reports). `updated_by` is a workflow name plus run id, or "local import".
- **No personal data, emails, IPs, keys or tokens are stored.** The confidential part is business
  value: the research archive and the market-gap analysis (the stated goal is finding mispriced
  markets). Integrity matters more than secrecy: `data_files` becomes the public site, and the
  ledger is the public track record.

## Fix plan

Steps in order of value. Each says how to check it worked.

1. **Close the Data API (Neon console, today).** Neon Console → project → Data API → Settings →
   **Disable** (or `neon data-api delete --database neondb`). Then remove the grants it left behind
   with a new migration, `db/migrations/0007_revoke_data_api.sql`. Guard it with `DO $$ … IF EXISTS
   (SELECT 1 FROM pg_roles WHERE rolname='authenticated')`, because roles are cluster-wide and test
   schemas reuse them:
   `REVOKE ALL ON ALL TABLES IN SCHEMA public FROM authenticated;`
   `REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated;`
   `REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM authenticated;`
   `ALTER DEFAULT PRIVILEGES FOR ROLE <owner> IN SCHEMA public REVOKE ALL ON TABLES/SEQUENCES/FUNCTIONS FROM authenticated;`
   `REVOKE USAGE ON SCHEMA public FROM authenticated, anonymous;`
   (use `format('%I', current_user)` and `current_schema()` the way 0002 does). Add the
   ARCHITECTURE.md change-log line and update `db/DATA_DICTIONARY.md`.
   *Verify:* the probe `GET …/rest/v1/data_files` stops answering (404 or connection refused, no
   PostgREST JSON). `SELECT * FROM information_schema.role_table_grants WHERE grantee='authenticated'`
   → 0 rows. `SELECT * FROM pg_default_acl` has no `authenticated` entries.
   *If you ever want the Data API (e.g. a chatbot reading data):* re-enable it **without** default
   grants, `GRANT SELECT` only on specific views, and `ENABLE ROW LEVEL SECURITY` with policies.

2. **Split the one owner credential into three roles.**
   - `faceoff_reader` (LOGIN): `GRANT USAGE ON SCHEMA public`, `GRANT SELECT ON ALL TABLES IN
     SCHEMA public`, plus `ALTER DEFAULT PRIVILEGES … GRANT SELECT ON TABLES`, and
     `ALTER ROLE faceoff_reader SET statement_timeout='60s'` and `default_transaction_read_only=on`.
     Used by Vercel, `ci.yml` (`:48`, `:55`, `:109`) and `validate.yml:55`.
   - `faceoff_writer` (LOGIN): `SELECT, INSERT, UPDATE, DELETE` on the data tables (`data_files`,
     `context_*`, `series`, `maps`, `predictions`, `market_*`, `ledger_audit_steps`, `edge_alerts`),
     `SELECT` on `schema_migrations`, membership in `faceoff_ledger_writer` (the ledger stays
     INSERT-only), no CREATE, no CREATEROLE. Used by the refresh, notes, matchup-reads and
     roster-edit workflows.
   - `neondb_owner`: migrations only. Jack runs `python db/migrate.py` locally, or one workflow step
     uses a separate secret `DATABASE_URL_ADMIN` set only on that step.
   Create the roles in Neon Console → Roles (it generates the password). Put the grants in a
   migration so test schemas get them too.
   **Code change this requires:** `context_store._load_db`, `ledger_store` (:64-66) and `pgsync`'s
   migrate step must stop *applying* migrations. Add `migrate.check(conn)` to `db/migrate.py`: it
   compares the files with `schema_migrations` and raises `DBError("migration NNNN not applied:
   run python db/migrate.py")`. Call it everywhere except `db/migrate.py`'s own `main` (and the one
   admin step). This also removes the "a PR's new migration runs on production from CI" path.
   *Verify:* as `faceoff_reader`, `INSERT INTO data_files …` fails with `permission denied` and
   `CREATE TABLE x()` fails. A Vercel deploy and a CI run succeed with the reader URL. A daily
   refresh succeeds with the writer URL. As the writer, `DROP TABLE series` fails.

3. **Shrink where the URLs live.**
   - Vercel: replace `DATABASE_URL` with the reader URL, **Production only** (Preview builds are off
     anyway: `vercel.json` `git.deploymentEnabled` and `ignoreCommand`), and mark it **Sensitive**.
     Functions will still see it at runtime, but it can only read.
   - GitHub: secrets `DATABASE_URL_RO` (ci, validate) and `DATABASE_URL` → the writer URL. In
     `roster-edit.yml:44` and `ledger-bootstrap.yml:30`, move the job-wide `env:` to the steps that
     need it.
   - Then **reset `neondb_owner`'s password** (Console → Roles → Reset password) and keep the new one
     only in local `.env`. It was not found leaked, but it has been copied into three services, and
     the reset is free.
   *Verify:* `gh secret list` shows the new names. Vercel → Settings → Environment Variables shows
   one Sensitive Production entry. The old owner URL fails to connect.

4. **Backups.** Neon Console → Settings → Storage/History: set the restore window to the plan
   maximum (7 days on Launch). Optionally add Neon's scheduled snapshots (Backup & Restore) if your
   plan has them. For the ledger, the record that must never be lost, consider a weekly export of
   `prediction_ledger` rows into `data_files` `archive/` or a GitHub Actions artifact. *Verify:*
   create a throwaway branch from a timestamp a day ago (Console → Restore → "Create branch at
   point in time"), check `SELECT count(*) FROM prediction_ledger`, then delete the branch.

5. **Guardrail against future leaks** (cheap). In `checks/page_smoke.py`, fail the build if the page
   or any file under `public/` matches `postgres(ql)?://`, `\.neon\.tech`, `npg_[A-Za-z0-9]{8,}`
   or `DATABASE_URL`. It already runs in Vercel, CI and pre-push. Optionally add a `.vercelignore`
   with `.env` (Vercel deploys from git today, so `.env` is never uploaded, but a future
   `vercel deploy` from this folder would upload it). *Verify:* put a Postgres URL
   that contains a password and a `neon.tech` host into a scratch copy of the page, and `page_smoke.py` fails.

6. **Not advised now:** IP allow-lists (Scale plan only, and they would block GitHub and Vercel's
   changing IPs). A Neon protected branch only makes sense once there is more than one branch.

## Future risk

- **Accounts / sign-ups:** user rows (emails, password hashes or OAuth ids) make this a personal-data
  database, and a leak becomes Critical and reportable. From day one: a dedicated app role with
  access only to the auth tables it needs; RLS on any table holding user data, with
  `FORCE ROW LEVEL SECURITY`; never expose those tables through the Data API without per-user
  policies. If Neon Auth is used, it creates a `neon_auth` schema: keep it out of the reader
  role's grants. Update the Privacy Policy (`#privDlg`) for what is stored and where.
- **Payments:** keep card data in Stripe (Checkout/Elements) and store only Stripe customer and
  subscription ids. The paid-tier flag must be written only by a webhook handler holding a writer
  role, never by anything a browser can reach.
- **Live Edge engine / `edge_api.py` reading the DB at runtime:** that would put a DB credential
  in the Function runtime for real. Give it its own role with `SELECT` on one or two views
  (alerts for beta users), a `statement_timeout`, and connections through the pooler. If
  `edge_alerts` later records *which beta key* saw an alert, that is personal data (a key
  identifies a person): store the key's hash, not the key.
- **Chatbot with "data tools":** never let model-generated SQL run as owner or writer. Use fixed,
  parameterised queries over a read-only role restricted to public views, with a short
  `statement_timeout`. A prompt-injected chatbot with the owner URL is the same as a leaked URL.
- **More contributors or agents on branches:** once step 2's `migrate.check` is in, a PR can no
  longer change production schema from CI. Until then, keep everything on main as today.

## Sources

- Neon, Data API get started (grants, "no permission layer of its own"): https://neon.com/docs/data-api/get-started
- Neon, Managing the Data API (disable, anonymous role, `add_default_grants`): https://neon.com/docs/data-api/manage
- Neon, IP Allow (Scale plan): https://neon.com/docs/introduction/ip-allow
- Neon, History window / instant restore per plan: https://neon.com/docs/postgres/backup-restore/history-window
- Neon, Manage roles: https://neon.com/docs/manage/roles
- Vercel, Environment variables (available to build and Functions; Sensitive variables): https://vercel.com/docs/environment-variables
- GitHub, Using secrets in Actions (not passed to fork PRs; log masking): https://docs.github.com/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions
- OWASP Database Security Cheat Sheet (least privilege, separate accounts): https://cheatsheetseries.owasp.org/cheatsheets/Database_Security_Cheat_Sheet.html
- OWASP Secrets Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
- PostgreSQL docs, Row Security Policies: https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- CVE-2025-48757 (Supabase apps with RLS off, Lovable): https://nvd.nist.gov/vuln/detail/CVE-2025-48757
- MongoDB ransom wave, 2017: https://www.bleepingcomputer.com/news/security/mongodb-apocalypse-is-here-as-ransom-attacks-hit-10-000-servers/
- "Meow" attack on open databases, 2020: https://www.bleepingcomputer.com/news/security/new-meow-attack-has-deleted-almost-4-000-unsecured-databases/
- Aqua Security, PG_MEM malware on weak-password Postgres, 2024: https://www.aquasec.com/blog/pg_mem-a-malware-hidden-in-the-postgres-processes/
- Comparitech, misconfigured Firebase databases: https://www.comparitech.com/blog/information-security/firebase-misconfiguration-report/
