# data-bundle.json schema (v4)

`viewer/data-bundle.json` is the single versioned artifact every frontend surface
renders from. It is produced by `python viewer/build_bundle.py` (which runs
`viewer/build_viewer.py::build_data()`), and it is a pure function of
`data/matches.json` + cached Liquipedia pages + `viewer/assets.json`.
Nothing in it is estimated by hand.

The bundle is **gitignored** — it is rebuilt by CI (both refresh workflows)
and by Vercel's `buildCommand` on every deploy, so the deployed page can
never serve a stale bundle. `viewer/build_viewer.py` renders exclusively
from the bundle and fails loud if it is missing, corrupt, or a foreign
version.

**Contract rule:** the backend may only change this schema by bumping
`bundle_version` AND updating this document in the same commit. The frontend
must refuse to render a bundle whose `bundle_version` it does not understand.

## Envelope

| Field | Type | Meaning |
|---|---|---|
| `bundle_version` | int | Schema version. `4` for this document. See the version-change sections below. |
| `generated_at` | string | UTC build timestamp, `YYYY-MM-DDTHH:MM:SSZ`. Pinned via `FACEOFF_GENERATED_AT` for byte-identical rebuilds. |
| `data_through` | string | Last match date ingested, `YYYY-MM-DD`. The honest staleness label — the site header renders "data through {data_through}". |
| `data_hash` | string | 12-hex sha1 of `data/matches.json` (same stamp the freshness check reads off the deployed page). |
| `fixtures` | array | Upcoming matches with predictions (below). |
| `results` | array | Recently finished matches with scores + verdicts (below). |
| `data` | object | Full computed payload (below). |
| `notes` | object | (v2, optional) Matchup notes: engine inputs, web facts, freshness, pre-rendered notes ([below](#matchup-notes-v2-optional-top-level-notes)). |

## fixtures[]

Upcoming matches: both teams known, not finished, on a tracked event page.
Sorted by `(day, when, event_slug)`. Each:

```json
{
  "fixture_id": "9f3c1a2b4d5e",
  "event": "ESL Pro League Season 24",
  "event_slug": "esl-pro-league-season-24",
  "stage": "Semifinal",
  "day": "2026-10-10",
  "when": "13:25",
  "best_of": 3,
  "team_a": "Team Spirit",
  "team_b": "MOUZ",
  "prediction": { ... },
  "roster_flags": { "a": [], "b": [ {"k": "change", "src": "lineups", "r": "2 new players in the last 4 series: PlayerA, PlayerB", "since": "2026-10-01", "thru": "2026-10-03"} ] }
}
```

`roster_flags` (v2, optional): present only when a side has a flag; see
[Roster caution flags](#roster-caution-flags-v2). A flag's `src` is `"squad"`
(Liquipedia squad history), `"lineups"`, `"override"` or `"event"`.

`roster_state` (v3, optional, display only): each side's roster as of the match
day from `insights/roster_state.py`: `{"a": row|null, "b": row|null}`, row =
`{t: [series, maps] this exact five played together, a: as-of day, c: last
squad move, d: days since it, n: [series since the move, of them lineup
unknown], m: [[date, player, "in"|"out"]] recent moves}`. The same row is
`data.events[].matches[].rs`. `data.rfresh` = `{asof, sla, fail: {team:
[reason]}}` from `checks/roster_freshness.py`.

`fixture_id` is deterministic: sha1 of `event_slug|day|team_a|team_b`, 12 hex.
`team_a` is the reference side for every probability in `prediction`.

### prediction

```json
{
  "win_prob_a": 0.6769,
  "ci_90": [0.507, 0.810],
  "scoreline_probs": {"2-0": 0.3433, "2-1": 0.3336, "1-2": 0.1923, "0-2": 0.1308},
  "modal_scoreline": "2-0",
  "veto": [
    {"team": "A", "action": "ban", "map": "Train"},
    {"team": "B", "action": "ban", "map": "Inferno"},
    {"team": "A", "action": "pick", "map": "Nuke"},
    {"team": "B", "action": "pick", "map": "Dust2"},
    {"team": "A", "action": "ban", "map": "Cache"},
    {"team": "B", "action": "ban", "map": "Mirage"},
    {"team": null, "action": "decider", "map": "Ancient"}
  ],
  "veto_maps": ["Dust2", "Mirage", "Inferno", "Nuke", "Ancient", "Anubis", "Train"],
  "map_win_prob_a": [0.77, 0.52, 0.61, 0.47, 0.62, 0.55, 0.58],
  "factors": {
    "base_strength": 19.4, "form_30d": -1.2, "form_last5": -0.3,
    "head_to_head": 0.1, "map_veto": 0.0, "roster": 0.0, "map_depth": 0.0
  },
  "warnings": [],
  "reliability": "HIGH",
  "pre_match_elo": [1808, 1730]
}
```

- `win_prob_a`: P(team_a wins the series). The point estimate — the headline.
- `ci_90`: 90% confidence interval for team_a's win probability. **This is the
  real prediction; the point estimate is the headline.** Wide intervals mean
  hedged language; the frontend must never present the point without the band.
- `scoreline_probs`: from team_a's perspective. Keys are fixed: `2-0`, `2-1`,
  `1-2`, `0-2`. (BO3 output fields are frozen; a BO5 extension would add a
  separate six-scoreline structure, never reuse these keys.)
- `modal_scoreline`: argmax of `scoreline_probs`.
- `veto`: the simulated veto in order. `team` is `"A"`/`"B"` (team_a/team_b) or
  `null` for the decider. `action` is `ban`, `pick`, or `decider`.
- `veto_maps` / `map_win_prob_a`: the map pool in order and team_a's per-map win
  probability on each.
- `factors`: marginal percentage-point contributions, in fixed key order. Positive
  favors team_a.
- `warnings`: engine warning strings (e.g. `WIDE BAND (...)`, `HIGH VOLATILITY:
  ...`). Empty means a clean read.
- `pre_match_elo`: point-in-time Elo of [team_a, team_b] before the match.

## results[]

Finished matches from the last 30 days (cap 150), newest first. Each:

```json
{
  "event": "ESL Pro League Season 24",
  "event_slug": "esl-pro-league-season-24",
  "stage": "Quarterfinal",
  "day": "2026-10-09",
  "team_a": "Team Falcons",
  "team_b": "Team Spirit",
  "series_score": "0-2",
  "winner": "Team Spirit",
  "maps": [
    {"map": "Mirage", "score_a": 8, "score_b": 13, "winner": "Team Spirit"},
    {"map": "Anubis", "score_a": 10, "score_b": 13, "winner": "Team Spirit"}
  ],
  "verdict": {"predicted": "Team Spirit", "win_prob": 0.429, "hit": true}
}
```

Results carry the same optional `roster_flags` (as of the match's own day).

- `series_score`: maps won by team_a-team_b (`w1-w2`).
- `score_a`/`score_b`: round scores from team_a's perspective; `null` when the
  page gave a winner without round scores (e.g. forfeit).
- `verdict`: the model's **pre-match** call for this fixture (point-in-time,
  computed before the match day). `predicted` is the pick, `win_prob` is
  P(team_a) as stored, `hit` is whether the pick won. `null` when no pre-match
  call existed (e.g. a team with no history).

## data (full payload)

The complete computed state. Key sections:

| Key | Contents |
|---|---|
| `as_of` | Ratings date (`data_through + 1 day`), ISO date. |
| `events` | Every 2026 tracked tournament: info, participants, schedule + results with per-map scores, group tables, playoff brackets, pre-match `pred` on each match (compact form). |
| `teams` | Per team: `slug`, `elo`, `rank`, `color`, `series`, `roster`, `form30`, `maps` (90d map win rates), `results` (last 10 with scores), `trace` (Elo history), `events`. |
| `players` | Player id → name/flag/IGL, plus `hltv` (`"<id>/<slug>"`, optional) from `data/hltv_players.json`: the player's name links to `https://www.hltv.org/player/<hltv>`. |
| `pairs` / `epairs` | All-pairs matchup predictions (compact engine form) for the comparer grids. |
| `h2h` | `"Team A\|Team B"` → last 6 series with scores. |
| `recent` | Last 20 calls of the backtest's held-out split with outcomes (a backtest feed, not site calls; the Stats page does not use it). |
| `report` | Backtest summary: accuracy/Brier/calibration per model. |
| `track` | Labels and grading rules for the Stats page's call history (below). Added in v2. |
| `pool`, `vmaps`, `vcfg`, `factors`, `map_info` | Map pool, veto coding tables, factor order. |
| `lower_w` | (v2, optional addition) Elo weight of lower-tier series, `backtest.LOWER_TIER_ELO_WEIGHT`. `0` = they are shown on team pages but do not move any rating (see [Lower-tier results](#lower-tier-results-v2-optional)). |
| `maplog` | (optional addition) Map records with provenance (`viewer/map_record.py`): `{base, ev: [event names], mp: [map names], t: {team: [[days after base, event index, map index, won 0/1, reference 0/1]]}}`. Reference rows are Liquipedia lower-tier maps: display only, never counted. Event matches' `pred.dy` is the day their `pred.mr` records are as of. |
| `mapcfg` | (optional addition) `[window days, low-coverage threshold, minimum counted maps]` for the map provenance labels. |
| `major` | (optional addition) `{event slug: {"event", "stages": {stage key: stage}}}`: the Major section (`viewer/major_data.py`, docs/major/data-contract.md). Never inlined: the page build moves it to `major/<v>/` and leaves the index `DATA.major` (`build_viewer.major_shards`). |
| `stats` | (v2, optional addition) Counted stats for the team, player, rankings and stats pages, built by `viewer/stats_build.py` (see [data.stats](#datastats-v2-optional)). |
| `rflags` | (v2) Roster caution flags for the matchup tools: `now` = `{team: [flag]}` as of `as_of` with no event; `ev` = `{event slug: {team: [flag]}}` per tournament (finished: as of its first day; live/upcoming: as of `as_of`, with its stand-in list). Teams without a flag are left out. |

The compact per-match `pred` inside `data.events[].matches[]` uses short keys;
`fixtures[].prediction` is its expanded, documented form. Both derive from the
same engine call — they cannot disagree.

Per-match `pred` (inside `data.events[].matches[]` only, not the matchup grids)
also carries:

- `e`: pre-match Elo of [t1, t2], rounded (`pre_match_elo` in the expanded form).
- `q` (v2): the Elo-only baseline, P(t1 wins) from the two teams' point-in-time
  Elo alone (`backtest.elo_expected` of the same pre-match state; the number
  `backtest.py` / `walkforward.py` score as `elo_only`). The Stats page scores the
  model's call against it on the same matches.

### data.track (v2)

```json
{
  "fit_end": "2025-10-08",
  "buckets": [[0.5, 0.6], [0.6, 0.7], [0.7, 0.8], [0.8, 0.9], [0.9, 1.0]],
  "gap": 0.1,
  "min_n": 30,
  "backtest": {
    "after": "2025-10-08", "to": "2026-10-06",
    "models": {"shipped":  {"n": 739, "accuracy": 0.6387, "brier": 0.2180, "log_loss": 0.6253},
               "elo_only": {"n": 739, "accuracy": 0.6414, "brier": 0.2173, "log_loss": 0.6242}}
  }
}
```

Everything here is copied from the evaluation code, never typed into the build:

- `fit_end`: `walkforward.SHIPPED_FIT_END`, the last series date the shipped
  weights were fitted on. The page leaves out every call dated on or before it
  (in-sample) and says how many it left out.
- `buckets`: `walkforward.FAV_BUCKETS` (favourite view: the pick's stated
  chance), the top edge clipped to 1.0. The page's calibration chart, table and
  "Model said" filter use exactly these.
- `gap` / `min_n`: `walkforward.CAL_MAX_GAP` / `CAL_MIN_N`, the bucket pass rule
  of walkforward acceptance A3 (within `gap` and the Wilson 95% interval holds
  the stated chance; buckets under `min_n` are not judged).
- `backtest`: `data/walkforward_report.json`'s clean window (series after
  `fit_end`) for the shipped engine and the Elo-only baseline. `null` when the
  report is missing or was written for a different `fit_end`. The page shows it
  only under a "Backtest" label, never as site calls.

### v1 → v2

Additive only. Added: `data.track` and per-match `pred.q` (track record);
`fixtures[].roster_flags`, `results[].roster_flags`, per-match `m.rf` and
`data.rflags` (roster caution flags, display only); later, still v2 and
optional: `data.teams[].lower`, the trace's third element and `data.lower_w`
(lower-tier results); top-level `notes` (matchup notes, display only); `data.stats` (counted stats, `stats_build.py`). Nothing was removed or renamed. A v1 page refuses a v2 bundle by the contract rule; the
template's `PAGE_BUNDLE_VERSION` must equal `build_viewer.SUPPORTED_BUNDLE_VERSION`
(the build's drift check fails otherwise).

### v2 → v3

Removals only (the site ranks teams by its own Elo and reads no outside
ranking): the envelope's standings date, `data.teams[]`'s outside-rank object,
the matching `data` / `data.stats` tables. Nothing was added or renamed.

## v3 → v4: map probabilities and their evidence

Version 4 separates latent simulator parameters from published probabilities.
Compact calls (event calls and lazy pair grids) carry:

| Field | Meaning |
|---|---|
| `vp`, `p5` | Published BO3 / BO5 slot win probabilities, conditional on that slot being played. They include the series calibration and shared match-day shock. |
| `ls`, `l5` | Raw latent BO3 / BO5 map parameters used to reconstruct the joint simulator. These are **not** the displayed probabilities. Readers must use these instead of feeding `vp` / `p5` back into the simulator. |
| `pmf` | Per-format hypothetical forced-play probabilities: `{"1": {map_code: p}, "3": ..., "5": ...}`. Each format uses its own calibrated level and the same shock as its selected maps. These are not later-slot reach-conditioned probabilities. |
| `pm` | BO3 forced-play pool probabilities, retained for named-map readers. |
| `lp` | The old raw BO3-level pool parameters, retained for diagnostic baselines such as round-tendency notes. |
| `dy` | Exclusive evidence cutoff, including current hypothetical pair calls. A 90-day record uses `[dy − 90 days, dy)`. |
| `mev`, `me` | Evidence version `1`; `me.a` / `me.b` map codes to `[recorded_map_count, inferred_pool_opportunity_series, persistently_avoided]`. Counts use the model's own dated input. Avoidance is the existing veto exclusion test using the inferred active pool, not an observed ban. |
| `mb` | Optional evidence basis. The free simulator uses `"All-tier official maps"`; official calls default to S/A official maps. |

The expanded `fixtures[].prediction` uses the fixture's actual best-of for
its series chance, interval, maps, map marginals, veto and scorelines.
`map_slot_latent_a` preserves that format's simulation parameters;
`map_probability_semantics` is `"conditional_on_map_played"`.

The map spotlight never borrows another format's estimate. A hypothetical
banned map with no recorded outcomes for either side, or persistent avoidance,
shows insufficient evidence rather than an unsupported precise percentage.
Selected-map estimates remain visible with their evidence limitations. Historical
win rates and predictions are labeled separately; lower-tier reference records
never replace the official historical rate in one view without changing another.

The schema changes no official series winner probability. The map-first candidate
is research/shadow only; its status is recorded in
`docs/research/map-strength-2026-11-13.md`. Ledger schema-5 `map_calls` remain
their explicitly stamped `flat_pre_veto` method; they are not retrospective
named-map or reach-conditioned calls, and old ledger entries are never rewritten.

## Lower-tier results (v2, optional)

Additive, within v2 (a v2 page that ignores them renders as before):

- `data.teams[team].lower`: present only for a team with lower-tier series
  (`data/matches_lower.json`: B-tier events, closed qualifiers, untracked
  events) dated before `as_of`; the newest 10, newest first, each
  `{"date", "opp", "won", "score", "event", "tier"}` (the same shape as
  `results[]` plus `tier`, a display label such as `"B-tier"` or
  `"A-tier qualifier"`, from `backtest.lower_label`). These events are never
  in `data.events`, `fixtures` or `results`: no tournament page, listing or
  prediction is made for them.
- `data.teams[team].trace`: a point after a lower-tier series carries the
  label as a third element, `[date, elo, "B-tier"]`. There are such points
  only while `data.lower_w > 0` (a series that moves no rating adds no point).
- `data.teams[team].results` stays S/A-only (the home page's form strip and the
  matchup panels read it unchanged); the team page merges `lower` rows dated
  inside the span of `results` and labels them.
- `data.lower_w` (above).

With `lower_w = 0` every other field of the bundle is identical to a build
without lower-tier data.

## Roster caution flags (v2)

Built by `roster_flags.py` (display only). A flag tells the reader to treat a
prediction with caution because a team is fielding a stand-in or has a new
lineup. **No flag is a model input and no probability changes with it**:
flags are attached after every prediction is made (a bundle with the flag
fields removed is identical to the same bundle built without them). Where they appear:
`fixtures[].roster_flags`, `results[].roster_flags`, `data.events[].matches[].rf`
(same shape, compact key) and `data.rflags` (above).

Each flag: `{"k", "src", "r", ...}`.

| Field | Meaning |
|---|---|
| `k` | `standin` or `change` (a new lineup). |
| `src` | `event` (the tournament's stand-in list), `lineups` (dated five-man lineups) or `override` (a hand-entered move in `data/roster_overrides.json`). |
| `r` | Reason line shown on the page, e.g. `Stand-in: X for Y`, `2 new players in the last 4 series: A, B`. |
| `igl` | `1` when the stand-in replaced the in-game leader (event lists only). |
| `since` / `thru` | Lineup flags: date of the first series with the new players / newest lineup used (lineups lag the results). |

Point-in-time: a match's flags use only lineups and overrides dated before
its day. Tournament stand-in lists are undated, so a finished match is
flagged from them only once a lineup dated inside the event and before the
match day shows the stand-in; a match not yet played uses the current list.
Thresholds live in `roster_flags.py` (`RECENT_SERIES`, `CORE_N`, `MAX_DAYS`,
`MIN_NEW`).

## Matchup notes (v2, optional: top-level `notes`)

Additive within v2 (a page that ignores it renders as before). Built by
`viewer/notes_data.py` with the rule engine `insights/notes.py`; the exact note,
fact and tool shapes are the frozen contracts in
[`docs/site/notes-contracts.md`](notes-contracts.md). **Display only**: nothing in
`notes` is read by `predictor.py`, `backtest.py` or any fit, and removing the
section changes no other byte of the bundle.

| Key | Contents |
|---|---|
| `notes.schema` | `{"note": 1, "fact": 1, "inputs": 1}`: the versions the engine checks before reading (`BAD_SCHEMA` otherwise). |
| `notes.tool_version` | `notes.TOOL_VERSION` (semver of the tool output). |
| `notes.as_of` | `data.as_of`. |
| `notes.live_cutoff` | The information cutoff of "now", UTC timestamp: the start of `as_of`, or one second after `facts.updated_at` when that is later. What `asof_date = "latest"` means. |
| `notes.config` / `notes.rules` | `notes.CONFIG` thresholds and the fixed importance order (copied, so a reader sees the rules the notes were built with). |
| `notes.inputs.series` | Every S/A series, oldest first: `[date, event, stage, team_a, team_b, winner, score]` (`stage` from the tracked 2026 event listings, else `null`; `score` from team_a's side or `null`). |
| `notes.inputs.lineups` | `data/lineups.json` compacted: `"date\|a\|b" → [five_a, five_b]` (lower-case ids or `null`). |
| `notes.inputs.squads` | `data/event_lineups.json` squads (`team → [[player, joindate, enddate]]`), for `tenure.py`. |
| `notes.inputs.overrides` | `data/roster_overrides.json` entries; read by the engine only for cutoffs on or after `as_of` (entered by hand with hindsight, so never for history). |
| `notes.inputs.teams` | Names the tool accepts: `data.teams` ∪ every team with a series. |
| `notes.inputs.aliases` | Short name → team (`data/team_aliases.json`), e.g. `"nip" → "Ninjas in Pyjamas"`. |
| `notes.inputs.names` | Normalised player id → display id (`data.players`). |
| `notes.inputs.fixtures` | `[day, event, team_a, team_b]` of `fixtures[]` (freshness scope, next-match context). |
| `notes.inputs.maps` | Every map with round scores of a finished series at a tracked S/A event, oldest first: `[date, event, t1, t2, map, s1, s2]` (forfeits and maps without round data left out; OVERTIME, MOMENTUM). Grows per map played (~80 KB a year packed, in the quarter shards). |
| `notes.inputs.team_geo` | `team → [location, region]` from the Liquipedia team infobox (`data.teams`), for HOME_CROWD. Per team. |
| `notes.inputs.event_info` | `event name → [type, country]` from each tracked event's infobox, for HOME_CROWD. Per tracked event. |
| `notes.facts` | `data/notes_facts.json` after validation (fact schema v1; malformed facts are dropped at build). |
| `notes.freshness` | The `notes_freshness` signal over teams with a fixture in the next 3 days, the fetcher's scope (contracts, section 2). |
| `notes.next` | `team → {day, event, opp}`: the team's next fixture within `config.next_match_days` (team-page notes count rest to it). |
| `notes.summaries` | Event match id → `{headline, summary, favourite, win_prob_a, team_a, team_b, model, generated_at}`: the AI-written "why the model picks X" (`data/notes_summaries.json`, `insights/notes_summarize.py`) for this build's matches. The page shows one only while the model's call still has the same favourite and is within 5 points of `win_prob_a`; otherwise its rule-based summary. |
| `notes.recaps` | Event match id → `{headline, summary, winner, result, model, generated_at}`: AI-written post-match recaps (`insights/notes_summarize.py`); the page falls back to a rule-based recap from the match data. |
| `notes.inputs_version` | sha1-12 of the section's canonical JSON: the snapshot id every notes URL carries (`?v=`). |

Nothing is pre-rendered: the same section is written to
`viewer/notes-inputs.json` (published as `public/notes/<v>/core.json`, whose `shards`
index names one `<YYYY>q<N>.json` per quarter of series, lineups and map rows: `notes.shard_inputs`;
the endpoint's fallback loads all of them and checks the hash, or answers 503), packed
(`insights/notes.pack_inputs`: `inputs.packed = {strs, series, lineups, maps}`, names interned;
`notes.unpack_inputs` restores the plain form; `squads` holds only the spells tenure can
read), and the page
asks `GET /api/notes_api` (`api/notes_api.py`) for the notes it shows
([notes-contracts.md](notes-contracts.md) section 4).

The page inlines only `NOTES` (`notes_data.page_payload`): `v`
(`inputs_version`), `as_of`, `freshness`, `next`, `api` (the endpoint
path), `sum` (= `notes.summaries`) and `recap` (= `notes.recaps`). The endpoint, the CLI and the future chatbot all call the same engine
functions over this snapshot.

Point-in-time: a note as of cutoff C uses series and lineup rows dated
before C's day and facts observed before C (`evaluation/leakage_check.py`,
test 8).

## data.stats (v2, optional)

Additive within v2: a page that ignores it renders as before, and the bundle
version is unchanged. Built by `viewer/stats_build.py` `build()` inside
`build_data()`. It only counts: no model math, no estimate. Deterministic for
identical inputs.

Sources (one per number, so no series counts twice): series and map results,
records, streaks, scorelines and player results come from `data/matches.json`
(S/A series since 2023); round and side numbers come from the parsed 2026 event
pages (`data.events[].matches[].maps[]`); lineups from `data/lineups.json`
(series since 2024-02); Elo from the same per-series trace as
`data.teams[].trace`, without its 40-point cap.

```
{
  "v": 1, "as_of": "YYYY-MM-DD", "window_days": 180,
  "teams": { "<team>": {                       # every key of data.teams
      "rec":    {"all": [w, l], "d90": [w, l], "maps90": [w, l]},
      "streak": ["W" | "L", n] | null,
      "best":   n,
      "sl":     {"20": n, "21": n, "12": n, "02": n},
      "ot":     [ot_maps, maps_with_round_data],
      "peak":   [rank, "YYYY-MM-DD"] | null,
      "top10w": n,
      "recent": [["YYYY-MM-DD", opp, own_maps, opp_maps, opp_elo | null, event, bo], ...],
      "maps":   { "<map>": {"n", "w", "rn", "rd", "ct": [won, played], "t": [won, played],
                            "hw", "hl", "last"} },
      "elo":    [["YYYY-MM-DD", elo], ...],
      "eras":   [{"p": [player keys], "from", "to", "n", "w"}, ...]
  }},
  "players": { "<player key>": {
      "teams": [{"team", "from", "to", "n", "w", "mw", "ml"}, ...],
      "n", "w", "ev",
      "mates": [[player key, n], ...]
  }},
  "maps":     { "<map>": {"n", "ct", "rounds", "ot", "close"} },
  "elo_rank": [[team, elo, rank_now, rank_30d_ago | null], ...]
}
```

Teams (window = the last `window_days` days before `as_of`):

- `rec.all`: every series in matches.json; `d90`: series in the last 90 days;
  `maps90`: maps won/lost in the last 90 days.
- `streak`: current series streak over all series (`null` with none);
  `best`: longest win streak inside the window.
- `sl`: Bo3 series in the window by map score (own first; a forfeit or
  unfinished Bo3 with another score is not counted).
- `ot`: maps in the window that went to overtime, of maps with round data.
- `peak` / `top10w`: Elo rank among the teams of `data.teams` at weekly samples
  (`as_of`, `as_of - 7`, ... back 364 days; a sample day D ranks Elo before
  D; ties break by name). `peak` is the best rank and the first sample date at
  that rank; `top10w` counts samples ranked 1-10.
- `recent`: the newest 12 series in the window, newest first; `opp_elo` is the
  opponent's Elo before that day (`null` with no earlier series); `bo` from
  matches.json `best_of`.
- `maps[m]` (window): `n`/`w` maps played/won and `last` (latest date) from
  matches.json; from the event round data: `rn` maps with round scores, `rd`
  round difference over them, `ct`/`t` = [rounds won, rounds played] on that
  side in regulation (overtime excluded; t1's CT rounds played =
  `side1.ct + side2.t`), `hw` = average rounds conceded in maps won, `hl` =
  average rounds won in maps lost (`null` without such maps; 2 decimals).
  A map with round data but no matches.json row would have `n = 0` (none today).
- `elo`: the last trace point of each 7-day bucket counted back from `as_of`,
  over the last 365 days, oldest first. Integers.
- `eras`: runs of consecutive series with the same five (as a set), newest
  first, at most 6. A series where exactly one player differs and the next
  series is back to the era's five is a stand-in and stays in the era.

Players:

- Key: the **lowercased handle**. `data.players` is keyed by `id.lower()` and
  `data/lineups.json` stores lowercase handles, so the two meet directly. A
  handle without a `data.players` row still has an entry (the page shows the key).
- Included: every handle in a lineup that is in `data.players` or played a
  series in the last 365 days. (`data.players` rows with no lineup have no entry.)
- `teams`: stints of consecutive series for the same team, newest first (a
  return to a team after playing for another is a new stint); `mw`/`ml` maps
  won/lost. `n`/`w` series and wins in total, `ev` distinct events.
- `mates`: top 5 teammates by series together (ties by key).

Global:

- `maps[m]` (window, event round data): `n` maps, `ct` share of regulation
  rounds won by the CT side, `rounds` average regulation rounds (2 decimals),
  `ot` share of maps that went to overtime, `close` share decided by <= 3 rounds.
- `elo_rank`: the site's only ranking: every `data.teams` team with an Elo (at
  least one rated series) and a series of any tier, rated or lower-tier
  (`data/matches_lower.json`), in the 90 days before `as_of`, by current Elo
  (ties by name; `events.rank_active`); `rank_30d_ago` is the rank by Elo
  before `as_of - 30` among the teams in the ranking on that day.

Shares have 4 decimals. Size about 250 KB of the bundle.

## Staleness contract

- `data_through` is always present and honest: it is the max series date in
  `data/matches.json` at build time.
- The frontend renders it verbatim ("data through 2026-10-09"). It must never be
  hidden, rounded, or replaced with "live".
- If a build fails, the previous bundle stays live with its age showing.
  Empty/broken is the only unforgivable state.
