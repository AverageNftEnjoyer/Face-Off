# Change log archive

Entries moved out of ARCHITECTURE.md's change log on 2026-10-22, newest first. The current log is there.

- **2026-10-19**: Rankings are our own Elo everywhere: `stats.elo_rank` (`viewer/stats_build.py`) ranks only teams with a series in the last 90 days, the page uses it as the single rank (`T[t].rank`) for the Home / match-page standings ("Elo rankings"), the matchup hero, team lists, pickers, search, group tables, Match Center importance, event seeds and the team page's world and region ranks. No outside ranking is read or shown any more (the old standings collector, its data files, freshness gate, workflow check, DB table, bundle fields and Rankings tabs are removed; bundle v3). The team pool's extra 50 is the Elo top 50 active teams (`events.elo_top_teams`, shared with `fetch_assets`); a team's region comes from its Liquipedia region (`regionOf` on the page). Lineups and the results cross-check read Valve's public repository through the new `collectors/valve_repo.py`. Site UX: every `<select>` opens a styled list (Match Center's own boxes, `ddEnhance` for the rest), the Match Center list fits the window height, and result rows are one layout (event, date and verdict; teams on one line; scores split by a hairline).
- **2026-10-19**: The daily refresh also rewrites `data/event_lineups.json` and the evaluation reports (`backtest_report.json`, `walkforward_report.json`); before, nothing did, and the Stats page's backtest / track-record boxes sat at 10-07. `validate_freshness` check E fails when a report trails the data; `tests/test_site_inputs.py` requires every data file the site build reads to declare what refreshes it.
- **2026-10-17**: `.githooks/pre-push` drops the test suite (CI runs it on GitHub after the push); it keeps only the quick page build + `page_smoke` check.
- **2026-10-17**: New code folder `db/` (in `paths.CODE_DIRS`): Postgres (Neon) schema `db/schema.sql` (series, maps, player_map_stats, predictions, schema_migrations; views player_form_90d, team_form_delta), `db/migrate.py`, `db/pgconn.py`, `db/queries.py`, `db/pgrows.py`, `db/scoreboard.py`, `db/DATA_DICTIONARY.md`; optional `requirements.txt` (`psycopg`). Nothing in the pipeline or the site reads it yet; JSON stays authoritative. `db/backfill.py` loads the history (month-chunked, resumable, with a JSON-vs-Postgres verification report) and stores the walk-forward out-of-fold picks (`walkforward.oof_picks()`, same fold loop as `run()`, report unchanged) as predictions `walkforward-<SHIPPED_FIT_END>`. `db/pgsync.py` dual-writes after both refresh workflows (new step after the SQLite copy; `requirements.txt` installed with a warning fallback, also as Vercel's `installCommand`; `api/requirements.txt` keeps the notes function stdlib): series, maps, the bundle's live picks and their results; `refresh_status.json` gains a `postgres` key (kept by `daily_refresh.write_status`). `FACEOFF_DATA_SOURCE=postgres` makes `backtest.load_matches` / `read_lower` read Postgres when it equals the JSON.
- **2026-10-17**: Stats page (`#record`) becomes a hub with underlined sub-tabs: Model record (unchanged, plus a Backtest panel from `DATA.track.backtest`: shipped model vs Elo only), Map meta (`#record.maps`: per-map CT/T balance, avg rounds, OT and close rates, most played by / best on it, from `DATA.stats`) and Leaderboards (`#record.leaders`: team and player top-10s from `DATA.stats`).
- **2026-10-17**: `#rankings` (Faceoff Elo with 30-day movement, form, Elo sparkline, streak, peak and lineup) and `#p-<player>` pages (profile, team-history timeline, stints, teammates, current lineup) from `DATA.stats`; player names in lineups, tournament team cards and search now link to the player page.
- **2026-10-17**: Team page (`#t-`) overhaul from `data.stats`: stat tiles (Elo rank and movement, peak rank, weeks in top 10, 90-day record, streak, overtime), a weekly Elo history chart, a 180-day map stats table (rounds, CT/T, round handicap), series scorelines, lineup eras, the newest 12 series with opponent Elo and upcoming matches (replaces the 90-day map pool bars). New matchup tab "Analytics" (home and `#m-`): generated reasons each side could win, map-by-map comparison with the model's veto, history vs model scorelines, head-to-head by map and both teams' last 3 months.
- **2026-10-17**: New `#matches` hub (`viewMatches` in `viewer/template.html`): Upcoming (live pinned, grouped by local day,
  model win % split bar, 0-3 importance stars from tier/stage/Elo ranks; filters tier, format, region, stars, "For you"),
  Results (last 30 days, model hit/miss, UPSET under 35%, map scores, filters incl. misses only) and Pick'em (picks in
  localStorage `fo.picks`, scored vs the model). Spoiler-free "Hide results" (`fo.spoil`) also hides home's latest results.
- **2026-10-17**: `viewer/stats_build.py` adds the optional `data.stats` section to the bundle (still v2): team records,
  streaks, Bo3 scorelines, per-map rounds/sides/handicap, weekly Elo history + peak rank, lineup eras, player team
  histories, global map meta, Elo rank movement, counted from matches.json, the event pages,
  lineups.json and the Elo trace (~250 KB). Schema: `docs/site/bundle-schema.md`.
- **2026-10-17**: Actions reliability: optional refresh steps (live pages, bulk collect, rosters, assets,
  lineups, Valve results, lower tier) are fail-soft and recorded in `refresh_status.json` `errors`;
  lpfetch backoff gets jitter; the freshness check treats a Liquipedia refusal as unverified, waits for
  the refresh it starts before turning red, and keeps one tracking issue; refresh runs write
  `checks/run_summary.py` to the run page.
- **2026-10-17**: Refresh workflows (daily, live, notes) check out the branch tip, not the triggering
  commit, and rebase with `-X theirs` (a run's own fresh fetch wins a data-file conflict): a run queued
  behind another refresh no longer fails to push.
- **2026-10-17**: Deploy safety: `checks/page_smoke.py` runs after every page build (Vercel build,
  refresh, CI, pre-push) and fails the build on a page that would not run, so the live site stays on
  the last good deployment; new `ci.yml` (tests + build + smoke on every code push); `.githooks/pre-push`
  (enable with `git config core.hooksPath .githooks`).
- **2026-10-17**: `daily-refresh.yml`: code tests no longer block publishing (the data gates and the
  site build do); a red test opens a "Code tests failed" issue. `tests/test_architecture.py` no
  longer checks file names in the change log (history may name deleted files).
- **2026-10-16**: Missing-result fix (Legacy-FURIA of 2026-10-15 reached the site 4.5 h late, with the next
  match already naming Legacy): the live refresh now keeps asking for an unfinished match up to 12 h after its
  scheduled start (24 h once a map is on the page), not 4 h. `checks/validate_freshness.py` gains an overdue
  check (a match unfinished 12+ h after its start fails the run), and starts the live refresh with the new
  `force` input of `live-refresh.yml` so the window cannot hide it.
- **2026-10-16**: Per-tournament generated art: `viewer/event_art.py` draws a seeded SVG per event in its logo's
  colours, inlined as `IMG.evgen`; art order is now `IMG.evart[slug]`, `IMG.evgen[slug]`, then a map from the pool.
  The shared photo (`viewer/media/tournament_bg.jpg`, `IMG.tourbg`) is gone.
- **2026-10-16**: Tournaments list (`#events`) redone after the owner's mockup: a "Tournaments" hero over the
  selected event's art, pill status filters + search + region + tier switches, bordered cards (art thumbnail
  tinted with the event logo's colour, condensed italic title, icon meta row, team logos, status pill) on the
  left and a preview on the right (banner, meta, section tabs, facts, stat tiles, top 5 teams, map pool).
  `build_viewer.py` now inlines `IMG.evcolor` (event logo colours via `team_colors`) and `IMG.tourbg`
  (`viewer/media/tournament_bg.<ext>`, the shared tournament art placeholder).
- **2026-10-16**: Tournaments pages rebuilt from the home page's own components (`viewer/template.html`):
  `#events` is the `.ho` grid with a filter panel (`.seg` status, search, region, tier), the event list
  (a row selects the event into the right column, its arrow opens it) and the selected event's card,
  facts, top teams by Elo, sections and map pool; a tournament page is the match page's layout
  (coming up, event card, `hoCourt` on the live / latest / next match, the current group table,
  section tabs, a fixed right rail of next matches and latest results). New sub-routes
  `#e-<slug>.matches`, `.bracket`, `.standings`, `.maps` (the old match list moves to `.matches`).
  Art order: `IMG.evart[slug]`, then `IMG.tourbg`, then a map from the pool.
- **2026-10-15**: Post-match recaps at the top of a finished match's Notes tab: AI-written
  by `collectors/notes_summarize.py` in the house style (cause-first lede, map by map,
  the model check, what's next), rule-based from the same match data otherwise. The
  "why" text is now plain words with no figures and covers every factor.
- **2026-10-15**: Smoother scrolling: the content panels no longer use a backdrop blur
  (re-blurred every scroll frame; 21-29 ms frames -> 16.7 ms); scroll listeners passive.
  The Notes tab and team facts restyled to the site's panels; the notes list is not shown.
- **2026-10-15**: "Why the model picks X" at the top of the Notes tab: AI-written for
  scheduled matches (`collectors/notes_summarize.py`, step in `notes-facts.yml`,
  `data/notes_summaries.json`, $5/month cap), rule-based from the same factor numbers
  otherwise. Teams Liquipedia lists under `{{FormerParticipants}}` (withdrew / replaced)
  are no longer event participants (`viewer/events.py`; Virtus.pro at Thunderpick 2026).
- **2026-10-15**: Matchup notes move into a **Notes** tab (next to Veto simulation on
  the home and match pages, and in the event matchup tool) and gain an always-filled
  fact sheet (`notes.team_sheet` / `h2h_sheet`, tool 1.1.0); team pages show the
  sheet too. The panel under the match court is gone.
- **2026-10-15**: Notes are generated on request: new `api/` folder with the Vercel
  function `api/notes_api.py` (CDN-cached per URL, pinned to the snapshot's
  `inputs_version`); the page ships no notes and fills its panels from it;
  notes panels also on the home matchup and the event matchup tool. Decision
  record and asof semantics: `docs/site/notes-contracts.md` section 4.
- **2026-10-15**: Matchup notes (display only, never a model input): rule
  engine + tool `model/notes.py` (contracts `docs/site/notes-contracts.md`, manifest
  `docs/site/notes-tool-manifest.json`), fact schema `model/notes_facts.py`, tenure
  ported to `model/tenure.py`, bundle section `notes` (`viewer/notes_data.py`,
  page `NOTES`), web-fact fetcher `collectors/notes_fetch.py` + `notes-facts.yml`
  (`data/notes_facts.json`, manifests), `evaluation/notes_eval.py`, leakage test 8.
  Match pages get a "Matchup context" panel, team pages a "Team context" strip.
- **2026-10-14**: Repository reorganised into role folders: root-level model
  code → `model/` and `evaluation/`; code that lived in `data/` → `collectors/`;
  `scripts/` split into `pipeline/` and `checks/`; background originals →
  `assets/backgrounds/`. One `paths.py` replaces the per-file `sys.path` edits.
  Added this document and `tests/test_architecture.py`. Site output unchanged.
- **2026-10-14**: Refresh fetches live pages first; a single Liquipedia refusal
  heals on the next run instead of failing (`--max-stale-minutes 30` on live).
- **2026-10-14**: UX overhaul: dashboard home, match pages, Stats page,
  site background, inactive teams (`data/inactive_teams.json`).
