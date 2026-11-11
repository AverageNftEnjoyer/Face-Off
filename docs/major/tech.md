# CS2 Major section: infrastructure (INFRA agent)

Status: v1, 2026-11-11. Owner of this file: INFRA. Read with `docs/major/spec.md` (the event:
PGL Major Singapore 2026, 106 series, two series at once in Stages 1 and 2) and
`docs/major/data-contract.md` (DATA: the Major files and how they are built).
Owner decisions already taken (2026-11-11): the data tracks **every** Major match live; everything
is free during the Major.

Every number below was measured on 2026-11-11 unless it says "estimate". Sources: `gh run list`
and the jobs API (billable minutes = each job's time rounded up to a whole minute, Linux 1x);
read-only SSH to `faceoff-live`; read-only `SELECT`s on Neon; Vercel's and Liquipedia's published
limits (read 2026-11-11). Nothing here has been changed on the box, in Actions or on Vercel.

## 0. Summary

1. **The live refresh on Actions cannot carry the Major.** GitHub starts the 15-minute
   `live-refresh.yml` only **3 to 7 times a day** (measured over 21 days; median gap about 5 h).
   Results and the next Swiss round's pairings reach the site hours late today. Running it as
   scheduled would cost about 3,700 Actions minutes over the Major, on top of a month that is already
   projected at about 2,400 of 2,000.
2. **Recommended: move the live refresh to the Lightsail box for the Major** (a systemd timer every
   3 minutes beside the engine; 0 Actions minutes; about 40 Liquipedia requests an hour, 2% of the
   allowed rate). Results reach the site about 6 to 9 minutes after Liquipedia shows them.
3. **The biggest load risk is Vercel Hobby, not the box.** 100 GB of transfer a month is about
   110,000 full page loads (0.92 MB gzip each). On Hobby, going over the limit **pauses** the site
   for up to 30 days. Hobby is also for non-commercial use only. Recommended: Vercel Pro ($20) from
   about 2026-11-20, or at least a usage check on 2026-11-18 with a threshold.
4. **The engine and Polymarket are fine at Major volume.** About 350 market rows and about 700
   tokens over the event. At most about 64 tokens are hot at once, which is one `/books` request
   every 5 s (0.4% of Polymarket's limit). The engine uses 42 to 55 MB of the box's 412 MB. The
   engine caps one visitor IP at 1 request a second, so shared mobile IPs are the one edge case
   (section 2.3).
5. **Discord volume is low:** an estimated 45 play posts and up to 107 results posts over 20
   days, at most about 10 a day. The caps (12 plays and 30 results an hour) never bind.

## 1. Live data during the Major

### 1.1 How fast it must be

| What | Latency the Major needs | Why |
|---|---|---|
| Next Swiss round pairings | **under 15 min** after Liquipedia shows them | Rounds 2 and 3 are Bo1s that start about 1 h after the previous slot. Polymarket lists the market, we map it (`edge/market_record.py`), the engine reads the mapping (10 min) and the Market tab and the Pick'Em simulation need it before the match |
| A finished series (result, standings, re-simulated stage) | **under 15 min** | The Pick'Em "chance to hit" is the product's live part (spec 3.5) |
| A map score inside a series | best effort (15 min) | The stage files show finished maps only (data contract 7). In-play prices come from the engine, every 5 s |
| Discord results post | follows our data | `results_pass` posts only once Polymarket's settlement **and** our data in Neon agree. Measured lag: 1.8 to 2.1 h after a Bo3's start, which is about 15 to 30 min after its end |

The chain from Liquipedia to a visitor:

1. a refresh runs (its cadence, plus about 10 s of fetch and gates, plus about 7 s to push);
2. the deploy hook starts a Vercel build (about 2 to 3 min; one build at a time on Hobby);
3. an open tab compares `status.json` every 3 min and shows "New results are in".

The cadence is the only term we control.

### 1.2 What the Actions live refresh does and costs today

`live-refresh.yml`, cron `*/15`. A run does the following:

1. Gate: is any match due or under way (`events.watch_windows`: 30 min before a match until 12 h
   after it, or 24 h once a map is on the page)? If none, it exits.
2. It fetches the live pages, in 1 to 3 requests.
3. If the data changed: the gates, `pgsync`, `datasync push` and the deploy hook.
4. `edge/market_record.py --live`, while a match is within 6 h. That step maps markets, takes a
   book snapshot and, **in play, 2 more snapshots 60 s apart**.

Measured, 2026-11-01 to 11-11:

| | Value |
|---|---|
| Runs | 45 in 11 days (**3 to 7 a day** for 21 days; a `*/15` cron should give 96) |
| Billable minutes per run | quiet 1; a publishing run in play 3. Run 42991706973: fetch 9 s, gates + push + hook 17 s, `market_record` **131 s** (the in-play waits) |
| Live refresh, month to date | 69 min |
| **All workflows, 2026-11-01 to 11-11** | **874 min**: daily refresh 510 (44 runs, median 11, max 42), CI 159, notes 95, live 69, validate 40, roster edit 1 |
| November projected at that rate | **about 2,430 min, over the 2,000** even without the Major |
| October, for comparison | **1,918 min** (537 runs): daily refresh 1,043, CI 491, live 138 (129 runs), validate 124, notes 111. That is already 96% of 2,000 |

The hourly `validate.yml` fires 2 to 7 times a day too. That is GitHub's best-effort
scheduling: frequent schedules on a busy minute are dropped, not queued. The daily refresh's
`:17` crons do fire. So results already reach the site mainly through the four daily-refresh
runs.

> **Owner check (today):** the 2,000-minute figure and the cycle date are in GitHub
> Settings > Billing (the CLI token here lacks the `user` scope). If the cycle is the calendar
> month and no spending limit is set, Actions stops when the minutes run out. **That would stop the
> daily refresh during the Major.**

### 1.3 The Major on Actions (estimate)

During the Major the watch windows stay open all day: a started match keeps its window for 24 h.
That covers 24 Nov to 7 Dec and 10 to 14 Dec, about **18.5 days**. Each run also does the in-play
`market_record` waits.

| Cadence | Runs | Minutes over the Major | Note |
|---|---|---|---|
| 15 min, if GitHub ran every run | 96 a day: about 52 in play (3 min) + 44 quiet (1 min), so ~200 min a day | **~3,700** | GitHub does not run them (1.2) |
| 15 min, `market_record --no-wait` (P4) | 96 a day x ~1.2 min | **~2,100** | still 15-min best effort |
| 5 min | 288 a day | **~6,000 to 11,000** | |
| Data contract's cron, 24 Nov to 6 Dec, 04:00 to 16:00 UTC, every 10 min | 72 a day x 13 days x ~2 min | **~1,900** | still subject to dropped runs |

Every option is over the budget on its own, before the ~2,400 a month the other workflows use.
None is reliable.

### 1.4 The alternative: the live refresh on the Lightsail box

**Cost: 0 Actions minutes and $0 extra** (the $5 instance is already paid; see 2.4 for the
optional upgrade). Neon gains a connection only when a run changed data, about 40 to 60 times a
day during the Major. The engine's 10-minute cycle already keeps the compute awake while matches
are near, so the extra cost is under about $1.

What it needs. This is proposed only: nothing is written or deployed yet. It goes in `engine/deploy/`
with ARCHITECTURE.md rows.

1. **`faceoff-liverefresh.service` + `.timer`**: a one-shot every 3 min (`OnUnitActiveSec=3min`,
   `flock` so two runs never overlap), user `faceoff`, the same hardening as the odds-log unit.
2. **A writable checkout**, for example `/var/lib/faceoff-refresh/app`: a shallow clone at the
   deployed sha. Today `paths.DATA` is `<repo>/data`, and the engine's checkout is read-only. The
   data working copy (about 176 MB with the page cache; 15 GB free) is pulled once with
   `datasync pull --reset`.
3. **`engine/deploy/live-refresh.sh`**: the workflow's steps in the same order.
   - `daily_refresh.py --live`, then `datasync local`, then `results_complete` (warn only).
   - If the data changed: `data_gates --old-store`, `pgsync`, `datasync push` (on rc 3:
     `pull --reset`), and the deploy hook (debounced, see below).
   - Then `market_record.py --live --no-wait`, so mapping keeps up with new pairings. The
     engine already records the in-play books every 5 s.
   - Run status goes to the journal and to `refresh_status.json` as today.
4. **Secrets** in a new root-only `/etc/faceoff/refresh.env`: `DATABASE_URL`, the same writer login
   as GitHub's secret (it already writes `data_files`), and `VERCEL_DEPLOY_HOOK`. Migrations stay
   on Actions (owner login).
5. **The deploy-hook debounce.** Vercel Hobby allows 60 hook triggers an hour and 100 deployments
   a day, including Jack's pushes and the 5 Actions deploys a day. The script triggers at most one
   build per 10 min and 75 a day. The next run picks up anything held back. The Major produces an
   estimated 40 to 60 data changes a day.
6. **Actions during the Major.** Turn off the `live-refresh.yml` schedule, for example with a repo
   variable `LIVE_ON_BOX=1` that the job checks first; keep "Run workflow" as the fallback. Have
   `validate.yml` skip "restart the live refresh" while the variable is set, so it never races the
   box. The daily refresh stays on Actions. Two writers are safe: `datasync push` is compare-and-set.
7. **Memory.** An offline rebuild of `matches.json` (`collect_liquipedia --offline`, the heavy part
   of a live run) peaked at **118 MB** and took 4 s, measured locally on a scratch copy. The box has
   185 MB available beside the engine and Caddy, plus 1 GB of swap. It fits, but the margin is
   small (2.4).

**Liquipedia.** The terms (liquipedia.net/api-terms-of-use, read 2026-11-11) set:

- at most 1 request per 2 s (we wait 2.5 s), and `action=parse` at most 1 per 30 s (not used);
- a User-Agent with the project and contact details (we send one);
- cached results, with no repeated identical requests;
- **one IP address at a time**: "using multiple IP addresses to bypass rate limits will result in
  IP bans".

At a 3-min cadence the box sends about 20 runs x 1 to 3 requests = **~40 requests an hour, ~2% of
the allowed 1,800**. The box's single static IP is a better fit than GitHub's shared runners,
which Liquipedia already refuses with 429 at times (`lpfetch` comment).

The daily refresh on Actions still fetches from a runner IP. That is two IPs in use, but never to
raise the rate, and they rarely overlap. To be strictly "one IP" the box could also run the
Liquipedia part of the daily refresh later. Not needed for the Major.

Two flags for the owner:

- Our User-Agent says "non-commercial". A paid tier is planned (RotoBot-style); the terms grant
  API access "upon approved request", and commercial use is a question to ask Liquipedia before
  the paid tier, not before the Major.
- Attribution is CC BY-SA 3.0, as today.

**Recommendation.** Run the live refresh on the box every 3 min from 2026-11-20 (a shadow run
first, 1.5), with Actions' live schedule off during the Major. Cost: 0 minutes, against ~3,700
(and unreliable) on Actions. Liquipedia to Neon: 3 min at worst. Liquipedia to the site: ~6 to 9
min including the Vercel build (up to 10 more at the debounce's worst).

### 1.5 Dry run on a past Major

`data/raw/pages` holds every stage page of Budapest 2025, Austin 2025 and Cologne 2026.

- **Offline**, in a scratch copy of the repo and data: cut a stage page at round k, run the
  refresh's rebuild (`collect_liquipedia --offline`), then the bundle, then
  `build_viewer.major_shards`, and check that the new round's pairings and the stage files appear.
  This uses DATA's fixtures `cologne-live.stage-1.json`.
- **Live, in shadow:** run the box timer with a `--no-publish` switch (fetch and gates, no push,
  no hook) during **BLAST Rivals Fall (to 15 Nov)** and **Stake Ranked Ep. 6 (17 to 20 Nov)**.
  Compare its "would publish" times with the Actions runs.

## 2. Site load

### 2.1 Vercel (Hobby, published limits read 2026-11-11)

| Limit (Hobby) | Value | What uses it at the Major |
|---|---|---|
| Fast Data Transfer | 100 GB / month | the page: **4.25 MB raw, 0.92 MB gzip** (measured `out/index.html`); a new build changes it, so a returning visitor downloads it again after every deploy (`max-age=0, must-revalidate`) |
| CDN requests | 1,000,000 / month | `status.json` every 3 min per **visible** tab (20 an hour), images and lazy files (immutable, so cached after the first load) |
| Function invocations / Active CPU | 1,000,000 / 4 CPU-h | `api/` only: notes, beta-key routes; none on first paint |
| Deployments | 100 / day, 60 hook triggers / hour, 1 build at a time | the refreshes (debounce, 1.4.5) |
| Over the limit | **the feature or site is paused for up to 30 days** | |
| Use | **non-commercial, personal only** (fair-use guidelines) | ads, affiliate links and the paid tier are commercial |

Spike estimate. Today's traffic is not known here: it is on Vercel's Usage page.

- Each full load is ~0.92 MB, plus about 0.1 to 0.3 MB of images on a first visit.
- 100 GB is therefore **~110,000 full loads in 30 days**, shared with the rest of the month.
- At an assumed 3 loads per visitor a day (new results bring reloads), that is **~1,800 visitors a
  day for 20 days**.
- CDN requests: 1M is ~50,000 visible-tab hours (status polling) plus ~40 requests per first visit.

**The lazy files are not the risk.**

- `pairs/`, `h2h/`, `notes/`, `plays/` and the coming `major/<v>/` are hash-named and immutable,
  and cached for a year.
- A Major stage file is 15 to 55 KB (data contract 3) and is fetched only when `#major` opens.
- Each deploy gives the stage files a new `<v>`. A visitor who reloads fetches 1 or 2 of them
  again, about 0.05 MB against the page's 0.92.

**Recommendation.** Move to Vercel Pro ($20 a month: 1 TB transfer, 10M requests, no pause, and
commercial use allowed) from **2026-11-20** for at least the Major. If not, read the Usage page on
2026-11-18: if the last 30 days' Fast Data Transfer is over 20 GB, upgrade, because the Major can
add 5x.

### 2.2 The engine: requests per visitor

The Market tab polls only while it is open and the page is visible (template `MKT_*`):

| Request | Every | Size (gzip) |
|---|---|---|
| `/v1/m/<key>` | 5 s while the match is hot (T-15 min to T+6 h), 120 s before | ~1.5 KB |
| `/v1/board` | 30 s | 10 to 30 KB at ~40 held matches (100 KB at the 400 cap) |
| `/v1/h/<key>/<market>` | 5 min (30 s until 5 points) | up to 18 KB |

**One viewer on a live match is ~0.23 requests a second and ~2.5 MB an hour.**

Engine limits (`engine/live_http.py`):

- a global bucket of 200 a second (burst 400), so **~850 concurrent live Market-tab viewers**
  before a 429;
- per IP, 1 a second (burst 20);
- 64 requests at once;
- `ThreadingHTTPServer`, with no access log.

When the engine answers 429, the tab keeps the last prices and marks them stale. It never shows a
blank page.

Lightsail transfer: the plan includes 1 TB out a month, which is ~400,000 viewer-hours. Inbound
Polymarket data is free.

### 2.3 Engine memory, CPU and Polymarket at Major volume

- **Box now:**
  - `faceoff-live` (us-east-2) is up 9 days, with 2 vCPUs, load 0.00 and 0 restarts.
  - Memory: 412 MB total, **185 MB available**, swap 69 of 1,023 MB used.
  - The engine uses 42 to 55 MB RSS (peak 43 MB, plus up to 35 MB swapped, over 10 days of
    restarts). Caddy uses 26 MB.
  - Disk: 4.1 of 19 GB used.
- **Markets.** The Major is about 40 Bo1 (2 rows each: series + map1), 66 Bo3 including the
  third-place match (4 rows) and 1 Bo5 (6 rows): **~350 `market_map` rows, ~700 tokens over the
  event**. A Swiss day holds about 8 series hot within its 6 h tails, so **~32 markets / 64 tokens
  are hot at once**: one `/books` request every 5 s, 12 a minute (limit 500 per 10 s: 0.4%).
  The far tier and Gamma add tens an hour. Inbound is ~2 KB a token per poll, so ~90 MB an hour,
  which is free. Memory grows with held markets (chart points capped at 1,000 per market): an
  estimate of +10 to 20 MB.
- **Per-IP limit.** 1 request a second with a burst of 20 allows ~4 live tabs behind one IP.
  Mobile carriers' shared IPs (CGNAT) and a campus can put more viewers behind one address, and
  they would see "stale". Proposal **P3**: `RATE_PER_S, BURST = 3.0, 60` for the Major. The
  global 200 a second still protects the box. This is an engine change: the owner deploys it.
- **CPU.** Lightsail's small plans are burstable. Caddy's TLS at ~200 requests a second would use
  burst credit. Check the instance's "CPU burst capacity" graph after the load test (1.5 / 4.2).
- **Does the box need a bigger plan?** For the engine alone, no. With the live refresh added (1.4)
  the peak is ~120 to 200 MB for a few seconds every 3 min, against 185 MB available plus swap.
  - Recommendation: **upgrade to the 1 GB plan (about $7 a month, so +$2) for the Major**. That
    is snapshot, then a new instance from the snapshot, then the static IP moved; the DNS is
    unchanged; about 15 min of engine downtime.
  - Do it by 2026-11-18, or keep the $5 plan and watch `free -m` in the shadow run.
  - Lightsail cannot resize in place.

## 3. Polymarket mapping and Discord

### 3.1 Will every Major match be mapped?

- **Coverage now:** every series market of the last 60 days was mapped (81 of 81). The 73
  `unmatched` rows are map markets Polymarket never listed (`no_map_market` 66, `no_market` 7).
- **Stage 1 round 1 is already mapped**: 8 of 8 Bo1s, `cs2-hero-imp11-2026-11-24` and the others,
  13 days ahead (`HORIZON_DAYS` 14).
- Later rounds are mapped only when three things hold:
  1. our data has the pairing (the live refresh);
  2. Polymarket lists the market;
  3. a `market_record` pass runs.
- Today that pass runs only inside the Actions refreshes, so a round paired between daily runs can
  be played before it is mapped. With the box refresh (1.4) a pass runs every 3 min, and the
  engine picks the mapping up within 10 min (`DB_ACTIVE_MIN`).
- Fallback: a match Polymarket lists after our pass is filled in by the next pass ("fills unmapped
  ones").
- Watch item: a team name Polymarket spells differently (for example GOSH / BC.Game, spec 1) is
  refused, not guessed. Check `market_map` after each round's pairing; a miss needs an
  owner-approved `OVERRIDES` entry.

### 3.2 Alert volume

Measured (`edge_alerts`, 2026-11-03 to 11-11, 34 mapped series): 15 play posts (about 0.45 a
series), 6 results posts (since the 2026-11-11 rule: one per settled mapped match) and 1
correction.

Major estimate:

- **~45 play posts and up to 107 results posts over 20 days**, which is 6 to 12 posts on a
  Swiss day;
- peak hour ~4 (two series end together);
- caps: 12 plays an hour, 30 results an hour. Discord's own webhook limit is far above that.

Channel noise is low. Stage 3 days (8 Bo3s) are the busiest.

### 3.3 Results-post cadence

1. `results_pass` runs once per database cycle (10 min while matches are near).
2. It posts when Polymarket's settlement and our Neon data agree. Measured lag: **1.8 to 2.1 h
   after a Bo3's start**, which is about 15 to 30 min after its end.
3. With the box refresh, our side is no longer the bottleneck; Polymarket's settlement is.
4. A match that never confirms is held 48 h, then dropped silently.

## 4. Failure modes and runbook (24 Nov to 14 Dec)

### 4.1 Who does what

- **Jack (owner):**
  - decisions;
  - every deploy to the box (`deploy.sh <sha>`) and every console (AWS, Vercel, Porkbun, GitHub
    settings and secrets);
  - pushes;
  - watches the Discord channel and the GitHub issues.
- **Claude agents:**
  - write the changes uncommitted, verified offline;
  - during the Major, read-only checks only: SSH `journalctl` / `/health`, `gh run list`, Neon
    `SELECT`;
  - propose fixes with the exact commands.

### 4.2 What to watch (every Swiss day, at the first slot and after each slot)

| Signal | Where | Healthy |
|---|---|---|
| Engine | `curl https://live.faceoffcs.com/health` | 200, `poll_age_s` < 10 in play, `poll_failures` 0, `db_age_s` < 700, `rows_dropped` 0 |
| Engine log | `journalctl -u faceoff-live -n 30` | a `cycle:` line every 10 min |
| Box refresh (if adopted) | `journalctl -u faceoff-liverefresh -n 30`, `systemctl list-timers` | a run every 3 min, "live refresh done", pushes when Liquipedia changed |
| Site data age | `https://faceoffcs.com/status.json` (`data_through`, `data_hash`) | moves within ~10 min of a result |
| Freshness | `validate.yml` and the "Freshness check failures" issue | no new comment |
| Mapping | Neon: `select match_id, status from market_map where event_slug = 'pgl-major-singapore-2026' and market_kind = 'series'` | every paired match `mapped` |
| Vercel | dashboard, Deployments and Usage | builds green, under the daily cap, transfer on track |
| Box memory | `free -m` | `available` > 60 MB |

### 4.3 Failure modes

| Failure | What visitors see | Action |
|---|---|---|
| Liquipedia 429 or down | older results; "stale" in `refresh_status.json` | The box backs off and retries in the next run. Do not add IPs (the terms). After 30 min, one manual "Run workflow" of `live-refresh.yml` (~3 min) is acceptable, never at the same time as the box |
| A bad Liquipedia edit / the gates fail | nothing published (the gates block it); an issue | fix or wait for Liquipedia; the last good data stays |
| Vercel build fails | the last good site stays up | read the build log; a revert is a push (Jack) |
| A bad site deploy | wrong page | Vercel, Deployments, the previous one, "Instant Rollback" (the next deploy hook replaces it, so pause the box timer first) |
| Vercel Hobby limit reached | **site paused** | upgrade to Pro (2.1); there is no other quick fix |
| Engine dead / box down | the Market tab's "prices aren't available"; no Discord posts | systemd restarts the engine itself (5 deaths in 10 min = exit, then restart). Box down: Lightsail console reboot. A bad engine release: `sudo bash /opt/faceoff/app/engine/deploy/deploy.sh <previous sha>` |
| Polymarket 429 / 5xx | prices marked stale | automatic back-off (60 s doubling to 10 min); nothing to do |
| Neon down | engine queues rows (up to 50,000); site builds fail, so the last site stays | wait; check the Neon status page |
| Discord flood or a wrong post | the channel | `FACEOFF_ALERT_RULES=none` (and/or `FACEOFF_ALERT_RESULTS=off`) in `/etc/faceoff/engine.env`, then `systemctl restart faceoff-live` |
| Box refresh broken | results late | `sudo systemctl stop faceoff-liverefresh.timer`, unset `LIVE_ON_BOX`; the Actions schedule resumes (the minutes cost, 1.3) |
| Actions minutes run out | daily refresh stops | the box refresh carries results; rosters and images wait; decide on the budget (D2) |
| A Major team name not mapped | no Market tab for that match | `OVERRIDES` entry (owner-approved), then the next pass |

### 4.4 Pre-Major checklist

| Date | Item | Who |
|---|---|---|
| 11-12 | Decisions D1 to D6 below | Jack |
| 11-12 | GitHub Billing: minutes used, cycle date, spending limit | Jack |
| 11-13 to 11-14 | Write the box refresh (unit, timer, script, `--no-publish`), P3 and P4, plus ARCHITECTURE rows and the change log; test offline | Claude (uncommitted) |
| 11-14 | Offline dry run on Cologne 2026 / Budapest 2025 stage pages cut at round k (1.5) | Claude |
| 11-15 | Review and push; deploy to the box; timer in **shadow** (`--no-publish`) during BLAST Rivals Fall | Jack |
| 11-17 to 11-20 | Shadow run against Stake Ranked Ep. 6: compare timings, `free -m`, Liquipedia request counts | Claude (read-only), Jack |
| 11-18 | Vercel Usage check / Pro decision (D3); Lightsail 1 GB move if chosen (D4) | Jack |
| 11-19 | **Load test**: FRONTEND's Playwright pass on the built page (first paint, `#major`, the Market tab at 393 px and 1600 px), plus an engine ramp of `/v1/board` and `/v1/m` to the global cap from 5 or more source IPs (one IP gets its own 429 at 1 a second), watching CPU burst and memory | Jack runs it against the box; FRONTEND and Claude write it |
| 11-20 | Box refresh **live** (publishing), `LIVE_ON_BOX=1`, debounce on; freshness check green for 24 h | Jack |
| 11-21 | Freeze: no engine deploys or schema changes until 12-14 except fixes | all |
| 11-22 | Pick'Em rules confirmed (spec Q9); `market_map` round 1 still 8/8; Market tab opens on one Major match | Jack, DATA |
| 11-24 03:30 UTC (11-23 22:30 ET) | Watch the first slot: health, mapping, the first result reaching `status.json` in under 10 min | Jack, Claude read-only |
| 12-07 to 12-09 | Break: review the alert log, Vercel usage, minutes | all |
| 12-14 | Back to normal: box refresh off or kept (D1), Actions schedule back, Vercel plan | Jack |

## 5. Proposed changes

Status 2026-11-11: **P1, P2 and P4 are written** (uncommitted, verified offline); P3 is not. P1 is
`pipeline/box_refresh.py` (an orchestrator in Python rather than `live-refresh.sh`, so the debounce
and the shadow comparison are testable off the box) with `engine/deploy/faceoff-liverefresh.{service,timer}`,
`refresh-install.sh` and `refresh.env.example`; the shadow switch is `FACEOFF_REFRESH_MODE=shadow`
(the default) in `/etc/faceoff/refresh.env`. P2's variable is `LIVE_ON_BOX=true`. The box run does
not build the bundle: a bundle build measured 129 s of CPU and a ~420 MB peak, too much for a 3-minute
cadence on a burstable box; the Vercel build re-runs the bundle and the Major simulations
(`major_data`) on every deploy, as it does for the Actions live run.

- **P1**: the box live refresh: `engine/deploy/faceoff-liverefresh.{service,timer}`,
  `engine/deploy/live-refresh.sh`, `refresh-install.sh`, `/etc/faceoff/refresh.env` (1.4).
- **P2**: `live-refresh.yml` and `validate.yml` skip their live work while the repo variable
  `LIVE_ON_BOX` is `1`.
- **P3**: engine per-IP bucket 1/s burst 20 to 3/s burst 60 for the Major (2.3).
- **P4**: `market_record.py --live --no-wait` in `live-refresh.yml`. The engine already records
  in-play books, and this saves ~2 min per in-play run (~100 min a day if the schedule ran as
  written).

## 6. Decisions for the owner

Each line gives the decision, then the recommendation.

- **D1** Where does the Major's live refresh run? -> **On the Lightsail box every 3 min** (0
  Actions minutes; Actions would be ~3,700 min and fires only 3 to 7 times a day).
- **D2** Actions minutes: November is projected at ~2,430 of 2,000 before the Major. -> Check
  Billing today. Apply P4, and keep the daily refresh as it is. Set a spending limit or a small
  budget so the daily refresh cannot stop mid-Major.
- **D3** Vercel plan for the Major. -> **Pro ($20) from 11-20**: Hobby pauses the site at 100 GB
  (~110k page loads) and is non-commercial only.
- **D4** Lightsail plan. -> **1 GB (+~$2 a month) by 11-18** if the box refresh is adopted;
  otherwise keep $5.
- **D5** Engine per-IP rate for the Major (P3). -> 3 a second, burst 60.
- **D6** Liquipedia commercial use. -> Not a Major blocker. Ask Liquipedia before the paid tier;
  the User-Agent says "non-commercial" today.
