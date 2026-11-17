# Handoff for the next Claude session (updated 2026-11-09)

You are picking up Faceoff Analytics (a CS2 match prediction and analytics site,
`https://faceoffcs.com/`). This file is the bridge between sessions. Read it top to bottom once,
then follow "Where to start" (section 2). Everything below was true when it was written; verify
anything you are about to act on (files move, data changes daily).

Read in this order before doing anything:

1. `CLAUDE.md` (repo rules, binding: Privacy/Terms upkeep, build for scale, conventions).
2. `ARCHITECTURE.md` (map of folders, modules, data files, workflows; the change log at the top
   records what changed and why, newest first).
3. This file.
4. `docs/live-edge/plan.md` (the active plan: model vs Polymarket, sub-prompts A to K).
5. `docs/README.md` when you need another doc: every doc by topic folder (research findings from
   closed branches are in `docs/research/`).

---

## 1. Who you are working for, and how they work

- The owner is Jack (GitHub `AverageNftEnjoyer`). He types fast with typos; read for intent. He
  wants decisive, thorough work, and dislikes "half-baked" changes, vibe-coded UI ("pills",
  Tailwind-style boxes) and questions he cannot reasonably answer. When a choice is genuinely his,
  ask once, with a recommendation.
- **Pushing:** by default Jack pushes, not Claude (memory `user-pushes.md`). He asks for pushes
  case by case ("push to main", "push the branch"); each request covers that push only. Never push
  unasked.
- **Branches:** normal work happens on `main` in `D:\Face-Off` (no side worktrees). Staged programs
  (the Living Prediction stages, each Live Edge sub-prompt) are built on their own branch,
  `claude/<name>`, and Jack merges.
- **Tests:** never add tests to the suite unless Jack asks or an existing check needs it. Check a
  change once with a throwaway script in your scratch space, then delete it. Never pin live-data
  values in `tests/`.
- **UX work:** no test suite; rebuild the page and check a screenshot (recipe in section 9).
- **UI rules (binding):** links underline on hover; no colour/row highlight hovers; no
  pill/box/outline hover effects; dialogs close from their X alone; titles in a panel share one font
  size; no wasted empty space; the phone layout matters as much as desktop.
- **Live Edge wording (binding, memory `live-edge-wording.md`; since 2026-11-03 the Market tab shows EV,
  `docs/live-edge/plan.md` section 10):** everything else market-related is
  framed as **finding gaps between the model and the market**, with "do your own research". Never
  "bet", "lock", "pick", "guaranteed", "+EV play". No affiliate links, no trade buttons, and no
  "edge" claim until the ledger proves the model beats the market (Sub-prompt F).
- **Facts with legal weight need written proof.** Do not record a permission, licence or legal
  status as fact without a written source. (On 2026-10-26 a reported permission from Polymarket to
  use its data was withdrawn; it is NOT confirmed. See section 6.)
- Another Claude session sometimes works in the same checkout. Before committing, check
  `git status` and `git diff` for changes that are not yours; stage only your own.

## 1A. Decisions so far (2026-10-26 through 2026-11-09, newest first)

**2026-11-09 (Jack):** switch on the evidence-backed correlated series-score
fix: `predictor.CONFIG["series_sigma"] = 0.8`. It changes the split between
sweeps and full-length series, not any series winner chance. The config change
restarts the null control and supersedes open ledger entries on the next
refresh with identical series win chances.

**2026-11-09 (Jack):** record Map 1 and Map 2 calls directly to gain forward
evidence. New live champion ledger entries are schema 5 and carry the model's
full-precision raw flat pre-veto calls (the held-out map-market choice); the verifier recomputes them from
the stored snapshot. Historical entries remain schema 3 and challenger shadows
schema 4. Ledger market metrics use direct calls when present and clearly count
older series-derived map rows separately.

**2026-11-04 (Jack):** per-play ratings replace the plays below (`docs/research/ev-program-2026-11-04.md`, `docs/live-edge/g-market-tab.md`):
every match rated green / amber / Pass on the server from its live price (`engine/live_ev.py`, `engine/ev_table.json`), alerts on green and on amber at +2 points or
more, a stake guide as a share of a bank, `ev_moments` logging for a later refit (not built). Nothing is proven; first green case `dog_won_m1` is labelled unproven.
**Owner steps before it runs:** apply migration 0014 (`db/migrate.py`), deploy the engine, and only then rely on the new alert rules.

**2026-11-03 (Jack):** the Market tab is rebuilt around EV and charts, with little text (`docs/live-edge/g-market-tab.md`;
plan section 10). EV assumes the model is right and the tab says the market's close has been more accurate; Sub-prompt F
is not lifted. Model EV is before the start only; in play, plays come from the tested cases (A, B). No order book.
Discord alerts of plays (not Telegram, as first planned below) go to one channel from the engine (`engine/live_alerts.py`).

**2026-11-02 (Jack; supersede "market prices never reach the site" of 2026-10-26 and the plan's
beta-only display rule for market prices; recorded as `docs/live-edge/plan.md` section 9):**

- **Market prices are shown to everyone** in a "Market" tab on a mapped matchup (Home court, match
  pages, so a tournament's matches), with the model's published chance, the gap, the look-back result
  ("a gap is not a signal"), attribution and responsible-gambling lines. Built on
  `claude/market-tab`: `docs/live-edge/g-market-tab.md`. Urgent use: the IEM events (Polymarket lists
  ~2 weeks ahead; the tab lights up once `market_map` maps a match). The wording rule below still binds.
- **The engine** (Live Edge D/E) is always on, writes to Neon, and runs on **AWS Lightsail** (us-east-2,
  static IP, systemd + Caddy at `live.faceoffcs.com`, about $5 a month): `docs/live-edge/d-engine.md`
  (design, budget, Neon cost, the owner's deploy steps). Vercel env `FACEOFF_LIVE_ORIGIN` turns the tab's
  prices on.
- **Polymarket's Terms of Use: not read, not confirmed.** polymarket.com is blocked from the sandbox and
  docs.polymarket.com has no legal text. Jack decided to show the data publicly anyway, relying on the
  public, keyless Gamma / CLOB API. An owner decision, **not a permission**: the site's Terms give
  attribution and say Faceoff is not affiliated, nothing more. Never write that Polymarket allowed it.
- The beta gate stays for future gated features; Terms 5A says so.

- **Sub-prompt A: APPROVED and live.** Purpose in Jack's words: keep the public site
  analytics-only; everything market-related stays behind the gate.
- **Beta key: set.** `FACEOFF_BETA_KEYS` is a Production secret in Vercel (one entry, label
  `jack`). Jack's first key was pasted in chat, so it was rotated; keys never go in chat or logs.
- **Terms gate: owner decision.** Jack applied the Terms and Privacy Policy changes for Model
  Comparisons and beta keys; invited beta testers (Jack first) may see model vs market. **Lawyer
  review dropped (2026-10-26):** no outside users and no payments yet, so Jack will not pursue it
  now; do not raise it as an open item. The research notes stay in `docs/live-edge/terms-draft.md`.
- **Beta page: `faceoffcs.com/#beta`** (linked from Profile's Beta panel). The server checks the key on every request;
  nothing beta is in the page's data.
- **B scope: backend only;** the mapping in a **new Neon table** (`market_map`); markets mapped:
  the series winner and each map's winner; code in a new `edge/` folder.
- **Liquidity floor: TBD** (Jack sets it with the engine work). Until then, record spread, depth
  and fee-adjusted price for every market; label nothing liquid or thin.
- **Alerts (Sub-prompt K):** ONE private Telegram channel Jack invites beta users into; the engine
  posts with one bot token (env secret); nothing per user stored. The Privacy Policy names the
  channel when K ships.
- **Cloudflare live trigger: deleted** (never deployed). The Live Edge engine replaces it.
- **Time zones: fixed** (match times in EET, AEDT, WET/WEST and 20 more zones were read as UTC).
- **Cloud sessions** need these allowed hosts: `gamma-api.polymarket.com`, `clob.polymarket.com`,
  `ws-subscriptions-clob.polymarket.com`, `docs.polymarket.com`, the Neon host; the `DATABASE_URL`
  secret; setup `pip install -r requirements.txt && python db/datasync.py pull --build`. First
  check: can it reach Polymarket and connect to Neon (port 5432 may not pass the cloud proxy).

## 2. Where to start

**Update 2026-10-27 (the ML rebuild ran; read
[`docs/research/ml-program-2026-10-27.md`](research/ml-program-2026-10-27.md), "Outcome").** Every
model study failed its pre-registered test: the in-play model, player ratings from results, and a full
overhaul (elastic net, LightGBM, a stack, a market blend on 146 point-in-time features). None beats the
shipped engine or Elo-only, the shipped engine itself trails Elo-only (0.6182 vs 0.6159), and the
Polymarket close beats every model. The code was removed (in git at `09b52d6` on
`claude/ml-rebuild-plan-continue-npjj4l`); the write-ups are kept. What merged to `main`:
- **The recorder fix** (Live Edge C had never run): live mapping, visible failures, a
  `market_record_runs` row per pass, 1-minute in-play prices, in-play books. Migration 0007.
  **After the merge, run "Daily data refresh" by hand once**, then check
  `SELECT * FROM market_record_runs ORDER BY run_at DESC LIMIT 5`.
- **The market history backfill** (`edge/market_history.py`, manual workflow `market-history.yml`):
  every 2026 S/A series' Polymarket prices into `market_map` / `market_prices`. Not run yet; about
  1.33M rows (~440 MB) as written. Jack has not chosen a compaction (changed points only, one side:
  ~65 MB); ask before running it.
- **Rule B** (map-2 dip entry) pre-registered beside rule A in `after-map-1-2026-10-26.md`.
- Per-player stats: `player-stat-sources-2026-10-27.md`. Jack declined drafting vendor emails for now.
  No HLTV scraping.
- Offered, not decided: a beta-only "Model Lab" on `#beta` (results, backdated odds, forward-test
  progress, recorder health; served behind the key, nothing in the public page); an Elo-only
  challenger (ADR-L6).

**Read first of all: `docs/research/ml-rebuild-plan-2026-10-26.md`.** Jack decided (2026-10-26) to
rebuild the model with machine learning: a learned model replaces the factor blend, player-level
features and the market price become inputs, ML libraries allowed for training only. Work starts
2026-10-27 with the data inventory and the in-play model.

**Then (2026-10-26, late):** `docs/research/after-map-1-2026-10-26.md`, above all its last
section, "Entering during map 2". Jack's main interest now: **the team that won map 1 is under-priced
in-play** (+4.9 points 5 min after map 1), and buying it on a 5-15 point dip during map 2 (or at 60-70%)
looked better per dollar (+7 to +9% before spread) on past prices. Deep dips (50% or lower) lose. Not
proven: rules were chosen on the same data and the newer half is weaker. Jack's 0-1 reverse-sweep idea
(buy the underdog after the favourite wins map 1) was checked and fails: 11.1% came back against a
14.5% price over 433 series. Proposed to Jack, **awaiting his yes**: (1) pre-register dip rule B next to
rule A; (2) make the recorder (C) keep 1-minute prices and in-play book snapshots from start to T+4h, so
the real spread at the dip is measured. Pre-match, the market still beats the model
(`lookback-model-vs-polymarket-2026-10-26.md`). B's tournament fix (rule v2) and C are on `main`.


1. **Test the beta end to end with Jack** (key form on `faceoffcs.com/#beta`, a good key connects,
   a bad one is refused, "Forget this key" clears it, `/api/oddslog_api` 401 without a key). Jack was
   unsure it works; verify on the live site before building on it.
2. **Then Sub-prompt C (ledger extension)** on a new branch `claude/live-edge-c-ledger-extension`
   from `main`. Notes in 5.4. B is merged (2026-10-26); the next daily refresh's `pgsync` applies
   migration `0005` and creates `market_map` in production (check `schema_migrations` after it).
3. **Ask Jack for the engine host** (Fly.io, Railway or a Hetzner VPS, about $5 a month) before
   Sub-prompt D.
4. Offered and not done (do only if Jack says yes): check whether **Polymarket US** (the
   CFTC-regulated venue US users can trade on) lists CS2 markets and how its API compares with the
   international one B maps.

If Jack asks for something else (site UX, data, model), do that first; the plan waits.

## 3. State of the repository at handoff

**`main` (pushed, `0433d33`), newest first:**

- `0433d33` Beta page (`#beta`) and the Terms / Privacy Policy for model-vs-market comparisons.
- `02dcc12` The site's address is `faceoffcs.com` (endpoint origin, freshness check, README).
- `f1b5ea4` Match times: every Liquipedia time zone, with Liquipedia's own offsets.
- earlier: removal of the undeployed Cloudflare trigger; Live Edge A (beta gate); the Neon egress
  fix; match watch windows in `status.json`; the tournament-page redesign.

**Sub-prompt B is merged into `main`** (merge of `claude/live-edge-b-market-mapping`, `e8b8fad`,
2026-10-26; section 5.3). The production database has migrations up to `0004` until the next daily
refresh applies `0005` (`market_map`).

## 4. Infrastructure and money

### Neon (Postgres)

- Project `FaceOffAnalytics` (`frosty-sea-57404712`), branch `production`, AWS us-east-2,
  Postgres 18. Connection string only in `.env` (`DATABASE_URL`) and GitHub/Vercel secrets.
  **Never print it** (`pgconn.redact`).
- **Plan: Launch**, compute fixed at **0.25 CU**, scale-to-zero after 5 minutes, one branch, one
  compute. Expected about $4/month; worst case about $19.75/month (awake all month). Jack has a $15
  spending notification and a $20/month card. Keep 0.25 CU: it is what makes $20 a ceiling (Neon's
  spending "limit" only emails). 500 GB transfer included; use is about 15 to 30 GB/month.
- Visitors never touch Neon (static site; `api/notes_api.py` and `api/oddslog_api.py` read no
  database). Only jobs use it.
- Egress investigation (2026-10-26) and the fix it led to: `docs/database/data-in-neon.md`. Still open,
  cheap on Launch: the daily refresh reads the whole ledger about 12 times per run and the context
  store about 3 times.

### GitHub

- Repo `AverageNftEnjoyer/Face-Off`, **private**. `gh` is logged in on this machine. In Git Bash,
  call `gh api repos/...` without a leading slash.
- **Actions minutes:** private repos bill each job at least a minute; about 2,000 minutes/month at a
  normal pace, near the free allowance. **Jack set no spending limit (2026-10-26)**, so workflows
  never stop for minutes; overage is billed. Keep runs lean (no new schedules without need).
- GitHub's schedule is best effort: `live-refresh.yml` (every 15 min) ran about 6 times a day.

### Vercel

- Site `https://faceoffcs.com/` (the old `cs2faceoffanalytics.vercel.app` redirects there). Build:
  `scripts/vercel-build.sh`. Production deploys on push to `main` and by deploy hooks from the
  refresh workflows; previews are off. Env: `FACEOFF_BETA_KEYS` (secret, Production).

### Polymarket (read from its docs, 2026-10-26)

- **APIs, no key for market data:** Gamma `gamma-api.polymarket.com` (events, markets), CLOB
  `clob.polymarket.com` (order books), websocket `ws-subscriptions-clob.polymarket.com` (live prices).
- **CS2:** Gamma sport `cs2`, series `10310`, tag `100780`, resolution source hltv.org. One event is
  one series ("Counter-Strike: A vs B (BO3) - tournament stage"); markets `moneyline` (series),
  `child_moneyline` ("Map n Winner"), handicaps, totals. Markets stay open in play.
- **Rate limits** (per IP, throttled not refused): Gamma `/events` 500 per 10 s, `/markets` 300;
  CLOB `/books` 500 per 10 s, 500 tokens a request.
- **Fees:** sports taker fee = shares x 0.05 x p x (1 - p) (the market's `feeSchedule`).
- **Where it can be used:** the international platform (the one B maps) is close-only (no new
  positions) for the US, UK, France, Germany, Australia, Poland and others. US users trade on
  **Polymarket US**, a separate CFTC-regulated venue whose sports contracts several states are
  fighting in court. Details and sources: `docs/live-edge/terms-draft.md`.
- **Data-use rights: NOT confirmed.** Polymarket's Terms of Use page could not be read (it renders
  by script) and no published rule on displaying its data was found. Unresolved; the beta is
  Jack-only for now.

## 5. The Live Edge plan (the active program)

`docs/live-edge/plan.md` is the full text, Jack's own: compare the model with Polymarket prices,
pre-match first, in-play later; the ledger judges everything; alerts are a review queue, never a
trade; no order placement ever; beta display enforced server-side.

### 5.1 Order and gates

A (beta gating) -> B (market mapping) -> C (ledger extension) -> D (engine) -> E (price poller) ->
F (market scoring) -> GATE: the model must beat the market on the ledger, else stop -> G (beta
display) -> H (live feed) -> I (in-play model) -> J (in-play validation) -> K (in-play display and
alerts, only if J passes). Each sub-prompt: its own branch, a report with acceptance numbers, then
stop for Jack's sign-off.

### 5.2 Sub-prompt A: DONE, approved, live

- `api/_beta.py`: beta keys; allowlist in env `FACEOFF_BETA_KEYS` (`label:sha256(key)`); key only in
  `Authorization: Bearer`; constant-time compare; fails closed; no database read per request.
  `python api/_beta.py new LABEL` mints a key (prints it once plus the allowlist line). Adding or
  revoking a key needs a Vercel redeploy.
- `api/edge_api.py` (retired 2026-11-16): it only checked the key and answered an empty comparison. The key
  is now checked by `api/oddslog_api.py` (`GET /api/oddslog_api`; 401 and no data without a key). Browser calls
  only from `https://faceoffcs.com` (`FACEOFF_SITE_ORIGIN`).
- **Beta page** `#beta` (`viewBeta` in `viewer/web/js/beta.js`): key form; key sent to `/api/oddslog_api`;
  a valid key kept in the browser (`faceoff.beta`), a rejected one cleared, "Forget this key"
  removes it. Shows the Odds log panel.
- **Terms / Privacy:** applied (1A). Terms: Sections 2, 3, 5 (rewritten), new 5A Beta Features, 6,
  11, 23; Privacy: Sections 1, 2, 3, 5, 8, 12; `TOS_VERSION` "2026-10-26".

### 5.3 Sub-prompt B: DONE (merged into `main` 2026-10-26)

- `edge/polymarket.py`: read-only client (`cs2_events`, `books`, `quote`, `taker_fee`); back-off
  with jitter on 429 / 5xx, 3 tries; about 2 requests per mapping pass.
- `edge/market_map.py`: maps each upcoming tracked match (both teams known, not finished, starting
  within 14 days) to its Polymarket series and map-winner markets, or a reason code. A market maps
  only when all four agree: the team pair (normalised names, Faceoff's aliases and redirects,
  owner-approved `OVERRIDES`; a name that could mean two teams resolves to none), the best-of, the
  start (within 6 h) and the tournament (a qualifier never matches its main event). Writes the full
  set per match (series and map1..map<best-of>) to `market_map` as deltas; reports liquidity
  without judging it. CLI: `python edge/market_map.py --dry-run` / `[--report PATH]`.
- Migration `0005_market_map.sql`: identity only (Polymarket ids, each team's token, fee schedule,
  resolution rules), keyed by the ledger's `match_key`; `queries.market_map_upsert`.
- Acceptance: 6 of 6 upcoming tracked matches mapped (series plus maps 1-2; map 3 not listed yet);
  deltas, vanished markets and table checks verified in a scratch schema (dropped); edge cases held.
  Full write-up: `docs/live-edge/b-market-mapping.md`.
- Resolution: Polymarket resolves from HLTV, Faceoff scores from Liquipedia; they agree except a
  match postponed 8 to 14 days (Polymarket resolves on the result, the ledger voids it). Scoring
  (F) must treat a 50-50 resolution as no outcome.

### 5.3A Sub-prompt C: market recording, BUILT on `main` (2026-10-26, not pushed; Jack pushes)

- Built as "record every mapped market from now on" (Jack-approved), not as ledger columns:
  `edge/market_record.py` runs in both refreshes after the publish (soft step, exit 0 on any
  trouble). Each pass maps (daily), snapshots `/books` for mapped markets near their start, and
  fills each market's closing window (T-6 h..T+1 h, 5-minute `/prices-history`, read after the
  start, within 48 h).
- Migration `0006_market_prices.sql`: `market_prices` (insert-only, ~140k rows / ~35 MB a month) and
  `edge_alerts` (empty until the engine), both joined by `match_key`; the ledger is untouched.
  The next daily refresh's `pgsync` applies it. Until then the recorder prints "not applied yet".
- After the first daily refresh: check `schema_migrations` has `0006`, then
  `SELECT source, count(*) FROM market_prices GROUP BY 1` (books on the first pass; history once
  a mapped match is over 1 h past its start).
- Full write-up and how the pre-registered underdog test reads it:
  `docs/live-edge/c-market-recording.md`.

### 5.4 Notes for later sub-prompts

- **C (ledger extension):** `prediction_ledger` (ADR-L4) is append-only with a hash chain (ADR-L1,
  L2). Historical champion calls are schema 3, shadows schema 4, and new live champion calls schema
  5 with direct Map 1 / Map 2 probabilities. Market prices remain in the side tables joined through
  `match_key`; never alter existing lines or rewrite history; `checks/ledger_verify.py` must pass.
- **D (engine):** always-on Python process on Jack's chosen host (undecided). Use `status.json`
  `watch` windows (or `events.watch_windows`) to poll vs idle: one rule shared with the live
  refresh. Pooler connection; tolerate the 0.25 CU compute waking. One Neon write per change, fan out
  from memory, no per-request queries (plan section 8). Serve the beta endpoint behind `_beta`
  (`import _beta`; `api` is in `paths.CODE_DIRS`). Supervisor restart, health endpoint, stale
  marking, caller rate limits.
- **E (prices):** Polymarket's websocket for mapped tokens; re-run the mapping about every 30
  minutes; every price timestamped; stale prices labelled stale.
- **G (beta display):** fills `#beta`: per match the model's chance, Polymarket's best ask with fees,
  spread, depth, the gap and the model's band, in gap language (1, wording rule). **Pre-match only:
  once a match starts, show "in play: not comparable"** until the in-play model (I) exists; a
  pre-match model against a live market manufactures fake gaps.
- **F (scoring):** closing-line value and log loss vs market, liquid markets only in the headline
  (the floor is Jack's). Starting point: `data/calibration.json` (ADR-L5), `ledger/ledger_metrics.py`.
- **H (live feed):** PandaScore or GRID (paid; prices unknown). Never scrape HLTV's scorebot; never
  poll Liquipedia at live speed (`collectors/lpfetch.py` keeps 2.5 s between requests).

## 6. Open items and loose ends

1. **Engine host** decision (the beta key flow was confirmed working by Jack on 2026-10-26). A
   top-tier sharpening study (`docs/research/top-tier-sharpening-2026-10-26.md`) was started the
   same day; read its result before touching the model.
2. **Liquidity floor** (spread and depth for "liquid"): Jack's, with the engine work.
3. **Two live ledger calls** for PGL Masters Bucharest were recorded after their match had really
   started (the time-zone bug made the start look two hours later). The ledger is append-only, so
   they stay; the calibration refit counts them as pre-match (2 of about 580 entries). A formal
   disposition through the audit is Jack's call.
4. **Remaining egress waste** (ledger and context store read many times per daily run): only if
   Jack wants to go back to Neon's Free plan.
5. **Court layout at 1100 to 1320 px wide** (sidebar beside the court): cramped centre column.
   Offered a rework; not done.
6. **Stats page (`#record`)**: the "one box, fills to the footer" layout was never screenshot-checked
   after its last change. Check desktop (1600x1000, 2000x1200) and phone.
7. **A-tier and Stake Ranked calls miss too often** (added 2026-10-29, Jack asked for it). Since
   2026-02-01, with B-tier in every team's Elo (ADR-001 amendment 3), the model's favourite won
   67.7% of 638 S-tier series but only 57.8% of 232 A-tier and 52.5% of 61 Stake Ranked series,
   against Jack's 65% bar for picks. Investigate why (unstable rosters, online events, specific
   teams, thin S/A data) and decide whether A-tier picks get a lower-confidence flag or a higher
   bar before they are published. Its own study, not part of the UX pass. The scratch scripts that
   produced these numbers were throwaway; rebuild the A-tier / Stake cut from `backtest.build_dataset`.
8. **UX review** (`docs/site/ux-review.md`, removed 2026-11-10, in git history): finished 2026-10-30, every item resolved (see its
   "Status" line).
9. **Version `sim/` and `ctx/` like `pairs/`** (added 2026-10-29, UX review #6B, Jack agreed to
   defer). Both are lazy files under fixed names (`sim/index.json`, `sim/teams/<slug>.json`,
   `ctx/index.json`, `ctx/teams/<slug>.json`), so they break the CLAUDE.md lazy-data rule
   (content-hashed folder, index in `DATA`, immutable cache) and cost a revalidation round trip
   on each first open. Blocker: `viewer/sim_build.py` and `context/context_export.py` run after
   the page build, so the page cannot list their versions yet; the fix reorders or splits those
   steps (and `checks/public_files.ALLOWED`, `vercel.json`). Small gain (~0.1 s per file), so a
   tidy-up, not urgent. Never put stale-while-revalidate on them unhashed: a stale `sim/` file
   beside a newer page would mix two builds' odds.

## 7. What changed on the site (so you recognise it)

- **Beta page** `#beta` (Profile links to it) and the **Terms / Privacy** changes (5.2). Every visitor sees the
  Terms bar again (`TOS_VERSION` "2026-10-26").
- **Match times** corrected for 67 matches (PGL Masters Bucharest, PGL Cluj-Napoca, BLAST Open Fall);
  an unknown time zone now prints a warning in the build.
- **Rankings** (`#rankings`): ranked = a Faceoff Elo and a series of any tier in the last 90 days
  (`events.rank_active`); phone shows cards.
- **Footer:** "Analytics & Prediction Engine".
- **Matchup court:** tournament logo; the predicted series score in team colours replaces "VS";
  "Uncertainty" lives in The Read.
- **The Read / Overview:** shared title style; fixed tab-box height; Bo5 scorelines fit.
- **Stats** (`#record`): three tabs, one box, a "Series" column.
- **Tournament pages:** tab panels redone, "Model record" tab (the other session's work).

## 8. Earlier, still relevant: the Living Prediction program

ADRs in `docs/architecture/`: Stage 1 the prediction ledger (ADR-L1 to L4), Stage 2 rolling
recalibration (ADR-L5, `data/calibration.json`, rollback flag `model/calibration.py CONFIG`), Stage 3
champion/challenger (ADR-L6). The daily refresh runs record, score, verify, shadow, refit, control.
Never hand-edit the ledger.

## 9. Practical recipes (Windows machine)

- Shells: Git Bash and PowerShell. PowerShell has no `!` prefix and no `&&` (use `;`). Python 3.13,
  Node 24 (`npx`). In the Bash tool, long multi-line Python heredocs sometimes fail to parse: write
  the script to your scratch folder with the Write tool and run it.
- **Site build:** `python viewer/build_bundle.py viewer/data-bundle.json` (minutes), then
  `python viewer/build_viewer.py out/index.html` and `python checks/page_smoke.py out/index.html`.
- **Tests:** `python -m unittest discover -s tests` (180 tests, 6 skipped).
- **Screenshots:** headless Chrome (`C:/Program Files/Google/Chrome/Application/chrome.exe
  --headless=new --hide-scrollbars --window-size=W,H --virtual-time-budget=8000 --screenshot=OUT
  "file:///D:/Face-Off/out/index.html#home"`). The minimum window is about 500 px wide: for phone
  width, load the page in a 393 px `<iframe>` from a wrapper file (`--allow-file-access-from-files`).
  To act before the shot, append a `<script>` to a copy of `out/index.html` and delete it after.
- **Testing `#beta` locally:** serve `out/` and answer `/api/oddslog_api` with `oddslog_api.answer(headers, fetch=...)`
  from one throwaway local server, with a test key minted by `_beta.new_key` and set only in that
  process's `FACEOFF_BETA_KEYS`; delete the server and key afterwards.
- **Data working copy:** `data/` is gitignored; Neon `data_files` is the record. `python
  db/datasync.py local` (no database), `status`, `pull`. To build without touching Neon, set
  `DATABASE_URL=postgresql://nobody@127.0.0.1:1/none` for that process.
- **Database probes:** `conn.read_only = True`, aggregates only, never the connection string. To try
  a migration or writes, use a scratch schema (`FACEOFF_PG_SCHEMA=<name>`, `python db/migrate.py`,
  then `pgconn.drop_schema(<name>)`).
- **Memory:** `C:\Users\Jack\.claude\projects\d--Face-Off\memory\` (index `MEMORY.md`).
