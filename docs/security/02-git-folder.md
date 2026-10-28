# 02. Exposed .git folder (and other dotfiles, backups, data dumps)

**Verdict:** Not exposed (but must stay that way). **Severity if exploited:** Critical. A served `.git` or `.env` would leak the Neon `DATABASE_URL`, which gives read/write access to all site data, plus the whole source and its history.

## In plain English

Some web hosts publish the project folder as it sits on disk. Hidden folders and files go out with it: `.git` holds the full code history, `.env` holds passwords, and there may be backups like `index.html.bak` or `dump.sql`. Bots scan the internet all day for `/.git/config` and `/.env`. Once they find one, tools such as `git-dumper` rebuild the whole repository, history included, and scripts pull every password and API key out of it. For Face-Off, the prize would be the Neon `DATABASE_URL` (full control of the data), the OpenAI key, and the Vercel deploy hook.

Face-Off is safe from this today. Vercel serves only the `public/` folder that the build creates, and that folder holds only generated page and data files. The live site returns 404 for `/.git/HEAD`, `/.git/config` and `/.env`. No real secret has ever been committed to git, and the GitHub repo is private.

## How the attack works

- **Mechanism.** A static host or web server whose document root is the repo checkout (for example Apache or nginx pointed at the project folder, or an FTP upload of the whole folder) serves `/.git/HEAD`, `/.git/config`, `/.git/index` and `/.git/objects/..`. Even with directory listing off, `.git/index` and the packfiles can be fetched by their known names, so tools like [git-dumper](https://github.com/arthaud/git-dumper) can rebuild the full repository and every past commit. A secret that was committed once and deleted later can still be recovered. `/.git/config` sometimes holds a remote URL with a token in it (`https://user:token@github.com/...`). `.env`, `*.bak`, `.DS_Store` (which lists file names), `.vscode/` and `.sql`/`.db` dumps leak the same way.
- **Real incident: EMERALDWHALE (Oct 2024).** Attackers scanned about 500 million IPs for exposed Git config files (and Laravel `.env` files), took more than 15,000 cloud and email credentials, and cloned more than 10,000 private repos with them ([Sysdig](https://sysdig.com/?p=95901), [The Register](https://www.theregister.com/2024/10/31/emeraldwhale_credential_theft)).
- **Secrets in git history.** This risk is separate from the host. If the repo is (or later becomes) public, or a GitHub token leaks, every secret ever committed can be read from history. OWASP's Secrets Management Cheat Sheet says to scan history and to rotate any secret that was committed, not just delete it.
- **Vercel specifics.** In a project with `"outputDirectory"`, Vercel serves only that folder's static files plus the function routes under `api/`. Other repo files are not served over HTTP. They are still uploaded as build source, and they go into a function bundle unless excluded. `.vercelignore` controls what is uploaded to Vercel at all ([Vercel docs](https://vercel.com/docs/deployments/vercel-ignore)). Vercel also leaves `.git`, `.env*`, `.vercel` and similar out of uploads by default.

## Does it apply to Face-Off?

### What Vercel serves

- `vercel.json:6` sets `"outputDirectory": "public"`, so only files the build writes into `public/` are served as static files.
- `vercel.json:5` and `scripts/vercel-build.sh:2` define the build. It writes into `public/` only:
  - `index.html` (`viewer/build_viewer.py`), plus the files beside it: `img/`, `pairs/`, `notes/`;
  - `ctx/` (`context/context_export.py:99,110`);
  - `sim/` (`viewer/sim_build.py:121,148`);
  - `status.json` (`viewer/write_status.py`).
  All of these are display data generated for the page. `db/datasync.py pull --build` writes into `data/`, which is not served.
- `.gitignore:48` lists `public/`, so it is never committed. Vercel builds it fresh from the git checkout on every deploy (`vercel.json:7-13`: only `main` deploys, through git integration). The local `public/` (it exists in `D:\Face-Off\public`) is therefore never what ships. There is no `.vercel/` folder locally, which means the CLI project link (`vercel link` / `vercel deploy`) is not set up on this machine.
- `vercel.json:58-66` are the functions. Their bundles leave out `data/**, public/**, tests/**, docs/**, .claude/**, .github/**` (and `viewer/**` for `edge_api`). Function files are executed, not served as source. `api/_beta.py` starts with `_`, so Vercel does not make it a route.
- **No `.vercelignore` exists.** This is harmless with git-integration deploys: `.env` is gitignored (`.gitignore:17-18`) and so is never in the checkout Vercel builds. It would matter if someone ran `vercel deploy` from `D:\Face-Off`. Vercel's default ignore list skips `.env*` and `.git`. Other untracked local material (`data/`, `.claude/`, `out/`, and `.vscode/`, which is ignored by `.gitignore:24` and untracked but present on disk) would be uploaded as build source and kept in the Vercel deployment's Source view, though it would still not be served.

### Live checks (2026-10-27, `curl -s -o /dev/null -w "%{http_code} %{content_type} %{size_download}"`, GET https://faceoffcs.com + path)

| Request | Result |
|---|---|
| `/` | 200 text/html, 4,271,805 bytes (the page) |
| `/.git/HEAD` | **404** text/plain, 79 bytes |
| `/.git/config` | **404** |
| `/.git/` | **404** |
| `/.env` | **404** |
| `/.env.local` | **404** |
| `/.env.production` | **404** |
| `/vercel.json` | **404** |
| `/requirements.txt` | **404** |
| `/api/_beta` | **404** |
| `/.DS_Store` | **404** |
| `/api/_beta.py`, `/api/notes_api.py`, `/api/edge_api.py` | 308, 15-byte body (a redirect; the target was not captured, see below). No source served. |
| 15 more paths (`/.vscode/settings.json`, `/.claude/settings.local.json`, `/index.html.bak`, `/data/`, `/scripts/vercel-build.sh`, `/paths.py`, `/viewer/notes-inputs.json`, `/viewer/data-bundle.json`, `/.github/workflows/ci.yml`, `/package.json`, `/api/requirements.txt`, `/backup.zip`, `/.gitignore`, even `/status.json`) | 403, `<title>Vercel Security Checkpoint</title>`, header `X-Vercel-Mitigated: challenge` |

The 403s are not a verdict on those paths. After about 15 quick requests, Vercel's bot protection began sending this client a challenge, as the legitimate `/status.json` shows. That is a good sign in itself: rapid scanning of sensitive paths gets challenged. The 404s came before the challenge began and are genuine. None of the challenged paths can be served anyway, because none of them is ever written into `public/` by the build (see above). One follow-up request was challenged too, so I could not see the 308 `Location` for `/api/*.py`. It is most likely Vercel normalising the function path, since `/api/_beta` without the extension returns 404. **Not verified:** re-run that check later from a fresh IP (`curl -sI https://faceoffcs.com/api/notes_api.py`) to confirm the redirect target and that no source comes back.

### The git repository: committed secrets

- **Repo visibility:** `gh repo view --json visibility` returns `{"isPrivate":true,"nameWithOwner":"AverageNftEnjoyer/Face-Off","visibility":"PRIVATE"}`.
- **Remote URL holds no token:** `git remote -v` shows `https://github.com/AverageNftEnjoyer/Face-Off.git`.
- **Tracked sensitive files (current tree, 766 files):** no `.env`, `.pem`, `.key`, `.bak`, `.DS_Store`, `.vscode/` or `.claude/` file is tracked. The only `.sql` files are schema and migrations (`db/schema.sql`, `db/migrations/000[2-6]_*.sql`): table definitions only.
- **Ever-added sensitive file names (all 355 commits, all refs):** besides the schema files, `data/faceoff.db` (a SQLite copy of the match data) was committed by the data-refresh workflow up to commit `cda9a5d` (2026-10-22, "Data lives in Neon..."). It holds scraped public match data, not credentials. `data/raw/...` (scraped Liquipedia/HLTV pages) is in history the same way.
- **Pattern scan.** Every added line in `git log --all -p` and every tracked file was checked for Postgres URLs with a password, `sk-`/`sk-ant-` keys, GitHub tokens (`ghp_`, `github_pat_`...), AWS `AKIA`, Slack `xox*`, Google `AIza`, private-key blocks, Neon `npg_` passwords, JWTs, and generic `api_key|secret|token|password = "..."` assignments.
  - `tests/test_db_schema.py` (current lines 26, 48, 53, 61, 62, 71; first added in commit `77f89a1`) and `tests/test_db_pipeline.py` (commit `77f89a1`) contain Postgres URLs, an `npg_` value and a `SECRET...` string. These are **made-up test fixtures** for `pgconn.redact()`, with placeholder hosts such as `ep-cool-1-pooler...`, `127.0.0.1:1`, `example.com`. A local check found that the fixture `npg_` value **does not equal** the real Neon password.
  - `data/raw/pages/*.json` (e.g. commits `376fa0d`, `4b66d4d`, `fea240d`, `282d40e`) matched `sk-`. These are **false positives**: URL slugs in scraped news links ("...the-sk-lg-lineup...", "...lg-sk-agree-to-settle").
- **Direct check against the real secrets.** I took every value in the local `.env` (only `DATABASE_URL` is there) and searched all of history and the current tree for the full URL, its password part and its host. All three had **0 hits**. The value itself was never printed.
- **Beta keys.** History holds no `label:<64-hex>` `FACEOFF_BETA_KEYS` entries. Commits `2833397`, `68f4b2c` and `71efc15` mention the name `FACEOFF_BETA_KEYS` only, in docs and code (`api/_beta.py:36`).
- **Workflows.** Secrets are injected as `${{ secrets.X }}` into `env:` only: `DATABASE_URL`, `OPENAI_API_KEY`, `VERCEL_DEPLOY_HOOK`, `GITHUB_TOKEN` (e.g. `.github/workflows/daily-refresh.yml:87,170,284`, `live-refresh.yml:134`, `matchup-reads.yml:78,102`). No workflow writes a literal secret.
- **Not covered:** `FACEOFF_BETA_KEYS`, `OPENAI_API_KEY` and `VERCEL_DEPLOY_HOOK` are not in the local `.env`, so I could not search for their exact values. The pattern scan (which covers OpenAI `sk-` keys) found none. The deploy-hook URL shape (`api.vercel.com/v1/integrations/deploy/...`) was not among the patterns.

### What is safe and why

1. Vercel serves only `public/`, and the build writes only generated display data there.
2. `.env` and `public/` are gitignored, and deploys come from git, not from the local folder.
3. No real secret is in the repo or its history, and the repo is private.
4. Vercel bot protection challenges rapid probing.

### What is weak (not exposed today)

- No `.vercelignore`, so a one-off `vercel deploy` from the laptop would upload untracked local folders as build source.
- Nothing automated stops a future build step from writing something sensitive into `public/` (a debug dump, a copy of `data/`, a `.map`), and nothing stops a secret from being committed. There is no secret-scanning step in CI or the pre-push hook (`.githooks/pre-push` only builds and checks the page).
- Git history carries old scraped data and `data/faceoff.db`. This is not secret, but it all becomes public if the repo is ever made public.

## Fix plan

1. **Add a served-files allowlist check to `checks/page_smoke.py`, or a new `checks/public_files.py` run from `scripts/vercel-build.sh` after the last build step.** It walks `public/` and fails the build if any file is outside the expected set (`index.html`, `status.json`, `img/**`, `pairs/**`, `notes/**`, `ctx/**`, `sim/**`, plus any other folder the page really fetches), or if any name starts with `.` or ends in `.py .env .bak .sql .db .sqlite .map .zip .log`. It also greps every text file for the secret patterns above (Postgres URL with password, `sk-`, `npg_`, `ghp_`, `BEGIN PRIVATE KEY`).
   - *Verify:* build with a dummy `public/.env` or `public/x.bak` in place; the build must fail. Remove the file; the build must pass. Per CLAUDE.md, add the module row to ARCHITECTURE.md.
2. **Add a `.vercelignore`** in allow-list form: `/*`, then `!` lines for only what the build needs (`api/`, `checks/`, `collectors/`... the `paths.CODE_DIRS` folders, `data/raw/media/`, `data/SOURCES.md`, `paths.py`, `requirements.txt`, `scripts/`, `vercel.json`). This keeps a manual `vercel deploy` from uploading `data/`, `.claude/`, `out/`, `.vscode/` or a local `public/`.
   - *Verify:* the next git deploy still builds and the site works. In the Vercel dashboard, the deployment's Source tab lists only the allowed folders.
3. **Add secret scanning before code leaves the machine and in CI.** Extend `.githooks/pre-push` (stdlib Python, no new dependency) to scan the outgoing diff with the same patterns and refuse the push on a hit. Add the same scan as a step in `.github/workflows/ci.yml`. Also turn on GitHub **Secret scanning and Push protection** for the repo (Settings, then Code security). They are available for private repos on paid plans and free once the repo is public.
   - *Verify:* commit a scratch file that contains a fake Postgres URL with a password (the shape `checks/secret_scan.py` refuses), try to push, and confirm it is blocked; then drop the commit. Because of the redact fixtures, allow-list `tests/test_db_*.py` explicitly.
4. **Keep the repo private.** If it ever goes public, first rotate `DATABASE_URL` (Neon), `OPENAI_API_KEY` and the Vercel deploy hook as a precaution. Consider squashing or filtering history (`git filter-repo`) to drop `data/faceoff.db` and `data/raw/**`, which contain third-party scraped content.
5. **Confirm the `/api/*.py` 308 target** from a fresh network once the challenge window has passed: `curl -sI https://faceoffcs.com/api/notes_api.py`. Expect a redirect to `/api/notes_api` (the function), never a `text/x-python` body.

## Future risk

- **Accounts, payments, chatbot, Live Edge** bring more secrets: Stripe secret and webhook keys, auth/session signing keys, an LLM key for the chatbot, possibly a Polymarket/API key. Each must live only in Vercel and GitHub encrypted env vars, be read through `os.environ` in `api/` functions, and never be written into `public/`, `DATA`, `status.json` or the template. The fix-plan step 1 check catches a slip at build time; step 3 catches it at commit time.
- **Moving off Vercel** to a VPS with nginx, or to a Docker image built from the repo root: the document root must be the build output folder, never the checkout. Add `location ~ /\. { deny all; }` and a `.dockerignore` that leaves out `.git` and `.env`.
- **User data (accounts, emails, payments)** would make any data dump in `public/` or git a personal-data breach. Never export user tables to JSON files beside the page. User data stays in Neon behind authenticated functions.
- **A public repo** (open-sourcing, or a portfolio) makes history the attack surface. Run fix step 4 first.

## Sources

- Sysdig, EMERALDWHALE: 15k cloud credentials stolen in operation targeting exposed Git config files (Oct 2024): https://sysdig.com/?p=95901
- The Register, EmeraldWhale credential theft: https://www.theregister.com/2024/10/31/emeraldwhale_credential_theft
- Dark Reading, EmeraldWhale's massive Git breach highlights config gaps: https://darkreading.com/cloud-security/emeraldwhale-massive-git-breach-config-gaps
- OWASP WSTG, Review Old Backup and Unreferenced Files for Sensitive Information (WSTG-CONF-04): https://owasp.org/www-project-web-security-testing-guide/latest/4-Web_Application_Security_Testing/02-Configuration_and_Deployment_Management_Testing/04-Review_Old_Backup_and_Unreferenced_Files_for_Sensitive_Information
- OWASP Secrets Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
- git-dumper (the tool attackers use to rebuild a repo from an exposed .git): https://github.com/arthaud/git-dumper
- Vercel, Exclude files from deployments with .vercelignore: https://vercel.com/docs/deployments/vercel-ignore
- Vercel guide, Prevent uploading source paths with .vercelignore: https://vercel.com/guides/prevent-uploading-sourcepaths-with-vercelignore
- GitHub, About secret scanning / push protection: https://docs.github.com/en/code-security/secret-scanning/introduction/about-secret-scanning
