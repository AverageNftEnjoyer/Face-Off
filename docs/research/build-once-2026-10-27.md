# Build the site once (2026-10-27)

**Status: taken back on 2026-10-28 (Jack).** Building on GitHub cost Actions minutes (the private repo has 2,000 a month), while Vercel's own build is now ~2 min (docs/research/build-time-2026-10-27.md). The code was removed; this doc stays as the record of the design.

Item 1 of "Found, not changed" in [build-time-2026-10-27.md](build-time-2026-10-27.md), approved
by Jack. Before this change, a refresh built the bundle (and the daily run the page and lazy files)
on GitHub Actions, published the data to Neon, and then called the Vercel deploy hook. Vercel then
built the whole site again from Neon (`scripts/vercel-build.sh`, about 5 to 8 minutes). Now the
workflows that already build the bundle upload their own build to Vercel as a **prebuilt
deployment**. Vercel only receives the files.

## What runs where

| Workflow | Before | After |
|---|---|---|
| `daily-refresh.yml` | builds bundle, page, `ctx/`, `sim/ --check` → push → deploy hook | builds bundle → `deploy-site.sh inputs` → page, `ctx/`, full `sim/` → push → `deploy-site.sh build` → `deploy-site.sh deploy` (prebuilt, else hook) |
| `notes-facts.yml` | builds bundle (scope only) → push → deploy hook | builds bundle → `inputs` → … → push → `build --lazy` (page, `ctx/`, `sim/`) → `deploy` (prebuilt, else hook) |
| `matchup-reads.yml` | same as notes | same as notes |
| `live-refresh.yml` | no bundle → push → deploy hook | **unchanged** (deploy hook) |
| `roster-edit.yml` | no bundle → push → deploy hook | **unchanged** (deploy hook) |
| push to `main` (code, new images) | Vercel git build | **unchanged** (Vercel git build) |

The live refresh and the roster edit build no bundle. A prebuilt deploy there would mean the full
site build on the runner (about 3 minutes per publish, on a workflow that runs every 15 minutes).
That breaks the "no noticeable increase in Actions minutes" rule, so they keep the hook.

### `scripts/deploy-site.sh`

- **`inputs`** (a step right after the bundle). Writes the sha256 of every file in `data/` except
  `data/raw/` to `$RUNNER_TEMP/site-inputs.sha256`. These are the files the bundle just read.
- **`build [--lazy]`** (after the publish, `continue-on-error`). It first decides whether this run's
  build can be the deployment. Each "no" ends the step green with `built=false` and a notice that
  says why. The deploy step then uses the hook.
  1. `HAVE_VERCEL` (the expression `secrets.VERCEL_TOKEN != ''`, never the token) is true.
  2. The checkout is the branch tip, and no tracked file has been edited. The check runs
     `git ls-remote origin refs/heads/main` and `git diff --quiet HEAD`. If Jack pushed code
     during the run, the hook builds the newest code instead of an older one.
  3. No data file changed after the bundle, apart from notes, which are rebuilt in step 4.
     Ignored: `ledger_*`, `refresh_status.json`, `cc_decisions.json` and `.datasync.json`, which
     the site build never reads, and `veto_dist_cache.json`, a cache whose hits and misses give
     identical values. A minted `calibration.json` or a new `cc_champion.json` sends the run to
     the hook. That is what Vercel would have built from Neon.
  4. `python db/datasync.py status` (read-only URL) shows no other difference between this copy
     and Neon. The notes workflows have their own concurrency group, so a live refresh can
     publish newer results while they run. Without this check, a prebuilt deploy could roll the
     site back to older results.
  If all four pass, the step runs `build_bundle.py --notes-only` (well under a second; equal to a
  full rebuild's notes), `build_viewer.py public/index.html`, then with `--lazy`
  `context_export.py public` and `sim_build.py public`, then `write_status.py`. A real error in
  this step turns it red: it shows in the run summary, and the deploy uses the hook.
- **`deploy`**. When `built=true` and `VERCEL_TOKEN`, `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` are
  all set:
  1. `npm ci` of `scripts/vercel-cli/` into `$RUNNER_TEMP` (outside the checkout, so no
     `node_modules` ends up in a function).
  2. `pip install` uv 0.10.11 by hash.
  3. `vercel pull --yes --environment=production`.
  4. `vercel build --prod`, run with `FACEOFF_PREBUILT=1` and without the token. In that mode
     `scripts/vercel-build.sh` runs only `header_trust`, `page_smoke` and `public_files` on
     `public/`, and fails on a missing page, status feed or notes snapshot.
  5. The pulled `.vercel/.env.*` is deleted.
  6. A check that every file a function carries is tracked code, a vendored package or one of
     the build's own outputs (`viewer/data-bundle.json`, `viewer/notes-inputs.json`,
     `viewer/ledger-inputs.json`, and `api/pyproject.toml`, `api/uv.lock`, `api/.python-version`
     written by `@vercel/python`).
  7. `vercel deploy --prebuilt --prod`, which waits until the deployment is ready.

  `.vercel/` and the builder's files are always removed afterwards. Any failure prints a
  `::warning::` and calls the deploy hook. A missing hook secret is a warning, as before.

## Never breaking the site

- No new secret, or only some of them: the hook, exactly as before.
- Prebuilt deploy fails (CLI install, pull, build, a check, upload, the deployment itself): the
  hook. Tested locally with an invalid token: `vercel pull` failed, the step printed the warning
  and called the hook.
- A deployment that fails is never promoted. The live site keeps the last good one. This holds
  both for a failed prebuilt deploy and for a hook build that fails.
- The checks that ran in Vercel's build still run before every prebuilt upload, on the folder
  that is uploaded: `checks/header_trust.py` first, `checks/page_smoke.py`, and
  `checks/public_files.py` last.

## Pushes to main (code and images)

Code pushes keep Vercel's git build (`git.deploymentEnabled`, `ignoreCommand` and `buildCommand`
are unchanged). It is the one path that always deploys new code, needs none of the new secrets,
and costs no Actions minutes. Moving code deploys to Actions would mean another full site build
in a workflow (`ci.yml` builds only a 3-team check, and it is the security work's file), so it
was left out.

The daily refresh's image commit (about half of the daily runs) also still deploys through
Vercel's git build. On those runs the deploy steps are skipped, as the hook was before, so the
site never deploys twice. Skipping Vercel's build for those commits would need an
`ignoreCommand` on the commit message. Vercel also runs the ignored-build step for deploy-hook
builds (community reports; nothing official says otherwise), so a later live-refresh hook at
that same commit would then be skipped as well. Not done.

## Output identical (checked here)

Same data and pinned `FACEOFF_GENERATED_AT`, in a scratch copy of the repo:

- **The full build vs the workflow build.** The full build ran the steps of
  `scripts/vercel-build.sh` after the pull. The workflow build ran bundle → `inputs` → page,
  `ctx/`, `sim/` → `deploy-site.sh build`'s commands. Both produced **1,745 files, byte for byte
  identical**: `index.html`, `status.json`, `img/` (including the six self-hosted `woff2`
  fonts), `pairs/`, `notes/`, `ctx/` and `sim/`. `viewer/data-bundle.json` and
  `viewer/notes-inputs.json` were also identical after the notes refresh. The data files were
  unchanged after the site step and after the full test suite, so the fingerprint does not send
  every run to the hook.
- **`vercel build` (CLI 63.1.2, offline, `FACEOFF_PREBUILT=1`).**
  - `.vercel/output/static/` equals `public/` (1,745 files). The only difference is the empty
    `pairs/<v>/e/<event>/` folders, which have no files and are not served.
  - `config.json` has every `vercel.json` header: the six security headers including
    `Content-Security-Policy` on every path, and the `Cache-Control` rules for `/`, `/img/`,
    `/status.json`, `/pairs/` and `/notes/`.
  - It has the `cleanUrls` routes (308 from `*.html` and `index`) and the `api/` routes.
  - It has two functions, `api/notes_api.func` and `api/edge_api.func`: `python3.12`,
    `maxDuration` 10, `excludeFiles` applied (`edge_api` without `viewer/`), and `notes_api`
    with `viewer/notes-inputs.json`.
  - No environment value is written into the output (a probe value was searched for).
- **Found and handled.**
  - `vercel build` puts into a function every file in the folder that `excludeFiles` does not
    exclude. A local `.env` went in, in the scratch test. The function check rejects it.
  - `vercel deploy --prebuilt` honours `.vercelignore` for the function files. Ours lists
    `viewer/notes-inputs.json` (and the bundle), which would leave them out of the uploaded
    `notes_api`, unlike Vercel's own build. The upload therefore runs with `.vercelignore` moved
    aside, and puts it back afterwards. The function check already allows only tracked code and
    those generated files.

Not verified here: `vercel pull` and the upload with a real token, `@vercel/python` on the Linux
runner (it ran on Windows here), and Vercel's own deployment of the prebuilt output. See "After
the push".

## Supply chain

- **CLI.** `scripts/vercel-cli/package.json` names `vercel` 63.1.2 exactly (released
  2026-10-09, more than two weeks old). `package-lock.json` pins all 383 packages with sha512
  integrity, all from registry.npmjs.org. `npm ci --ignore-scripts` installs exactly that tree,
  verifies every tarball and runs no install script; the CLI works without them, which was
  tested. This approach was chosen over `npx --yes vercel@63.1.2`, which pins only the top
  package and resolves its 382 dependencies by range on every run.
- **uv.** `@vercel/python` needs uv on PATH (outside Vercel's build image) and pins 0.10.11
  itself. `scripts/vercel-cli/uv-requirements.txt` installs that version with
  `--require-hashes --only-binary=:all:` (the Linux wheel, plus Windows for a local dry run).
- **Actions.** No new `uses:`.
- **Token.** `VERCEL_TOKEN` is only in the env of the "Deploy the site" step. It reaches
  `vercel pull` and `vercel deploy` through that environment, never a command line or a log.
  `vercel build` runs with it removed (`env -u VERCEL_TOKEN -u VERCEL_AUTH_TOKEN`). The build
  step gets only `HAVE_VERCEL` (true / false) and the read-only database URL.
- **Pulled env.** `vercel pull` writes the project's production environment to
  `.vercel/.env.production.local` on the runner, which is deleted right after the build. Values
  marked Sensitive in Vercel cannot be pulled, so every Vercel env var should be Sensitive (see
  below).
- Suggested for the security work: add `VERCEL_TOKEN` to `checks/secret_scan.SECRET_ENV`.

## What Jack must set up

1. **Vercel token.** vercel.com → avatar → Account Settings → Tokens → Create.
   - Name: `faceoff-github-deploy`.
   - Scope: the account or team that owns the project. Vercel tokens are scoped to an account
     or team, with no narrower project scope.
   - Expiration: e.g. 1 year; set a reminder to rotate it.
   - Copy it once.
2. **GitHub secret.** Repository → Settings → Secrets and variables → Actions → Secrets → New
   repository secret, name `VERCEL_TOKEN`.
3. **The two ids** as repository **variables**: the same page → Variables tab → New repository
   variable. They are not secret; secrets also work.
   - `VERCEL_PROJECT_ID`: Vercel → the project → Settings → General → Project ID (`prj_…`).
   - `VERCEL_ORG_ID`: for a team, Team Settings → General → Team ID (`team_…`); for a personal
     (Hobby) account, Account Settings → General → Vercel ID.
   - Or run `vercel link` in a local copy: `.vercel/project.json` then holds both
     (`.vercel/` is gitignored).
4. **Keep `VERCEL_DEPLOY_HOOK`.** The live refresh, the roster edit and every fallback use it.
5. **Vercel env vars.** Project → Settings → Environment Variables: make sure each one
   (`DATABASE_URL`, `FACEOFF_BETA_KEYS`, any API key) is type **Sensitive**, so `vercel pull`
   cannot download its value to a runner. The functions read them at run time; the prebuilt
   build needs none.
6. Optional: `DATABASE_URL_READ` (already planned by the security work). The new build step
   uses it when set, and `DATABASE_URL` otherwise.

Until step 2 is done, nothing changes: every workflow calls the hook as today.

## Expected time

Per deploy on Vercel: about **5 to 8 min → well under a minute** (upload and "Deploying outputs";
the files are content-addressed, so only changed files upload).

GitHub Actions, per run (estimates for a 4-vCPU runner from the measured local and run-log
times):

| Workflow | Today | Added | Notes |
|---|---|---|---|
| daily refresh (10 to 16 min) | site check 11 to 16 s, hook 6 s | about **+1.5 min** | full simulator +15 to 20 s, fingerprint 1 s; build step (status, notes, page, status feed) 10 to 15 s; deploy (`npm ci` 10 to 20 s, uv 2 s, pull 2 s, `vercel build` 10 to 20 s, upload + ready 20 to 45 s) about 60 to 90 s |
| daily refresh, image runs | | about +20 s | full simulator only; deploys through Vercel's git build as before |
| notes facts (4 to 9 min) | hook 1 s | about **+2 min** | page 5 s, context export 5 s, full simulator 15 to 20 s, the rest as above |
| matchup reads (manual) | | about +2 min | as notes |
| live refresh, roster edit | | 0 | unchanged |

Per day this is roughly +8 to 10 billed minutes (4 daily runs, minus image runs, plus 1 notes
run), against roughly 190 today (the live refresh alone is about 96, each run billed as at least
1 minute). That is about +5%, for 5 to 8 Vercel build minutes saved per deploy. If that is too
much, caching `~/.npm` (keyed on the lockfile) would save about 10 s per deploy.

## After the push

1. Add the secrets (above), then run **Actions → Daily data refresh → Run workflow**. In the run
   summary, look for "Site deployed prebuilt from this run in N s". A fallback line names its
   reason. In Vercel → Deployments, the new production deployment's source is "CLI" and it has
   no build log of its own.
2. Headers and cache rules:
   ```sh
   curl -sI https://faceoffcs.com/ | grep -iE 'content-security-policy|x-frame-options|x-content-type-options|referrer-policy|permissions-policy|cross-origin-opener-policy|cache-control'
   curl -sI https://faceoffcs.com/status.json | grep -i cache-control     # no-store
   f=$(curl -s https://faceoffcs.com/ | grep -oE 'img/[0-9a-f]+\.woff2' | head -1)
   curl -sI "https://faceoffcs.com/$f" | grep -iE '^HTTP|cache-control|content-type'   # 200, immutable, font/woff2
   curl -sI https://faceoffcs.com/index.html | grep -iE '^HTTP|location' # 308 to / (cleanUrls)
   ```
3. Functions:
   ```sh
   curl -s -o /dev/null -w '%{http_code}\n' 'https://faceoffcs.com/api/notes_api'   # 400 (no params): the function answers
   curl -s -o /dev/null -w '%{http_code}\n' -H 'Authorization: Bearer not-a-key' https://faceoffcs.com/api/edge_api   # 401
   ```
   Then open a match card's notes on the site; they load through `api/notes_api` from the
   function's own snapshot.
4. The data is this run's: `curl -s https://faceoffcs.com/status.json` shows the
   `generated_at` / `data_hash` of the run's bundle (in the bundle step's log).

## Rolling back

- **No code change:** delete the `VERCEL_TOKEN` secret, or one of the ids. Every workflow goes
  back to the deploy hook on its next run.
- **A bad deployment:** Vercel → Deployments → the previous good one → Promote to Production
  (Instant Rollback).
- **The code:** revert the commit. That restores the hook steps, `--check` in the daily site
  check and the old `scripts/vercel-build.sh`. `scripts/deploy-site.sh` and
  `scripts/vercel-cli/` go with it.
