# Handoff for the next Claude session (written 2026-10-26)

You are picking up Faceoff Analytics (a CS2 match prediction and analytics site) from a long
session that ran out of room. This file is the bridge. Read it top to bottom once, then follow
"Where to start" (section 2). Everything below was true when it was written; verify anything
you are about to act on (files move, data changes daily).

Read in this order before doing anything:

1. `CLAUDE.md` (repo rules, binding: Privacy/Terms upkeep, build for scale, conventions).
2. `ARCHITECTURE.md` (map of folders, modules, data files, workflows; the change log at the
   top records what changed and why, newest first).
3. This file.
4. `docs/live-edge/plan.md` (the active plan: model vs Polymarket, phases A to K).

---

## 1. Who you are working for, and how they work

- The owner is Jack (GitHub `AverageNftEnjoyer`). He types fast with typos; read for intent.
  He wants decisive, thorough work, and dislikes "half-baked" changes, vibe-coded UI
  ("pills", Tailwind-style boxes) and being asked questions he cannot reasonably answer.
- **Pushing:** by default Jack pushes, not Claude (memory `user-pushes.md`). He explicitly
  asked for this session's work to be committed and pushed to `main`; that was a one-time
  instruction. Do not push again unless he asks.
- **Branches:** normal work happens on `main` in `D:\Face-Off` (no side worktrees). Exception:
  staged programs (the Living Prediction stages, and each Live Edge sub-prompt) are built on
  their own branch, `claude/<name>`, and Jack merges. The Live Edge plan says so explicitly.
- **Tests:** never add tests to the suite unless Jack asks or an existing check needs it
  (e.g. registering a data file). Check a change once with a throwaway script in your scratch
  space, then delete it. Never pin live-data values in `tests/`.
- **UX work:** no test suite; rebuild the page and check a screenshot. For any visual change:
  `python viewer/build_bundle.py viewer/data-bundle.json && python viewer/build_viewer.py out/index.html`,
  then screenshot (section 9 has the headless-Chrome recipe).
- **UI rules he gave (binding):** links underline on hover; no colour/row highlight hovers; no
  pill/box/outline hover effects anywhere; dialogs close from their X alone (no extra "Close"
  button); titles in a panel share one font size; no wasted empty space; the phone layout
  matters as much as desktop. The pill rule is also written in `CLAUDE.md`.
- **Writing:** plain, direct; the site's copy avoids hype. Never claim the model is "+EV" or
  profitable anywhere public (see Live Edge gates).
- Another Claude session sometimes works in the same checkout at the same time (it did the
  tournament-page redesign on 2026-10-26). Before committing, look at `git status` and
  `git diff` for changes that are not yours; ask or stage only your own hunks.

## 1A. Decisions since this file was written (2026-10-26, cloud session)

- **Sub-prompt A: APPROVED by Jack (2026-10-26).** Its purpose in his words: keep the public
  site analytics-only; everything market-related stays behind the gate. Start B.
- **B scope: backend only.** Polymarket client (Gamma + CLOB, stdlib, rate limits read from
  Polymarket's docs, back-off on 429/5xx), the mapping, the coverage report. Nothing on the
  site until the plan's gates pass (no prices, no +EV, public or beta).
- **Mapping storage: a NEW Neon table** (written as deltas, growth stated in a comment), not
  a `data_files` JSON file.
- **Beta access and alerts (decided):** no accounts or login. Beta access stays the server-side
  key from A (one shared key, or one per tester; no code change either way), minted only when
  Sub-prompt G has something to show. Alerts (Sub-prompt K) go to ONE private Telegram channel
  that Jack invites beta users into: the engine posts with one bot token (an env secret), and
  nothing per user is stored. Per-user alerts later, if wanted: a Telegram bot (`/start <key>`)
  on per-tester keys. The Privacy Policy names the channel when K ships.
- **Cloudflare live trigger: deleted** (commit on `claude/relaxed-pascal-x77a9i`).
- **Cloud sessions:** the environment needs these allowed hosts: `gamma-api.polymarket.com`,
  `clob.polymarket.com`, `ws-subscriptions-clob.polymarket.com`, `docs.polymarket.com`, the
  Neon host; the `DATABASE_URL` secret; setup script
  `pip install -r requirements.txt && python db/datasync.py pull --build`. First check in a new
  cloud session: can it reach Polymarket and connect to Neon (Postgres on port 5432 may not
  pass the cloud proxy even when allowed). Cloud sessions push only to their assigned
  `claude/...` branch.

- **Terms gate: owner decision (2026-10-26).** Jack decided the Terms and Privacy Policy changes go
  live now and his lawyers review them later; invited beta testers (Jack first) may see model vs
  market. Applied on `main`: Terms (Sections 2, 3, 5, new 5A, 6, 11, 23) and Privacy (Sections 1, 2,
  3, 5, 8, 12), `TOS_VERSION` "2026-10-26"; research and open questions for counsel in
  `docs/live-edge/terms-draft.md`. The beta page is `faceoffcs.com/#beta` (unlisted; the server
  checks the key; nothing beta is in the page's data). Jack's key was rotated after it was pasted in
  chat; keys never go in chat. Sub-prompt B (market mapping) is built on
  `claude/live-edge-b-market-mapping`, awaiting sign-off.

## 2. Where to start

**The next task is Live Edge Sub-prompt B: market mapping** (section 5.3), after Jack signs
off Sub-prompt A (done, section 5.2). Concretely:

1. Read `docs/live-edge/plan.md` in full; sections 3 and 8 are global constraints for every
   sub-prompt.
2. Ask Jack (one short message) whether he signs off Sub-prompt A, unless he already did.
3. Create branch `claude/live-edge-b-market-mapping` from `main`.
4. Do Sub-prompt B as specified (details and starting research in 5.3). End with a report:
   what was built, acceptance pass/fail with numbers, the next gate's status. Stop and wait.

If Jack instead asks for something else (site UX, data, model), do that first; the plan waits.

## 3. State of the repository at handoff

Everything from this session is committed and pushed to `main` (Jack's instruction), in these
groups (see `git log`):

- **Live Edge A** (`api/_beta.py`, `api/edge_api.py`, `vercel.json` function entry,
  `docs/live-edge/{plan,a-beta-gating,terms-draft}.md`). Built on
  `claude/live-edge-a-beta-gating`, merged by fast-forward at Jack's request.
- **Neon egress fix** (page cache index tables + binary bytea reads): `collectors/lpfetch.py`,
  `collectors/collect_liquipedia.py`, `db/queries.py`, `docs/data-in-neon.md`.
- **Live trigger + watch windows**: `viewer/events.py` (`watch_windows`, `MATCH_LEAD/TAIL`),
  `pipeline/daily_refresh.py` (uses it), `viewer/write_status.py` (`status.json` gains
  `watch`), `scripts/live-trigger/` (Cloudflare Worker, NOT deployed), `docs/live-trigger.md`,
  a comment in `.github/workflows/live-refresh.yml`.
- **Tournament page redesign** (`viewer/template.html`), by the other session; included at
  Jack's request ("all the work").
- `ARCHITECTURE.md` change-log entries for all of the above.
- This file.

Rollout notes for what was just pushed:

- The page-cache fix takes effect after the next refresh that publishes data writes the new
  `data/raw/pages_index.json` (with `tables`). Until then, Vercel builds fall back to scanning,
  exactly as before. Verified: bundles are byte-identical with the new index, the old index
  and a full working copy.
- `status.json` now carries `watch`. Nothing reads it yet except the (undeployed) Worker; the
  Live Edge engine (Sub-prompt D) should use it to decide when to poll.
- `/api/edge_api` deploys as a Vercel function. With no `FACEOFF_BETA_KEYS` set it refuses
  everyone (fails closed). That is intended.

## 4. Infrastructure and money (decided this session)

### Neon (Postgres)

- Project `FaceOffAnalytics` (id `frosty-sea-57404712`), branch `production`
  (`br-damp-sea-b5ycasv5`), AWS us-east-2, Postgres 18. Connection string only in `.env`
  (`DATABASE_URL`) and GitHub/Vercel secrets. **Never print it.** `pgconn.redact` exists.
- **Plan: Launch** (upgraded 2026-10-26; billing cycle restarted that day). Compute fixed at
  **0.25 CU** (autoscaling 0.25 to 0.25), scale-to-zero after 5 min ON, one branch, one compute,
  history retention 6 h. Jack set a $15 spending notification and a $20/month Privacy.com card.
- Expected cost: about $4/month (database awake ~4 to 5 h/day). Hard worst case with 0.25 CU:
  ~$19.75/month (awake all month). Transfer included: 500 GB/month; current use ~15 to 30 GB.
  Keep the compute at 0.25 CU: it is what makes the $20 a real ceiling (Neon's spending
  "limit" only emails).
- Visitors never touch Neon (the site is static; `api/notes_api.py` reads no database), so
  0.25 CU does not affect page speed. Only jobs (refresh, build, ledger, CI) use it.

### Why the egress investigation happened (2026-10-26)

The Free plan's 5 GB egress was ~80% used five days after data moved into Neon (2026-10-22).
Findings, with numbers (read-only investigation, all aggregates):

- `data_files` holds 940 files, 22.8 MB gzip (raw/pages 21.0 MB, 878 Liquipedia pages).
- psycopg read `bytea` in text format, i.e. hex: every file read cost 2x. Fixed (binary).
- A Vercel site build (lazy mode, `FACEOFF_DATA_STORE=neon`) opened 757 of 878 cached pages,
  all for three whole-cache scans (team-code aliases, team icons, page redirects). Fixed: the
  index carries those tables; a build now opens 42 pages (2.1 MB). Per build ~44 MB -> ~11 MB.
- Still open (not fixed, cheap on Launch): the daily refresh reads the whole prediction ledger
  ~12 times per run (5.26 MB each: `ledger_refresh` x4, `ledger_verify` x2, cc shadow x2, refit
  x1, cc control x3) and the whole context store (7.05 MB) ~3 times per run plus once per build
  and per CI run. Fix if Jack wants Free again: read once per process, keep appends in memory.
- Production builds per day: 29 (Oct 22), 25 (Oct 23), then 4 to 13. Each push to `main`
  costs a build (~11 MB now) plus a CI run (~7 MB).
- GitHub Actions caches the data working copy; pulls since Oct 23 download <0.05 MB.

### GitHub

- Repo `AverageNftEnjoyer/Face-Off`, **private**. `gh` is logged in on this machine (Jack did
  `gh auth login` 2026-10-26). In Git Bash, call `gh api repos/...` without a leading slash
  (MSYS rewrites `/users/...` into a Windows path).
- **Actions minutes are a real constraint**: private repos bill every job at least one minute.
  Oct 19 to 26 (8 days): daily refresh ~463 min (44 runs), CI ~468 (109 runs, mostly the Oct
  22 to 23 push burst), notes ~67, live ~57, validate ~47. Roughly 2,000 min/month at a normal
  pace, about the free allowance. Jack has not confirmed his plan or spending limit.
- GitHub's schedule is best effort: `live-refresh.yml` (cron every 15 min) actually ran ~6
  times a day; `validate.yml` (hourly) ~5 times a day.

### Vercel

- Site: `https://faceoffcs.com/` (the old `cs2faceoffanalytics.vercel.app` redirects there). Build: `scripts/vercel-build.sh` (pull
  from Neon `--build`, bundle, page, smoke, context export, sim, `status.json`). Production
  deploys on push to `main`, plus deploy hooks from the refresh workflows. Previews are off.

## 5. The Live Edge plan (the active program)

`docs/live-edge/plan.md` is the full text, Jack's own. Summary: compare the model with
Polymarket prices, pre-match first, in-play later; the ledger judges everything; nothing
user-facing until its gate passes; alerts are a review queue ("look into it"), never a trade;
no order placement ever inside this plan; beta-only display enforced server-side; the Terms
(Section 5 today says no wagering facilitation of any kind) must be rewritten and legally
reviewed before anyone, beta included, sees a +EV figure.

### 5.1 Order and gates

A (beta gating + Terms draft) -> B (market mapping) -> C (ledger extension) -> D (engine
skeleton) -> E (pre-match price poller) -> F (market scoring) -> GATE: model must beat the
market on the ledger, else stop -> G (pre-match beta display, also needs the Terms gate) ->
H (live feed selection) -> I (in-play model) -> J (in-play validation) -> K (in-play beta
display, only if J passes). Jack signs off after each one. Each sub-prompt: its own branch,
ends with a report and acceptance check, then stop.

### 5.2 Sub-prompt A: DONE (awaiting Jack's sign-off)

- `api/_beta.py`: beta keys. The allowlist is the env var `FACEOFF_BETA_KEYS`
  (`label:sha256(key)` entries, comma/newline separated); the server stores no key. Key only in
  `Authorization: Bearer <key>` (never a query string); constant-time compare against every
  entry; fails closed (no list = nobody). No database read per request (plan section 8).
  `python api/_beta.py new LABEL` mints (prints the key once + the entry), `list` shows labels.
  Leading underscore: Vercel does not serve `_`-prefixed files in `api/` as endpoints.
- `api/edge_api.py`: `GET /api/edge_api`, 401 + no data without a key; a beta key gets
  `{"ok": true, "edges": [], "status": "no market data yet"}`. `private, no-store`,
  `Vary: Origin, Authorization`, CORS only from `FACEOFF_SITE_ORIGIN` (default the site).
- Acceptance run (local server): no key / wrong key / key in query / Basic scheme / revoked /
  no allowlist -> all 401; valid Bearer key (either header case) -> 200 empty. Details in
  `docs/live-edge/a-beta-gating.md`.
- Trade-off Jack should know: adding/revoking a key needs a Vercel redeploy (env change).
- `docs/live-edge/terms-draft.md`: proposed Section 2 definitions, rewritten Section 5, new
  5A Beta Features, additions to 6, 11, 23; 7 questions for counsel; the Privacy Policy changes
  Sub-prompt G will need. NOT applied. Applying it later = edit `#tosDlg` in
  `viewer/template.html`, set dates, bump `TOS_VERSION` (CLAUDE.md rules).

### 5.3 Sub-prompt B: market mapping (NEXT)

Objective (from the plan): map Polymarket CS2 markets to Faceoff matches. Deliverable: a
mapping table (market id, Faceoff match id, team-name normalization rules, market resolution
rules) plus a coverage report (what fraction of upcoming matches have a liquid market).
Acceptance: every match in the next tournament round has a stated mapping or a stated reason
for none; thin markets flagged, never silently included. Do not guess mappings, do not map by
team name alone where names collide, do not touch the ledger.

How to start:

1. Research Polymarket's public APIs from their own docs (do not rely on memory; the plan
   requires limits to be read from the provider's docs and a request budget stated):
   the Gamma API (market and event metadata: market id, question, outcomes, end date, tags,
   slug) and the CLOB API (order book, best bid/ask, spread; also a websocket for real-time
   prices, which E and later phases should prefer). Market data reads need no key. Find: how
   CS2 / Counter-Strike markets are tagged or categorized, how a market's resolution rules are
   stated (map vs series, overtime, forfeit, walkover), and rate limits.
2. Faceoff match identity: matches live in the bundle `data.events[*].matches[*]` with `id`,
   `t1`, `t2`, `when` (ISO with offset), `day`, `bo`, `stage`, `finished`; event `slug`,
   `name`, `tier`. Team names are Liquipedia page names; aliases and redirects exist
   (`collect_liquipedia.cached_aliases`, `cached_page_redirects`, `data/team_aliases.json`).
   Ranked teams: `stats.elo_rank`. Do not map by name alone: also require the event/date window
   and the format (a series market vs a map market are different things).
3. Where the mapping lives: decide with Jack, but the plan's rules point to a small data file
   (Neon `data_files`, like every other data file) or a new Neon table written as deltas.
   Size it for growth (CLAUDE.md "Build for scale": write how it grows in a code comment).
4. "Liquid": define with numbers from the API (spread, depth at best ask, volume) and state the
   thresholds in the report; plan section 3 says thin quotes are excluded, not averaged in.
5. Report with the coverage numbers for the next round of tracked matches (PGL Masters
   Bucharest 2026 and Stake Ranked Episode 5 were running at handoff).

### 5.4 Notes for later sub-prompts (so they do not have to rediscover these)

- **C (ledger extension):** the ledger is the Postgres table `prediction_ledger` (ADR-L4),
  append-only with a hash chain (ADR-L1, L2), schema 3 since Stage 2 (`raw_probability`,
  `published_probability`, `calibration_version`; ADR-L5). Market data must go in NEW columns
  or a NEW table beside the published call, never altering existing columns or rewriting
  history. `checks/ledger_verify.py` must pass unchanged. Read `docs/architecture/
  prediction-ledger.md` and the ADRs first.
- **D (engine skeleton):** use `status.json` `watch` windows (or `events.watch_windows` on
  the bundle) to decide polling vs idling: one rule shared with the live refresh. Connect via
  the Neon pooler; tolerate the compute waking (0.25 CU, scale-to-zero). One Neon write per
  state change, fan out from memory, no per-request queries (plan section 8). Host: ~$5/month
  (Fly.io / Railway / a small VPS); Jack decides. The beta gate is importable: `import _beta`
  (the `api` folder is in `paths.CODE_DIRS`).
- **E (poller):** prefer Polymarket's websocket; state the request budget; back off on 429/5xx.
- **F (scoring):** closing-line value and log loss vs market, liquid markets only in the
  headline. The existing calibration (Stage 2, `data/calibration.json`, ADR-L5) and the ledger
  metrics (`ledger/ledger_metrics.py`) are the starting point.
- **H (live feed):** PandaScore and GRID are the candidates (GRID is CS2's official data
  partner). Both paid for live data; prices unknown at handoff. HLTV scorebot scraping is
  banned; Liquipedia must never be polled at live speed (its API asks for >= 2 s between
  requests, 30 s for parse requests; `collectors/lpfetch.py` enforces 2.5 s).
- **I (in-play):** the court shows the model's band ("Uncertainty: +-x%" now lives in The Read
  panel). In-play must update on map score first; never compare a pre-match probability to a
  live market.

## 6. Other open decisions and loose ends

1. **The Cloudflare live trigger**: DELETED 2026-10-26 at Jack's decision (it was never
   deployed). The rest of this item is history. It was built and tested (fake GitHub) but NOT deployed. Jack's later direction (the Live Edge engine)
   supersedes it, and it would add GitHub Actions minutes (a run per 5 min of tournament play).
   Recommendation given: do not deploy; keep `watch` windows for the engine. Ask Jack whether to
   delete the Worker files.
2. **Actions minutes:** Jack should check github.com > Settings > Billing (plan, spending
   limit). If minutes run out with a $0 limit, every workflow stops, the daily refresh too.
3. **Remaining egress waste** (ledger read ~12x per daily run, context store 3x): not urgent
   on Launch. Fix only if Jack asks.
4. **Court layout at 1100 to 1320 px wide** (sidebar beside the court): the centre column is
   cramped; the left match arrow can hide behind the left team's percentage, and the right
   team's percentage overlaps its logo. Was cramped before the score badge too. Offered a
   layout rework; not done.
5. **Stats page "one box, fills to the footer" fix** (flat panels inside the tab box, the
   box sized to the window by `recFit()`): committed earlier by Jack's "UX Design" commit or in
   this push; the last screenshots were taken but not reviewed. Check `#record` on desktop
   (1600x1000, 2000x1200) and phone.
6. **Terms draft** needs Jack + counsel before Sub-prompt G.
7. Model unchanged throughout this session (no predictor/config changes), except Stage 2
   calibration earlier (ADR-L5) and the roster penalty change the other session made.

## 7. What changed on the site this session (so you recognise it)

- **Rankings** (`#rankings`): ranked = a Faceoff Elo and a series of ANY tier in the last 90
  days (`events.rank_active` / `ranked_teams`; was rated S/A only). 70 teams ranked at
  handoff (was 45); fetch_assets now fetches every ranked team's page. The model's own active
  pool (`backtest.ACTIVE_DAYS`) is unchanged. `thinTeam` (low-confidence flag) still means
  "no S/A series in 90 days", now from the newest rated result. Phone: card list (rank +
  move, logo, name, Elo, 30-day record; no lineup); the header line and team count removed.
- **Footer:** "Analytics & Prediction Engine" (plain text, styled like the "Updated" text);
  "CS2 match prediction engine" and "/ CS2" removed.
- **Matchup court** (home and match pages): tournament logo (transparent art) instead of the
  "CS2 * Bo3 * event" line; the predicted series score replaces "VS" (each digit in its
  team's colour, no plate or outline); the arrows stay; "Uncertainty" moved into The Read.
- **The Read panel** (Overview tab): titled "The Read", starts with the uncertainty line; all
  panel titles (Simulated veto, Series score distribution, The Read) share one style; Overview
  keeps the fixed tab-box height; a Bo5's six scorelines fit (tighter rows) and the rows spread
  to fill the column.
- **Policy dialogs:** X only, white on hover, no box.
- **Stats** (`#record`): three tabs (Calls, Tournaments & teams, Highlights), one box,
  paged lists sized to fit; Calls has a "Series" column (Bo1/3/5).

## 8. Earlier, still relevant: the Living Prediction program

Five stages, documented by ADRs in `docs/architecture/`: Stage 1 the prediction ledger
(ADR-L1 to L4: append-only, hash chain, backfill, Postgres store), Stage 2 rolling
recalibration (ADR-L5: slope-only Platt, `data/calibration.json`, daily refit, rollback flag
`model/calibration.py CONFIG`), Stage 3 champion/challenger (ADR-L6). The daily refresh runs
record + score + verify + shadow + refit + control. Never hand-edit the ledger. Branch-only for
these stages; Jack merges.

## 9. Practical recipes (Windows machine)

- Shells: Git Bash (POSIX) and PowerShell are both available. In PowerShell there is no `!`
  prefix and no `&&` (use `;` and `if ($?)`). Python is `python` (3.13), Node 24 (`npx`).
- **Site build:** `python viewer/build_bundle.py viewer/data-bundle.json` (several minutes),
  then `python viewer/build_viewer.py out/index.html`, `python checks/page_smoke.py out/index.html`.
- **Tests:** `python -m unittest discover -s tests` (180 tests, 6 skipped at handoff).
- **Screenshots:** headless Chrome at `C:/Program Files/Google/Chrome/Application/chrome.exe`
  with `--headless=new --hide-scrollbars --window-size=W,H --virtual-time-budget=8000
  --screenshot=OUT "file:///D:/Face-Off/out/index.html#home"`. Headless Chrome has a ~500 px
  minimum window width, so for phone width load the page in a 393 px `<iframe>` from a small
  wrapper HTML in your scratch folder (`--allow-file-access-from-files`). The Terms bar covers
  the bottom of shots; to read the footer, dump the DOM (`--dump-dom`) instead. To click
  something before the shot, copy `out/index.html` to a probe file with a small `<script>`
  appended, and delete the probe afterwards.
- **Data working copy:** `data/` is gitignored; Neon `data_files` is the record. `python
  db/datasync.py local` shows local changes (no database); `pull` / `push` sync. Lazy reads
  (`FACEOFF_DATA_STORE=neon`) are what a Vercel build uses. To test a build without touching
  Neon, set `DATABASE_URL=postgresql://nobody@127.0.0.1:1/none` for that process.
- **Read-only database probes:** set `conn.read_only = True`, return only aggregates
  (`count`, `sum(octet_length(...))`), never full rows. Never print the connection string.
- **Memory** (persists across sessions): `C:\Users\Jack\.claude\projects\d--Face-Off\memory\`
  (index `MEMORY.md`); it holds the owner preferences above.
