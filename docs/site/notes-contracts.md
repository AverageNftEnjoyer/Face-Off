# Matchup notes: shared contracts (fact schema v2; note schema and tool v1)

Three contracts every piece of the notes feature speaks: the fact schema (what
the retired fetcher wrote), the note schema (what the rule engine emits and the page
and tool read) and the tool interface. **A change to any field here bumps that
contract's version and updates this file in the same change.**

Notes are **context, not signal**: no note, fact or notes field is ever read
by `model/predictor.py`, `model/backtest.py` or any weight fit.

---

## 1. Fact schema v2 (`data/notes_facts.json`)

**Frozen since 2026-11-11.** It was written only by `collectors/notes_fetch.py`
(one OpenAI web-search call per team), retired that day: the AI provider is
Groq only, and Groq has no web search, so no fact is written any more. Facts
are validated by `insights/notes_facts.py::validate_fact` on read (a fact that
fails is dropped, never repaired). Every fact also obeys the age cap below
(`FACT_MAX_AGE_DAYS`), so the "latest" notes show none of the frozen facts and a
past match still sees what was known before it was played.

**v2 (2026-11-03)** adds only optional fields and one news type: the event-form
block on a form fact (`event`, `rating_event`, `maps_event`, `event_url`), the
`absence` news type and its `reason`. A v1 fact is a valid v2 fact with the
same `id` (a v2 key enters the id only when the fact has it), so a store
written as `"fact_schema": 1` is read as it is (`notes_facts.READ_SCHEMAS`);
the next fetch rewrites it as 2. A reader written for v1 keeps working:
`notes_facts.live_news` returns only `stand_in` and `roster_rumor` unless asked
for more (`live_absences`, or `types=NEWS_TYPES`).

```json
{
  "fact_schema": 2,
  "updated_at": "2026-10-14T06:00:00Z",
  "form": [ <form fact>, ... ],
  "news": [ <news fact>, ... ]
}
```

`updated_at` is the time of the last fetch run that wrote the file (data, not
a clock read by the engine). Facts were **appended**: a re-fetch added a new
observation, older observations stayed so historical as-of queries can read what
was known then.

**Age cap (2026-11-11), every type**: a fact counts on cutoff C only when
`observed_at < C` and `C − observed_at ≤ FACT_MAX_AGE_DAYS` (14 days, the form
facts' own expiry). A web fact nobody re-checks never stays on the page past two
weeks, whatever its `until` or the 90-day rumour window says.

### Common fields (both types)

| Field | Type | Req | Rule |
|---|---|---|---|
| `id` | string | yes | 12-hex sha1 of the fact's identity fields + `observed_at` (`notes_facts.fact_id`) |
| `team` | string | yes | Exact bundle team name (`data.teams` key); the fetcher maps HLTV names before writing |
| `player` | string | yes | Player nickname as shown by the source (case kept) |
| `observed_at` | string | yes | UTC `YYYY-MM-DDTHH:MM:SSZ`: when the fetcher read the source |
| `source_url` | string | yes | `https://` URL of the page the numbers / news came from. No source, no fact |
| `source` | string | yes | Short label shown on the page: `HLTV`, `Liquipedia`, or the outlet's domain |
| `method` | string | yes | `scrape` (HTTP fetch + LLM extractor) or `web_search` (LLM with web search) |

### Player-form fact (`form[]`)

| Field | Type | Req | Rule |
|---|---|---|---|
| `rating_last30` | number | yes | 0.3 ≤ x ≤ 2.5 (HLTV Rating, last 30 days) |
| `rating_baseline` | number | yes | 0.3 ≤ x ≤ 2.5 |
| `baseline` | string | yes | `last12m` or `career` |
| `maps_last30` | int | yes | 0 ≤ n ≤ 80 |
| `rating_version` | string | no | e.g. `2.1`, `3.0` as labelled by the source |
| `event` | string | no (v2) | Event-form block: the team's current or most recent event (ended within 30 days), as HLTV names it; plain label, 1-80 characters |
| `rating_event` | number | with `event` | 0.3 ≤ x ≤ 2.5: the player's HLTV Rating at that event |
| `maps_event` | int | with `event` | 1 ≤ n ≤ 40: maps he played at that event |
| `event_url` | string | no (v2) | `https://` HLTV page the event numbers are on, when it is not `source_url`; only with the block |

`event`, `rating_event` and `maps_event` come all three or not at all. The
fetcher drops a failing block on its own and keeps the 30-day form. A form
fact's `source_url` and `event_url` must be on HLTV (`SOURCE_HOSTS["form"]`).

Expiry: an observation counts on cutoff C only when `observed_at < C` and
`C − observed_at ≤ 14 days`. Per (team, player) the newest such observation
is used.

### News fact (`news[]`)

| Field | Type | Req | Rule |
|---|---|---|---|
| `type` | string | yes | `stand_in`, `roster_rumor` or (v2) `absence` |
| `date` | string | yes | `YYYY-MM-DD`: the date the source dates the news / the stand-in starts / the first day the player misses |
| `replaced` | string | no | `stand_in`: the regular being replaced |
| `until` | string | no | `stand_in` / `absence`: last day it applies, `YYYY-MM-DD` |
| `event` | string | no | `stand_in` / `absence`: event name it is announced for |
| `move` | string | no | `roster_rumor`: `in` (linked with joining `team`) or `out` (linked with leaving) |
| `other_team` | string | no | `roster_rumor`: the other organisation named |
| `reason` | string | `absence`: yes; else absent | `illness`, `injury`, `visa`, `personal` or `other` (`other` when the source gives none) |

`absence` (v2): a current player of `team` (the fetcher checks the bundle
roster) misses a match or event. `player` is that player. News sources are
`SOURCE_HOSTS["news"]` (HLTV, Liquipedia, dust2.us, Dexerto).

Expiry on cutoff C (day = C's date): every type needs `observed_at < C` and the
age cap above.
`stand_in` is active while `date − 3 days ≤ day ≤ until` (no `until`: `date +
21 days`); `absence` the same, with `date + 14 days` when there is no `until`.
`roster_rumor` is shown while `day − date < 90 days`. A rumor is never
phrased as fact.

---

## 2. Note schema v1

Every note, whatever surface it appears on:

```json
{
  "id": "5f0c2a91d3b7",
  "rule": "SHORT_REST",
  "scope": "team",
  "team_scope": "Aurora",
  "kind": "fact",
  "headline": "Short rest: last played ESL Pro League Season 24 (Semifinal) 3 days ago",
  "evidence": "Last official: 2026-10-11 · 9 officials in the last 14 days",
  "values": {"days": 3, "event": "ESL Pro League Season 24", "stage": "Semifinal", "last_date": "2026-10-11", "n14": 9},
  "source": "matches",
  "source_url": null,
  "observed_at": "2026-10-11",
  "age_days": 3,
  "rank": 2
}
```

| Field | Type | Meaning |
|---|---|---|
| `id` | string | 12-hex sha1 of `rule|team_scope|values` (stable; duplicates share an id, which is a bug the engine refuses) |
| `rule` | string | One of the rule names in `notes.RULES` |
| `scope` | string | `team` (about one team, any opponent) or `matchup` (about this pairing: head-to-head) |
| `team_scope` | string | The team the note is about (for `matchup` notes, the team the sentence is about) |
| `kind` | string | `fact` or `rumor` (rumors render tagged and dimmed) |
| `headline` | string | One plain line, built from a template in `notes.py`, never by an LLM |
| `evidence` | string | The numbers behind it, `·`-separated |
| `values` | object | The same numbers, machine-readable (what an LLM should quote) |
| `source` | string | `matches` (data/matches.json), `lineups` (data/lineups.json + squads), `events` (tracked events: map round scores, event and team infoboxes; since tool 1.2.0), or a web fact's `source` label |
| `source_url` | string\|null | Web facts only; `null` for bundle-derived notes |
| `observed_at` | string | `YYYY-MM-DD`: date of the newest information the note rests on |
| `age_days` | int | asof day − `observed_at` (≥ 0) |
| `rank` | int | Position of `rule` in the fixed importance order (1 = most important) |

### Importance order (fixed)

1 STAND_IN · 2 SHORT_REST · 3 COLD_REST · 4 TENURE_NEW · 5 NEW_ADDITION ·
6 REVENGE · 7 HOME_CROWD · 8 HOT_PLAYER · 9 COLD_PLAYER · 10 STREAK ·
11 MOMENTUM · 12 OVERTIME · 13 HEAVY_SCHEDULE · 14 TENURE_STABLE ·
15 ROSTER_RUMOR

(Tool 1.2.0 added HOME_CROWD, MOMENTUM and OVERTIME; the ranks of the rules
after them moved down. Read `rank`, never a hard-coded number.)

### Tracked-event rules (tool 1.2.0)

Thresholds are `notes.CONFIG`; `research/notes_eval.py` reports their fire
rates from the built bundle. All three read only rows dated before the cutoff
day (leakage test 8 covers them with canary events).

| Rule | Fires when | `values` |
|---|---|---|
| `HOME_CROWD` | The series' event is a LAN (infobox type `Offline`) in the team's own country (`scope: "country"`), or in its region (`scope: "region"`): the host country's region is the single region every team located there names, the region is not in `home_region_skip` (Europe), the team is not from the host country and the opponent is from neither. Countries match case-insensitively or through `notes.COUNTRY_ALIASES` (`USA` = `United States`). Says only that the crowd is a home one. | `event`, `country`, `team_location`, `team_region`, `scope`, (`region`) |
| `OVERTIME` | Overtime maps (the winner took more than 13 rounds: MR12) at tracked S/A events: at least `ot_min_maps` (5) in the last `ot_window_days` (180) with at most `ot_low_share` (20%) or at least `ot_high_share` (80%) won (`trigger: "record"`), or at least `ot_event_min` (3) already at this event (`trigger: "event"`). Forfeits are skipped. | `window_days`, `ot_maps`, `won`, `lost`, `maps`, `event`, `event_ot_maps`, `event_won`, `last` {date, event, opp, map, score, won}, `trigger` |
| `MOMENTUM` | One note a team, the first that holds: every map won or every map lost at this event, at least `momentum_event_maps` (5) (`kind: "event_run"`); at least `momentum_map_run` (8) straight maps won or lost within `momentum_window_days` (60) (`kind: "map_run"`); a round difference of at least `momentum_rd_per_map` (5) a map either way over the last `momentum_maps` (10) maps, all within the window (`kind: "round_diff"`). | `kind` and its counts (`won`, `lost`, `n`, `round_diff`, `per_map`, `since`, `last`) |

The series' event is the `event` argument; without it, the one fixture on
`match_day` naming the team (and the opponent) in the snapshot's fixtures.
Map rows come from the tracked events of the current calendar year
(`collectors/events.py`), so a window reaching into the previous year sees only
this year's maps.

A matchup keeps at most 6 notes: sorted by (`rank`, side order a → b,
magnitude desc, `id`), at most `CONFIG["max_per_rule_team"]` of one rule per
team. Team pages keep at most `CONFIG["max_team_notes"]`.

### Freshness signal (`notes.freshness` in the bundle, and in tool output)

```json
{"as_of": "2026-10-15", "facts_updated_at": "2026-10-14T06:00:00Z",
 "oldest_fact_age_days": 2, "stale": false, "stale_after_days": 7,
 "scope_teams": 18, "teams_with_no_facts": ["9z"], "facts_live": 64}
```

Computed over the **scope teams** (teams with a fixture in the next 3 days: the retired fetcher's scope).
Since the fetch was retired, `stale` is true on every new build; the page no longer shows this signal
(tool output keeps it, unchanged).
`oldest_fact_age_days` is the age of the oldest *newest* fact among scope
teams that have any (null when none); `stale` = `oldest_fact_age_days > 7` or
no fact run at all.

---

## 3. Tool interface v1 (`insights/notes.py`; manifest `docs/site/notes-tool-manifest.json`)

```
get_notes(team_a, team_b, asof_date, bundle, match_day=None, event=None) -> dict
get_notes_batch(matchups, asof_date, bundle) -> dict
team_notes(team, asof_date, bundle) -> dict
```

- `bundle`: the parsed `viewer/data-bundle.json` (only `bundle["notes"]` is read).
- `asof_date`: `YYYY-MM-DD` (information cutoff = start of that day UTC: a match
  played that day sees only what was known before it) or
  `YYYY-MM-DDTHH:MM:SSZ` (cutoff = that instant) or `latest` (= the bundle's
  `notes.live_cutoff`: everything known now). **The leakage enforcement
  point**: series dated on or after the cutoff day and facts observed at or after
  the cutoff are invisible.
- `team_a` / `team_b`: bundle name, case-insensitive; short names from
  `data/team_aliases.json` (`nip`, `9z`, `aurora`) resolve to the full name,
  which the output returns.
- `match_day`: day the series is played (rest / schedule counts run to it);
  default = asof day. Never moves the information cutoff.
- `event`: the series' event name; a SHORT_REST at that same event is not shown
  (playing again inside one event is not rest). HOME_CROWD, OVERTIME and
  MOMENTUM read it as the series' event (without it: the one fixture on
  `match_day` naming the team, if any).
- `matchups`: `[{"team_a", "team_b", "match_day"?, "event"?}]`.

Success:

```json
{"tool": "faceoff_get_notes", "tool_version": "1.2.0", "note_schema": 1, "ok": true,
 "team_a": "Aurora", "team_b": "9z", "asof_date": "2026-10-14", "match_day": "2026-10-14",
 "notes": [<note>, ...], "omitted": 2, "freshness": {...},
 "counted_in_win_probability": false}
```

`omitted` = notes that fired but fell outside the cap (`limit`, default 6,
1-24). Since tool 1.1.0 the output also carries `sheet`: the fact sheet
(last match, rest, schedule load, streak and last ten, the five and its days
together, web form facts; for a matchup also the head-to-head record and
recent meetings), always filled whether or not a rule fired, under the same
cutoff rules. The site's Notes tab shows the notes and the sheet. `notes: []` with
`ok: true` means the rules ran and nothing fired, never a failure.

Errors (`ok: false`, never an empty note list):

```json
{"tool": "faceoff_get_notes", "tool_version": "1.2.0", "ok": false,
 "error": {"code": "UNKNOWN_TEAM", "message": "No team named 'Aurorra' in the bundle.",
           "team": "Aurorra", "close_matches": ["Aurora"]}}
```

| `code` | Extra fields |
|---|---|
| `UNKNOWN_TEAM` | `team`, `close_matches` (≤ 5, `difflib`) |
| `SAME_TEAM` | `team` |
| `BAD_DATE` | `field`, `value` |
| `MISSING_FIELDS` | `fields` (dotted bundle paths that are absent) |
| `BAD_SCHEMA` | `found`, `supported` (bundle `notes.schema` versions) |

Batch: `{"tool", "tool_version", "ok": true, "results": [<get_notes output>, ...]}`;
one bad matchup is an error object in its slot, the others still return.

**Versioning**: `tool_version` is semver. A breaking change to the output or
the note schema bumps the major (and `note_schema`); new optional fields or
new rule values bump the minor (1.2.0: HOME_CROWD, MOMENTUM, OVERTIME, source
`events`; note schema unchanged at 1, snapshot `inputs` schema unchanged at 1:
its new fields `maps`, `team_geo`, `event_info` are optional and read with
defaults).

CLI: `python insights/notes.py --a Aurora --b 9z --date 2026-10-14 [--bundle PATH] [--team-only]`.

---

## 4. Serving: on-demand notes over HTTP (decision record, 2026-10-15)

### Decision

Notes are **computed on request and cached**, not pre-rendered for every
page and pairing. The page ships no notes; it asks `GET /api/notes_api` for
the matchup or team it is showing. This **replaces** the original plan's
"precomputed at ingestion, static bundle, no runtime server" for the notes
panels (the rest of the site stays fully static).

### Why (alternatives weighed)

| Option | Against it |
|---|---|
| Pre-render everything into the page (v1 of this feature) | 730 KB on every page load for notes most visitors never open; grows with matches. |
| Pre-render all N² pairings as static files | ~6 k pairs × live events, frozen at "now": no historical asof, no arbitrary event, and every pair is rebuilt on every refresh although few are viewed. N² is fine at 78 teams, not at 300. |
| **Lazy endpoint + CDN cache (chosen)** | A runtime function: regional (not edge) compute, cold starts, Vercel execution limits. Accepted because the work is a few ms of pure CPU, the CDN serves every repeat, and it keeps one engine for the page, the CLI and the future chatbot. |

Consequences, stated plainly:
- **Not edge compute.** Vercel Python functions run in one region. The CDN
  cache helps only on hits; a miss pays a cold start (Python start + loading
  the ~1 MB inputs file) — expected well under a second, fine for a panel
  below the fold.
- **Cost.** No LLM, no key. Invocations count toward Vercel's function quota
  (free tier ample: one invocation per distinct URL per data version, repeats
  are CDN hits).
- **Failure.** If the function is down the panel says "Context unavailable
  right now" with a retry; nothing else on the page depends on it.

### Immutable snapshot + asof: the semantics

- Each build produces one **inputs snapshot** (`viewer/notes-inputs.json`,
  the bundle's `notes` section without anything pre-rendered), identified by
  `inputs_version` = sha1-12 of its canonical JSON. It covers results,
  lineups and web facts, so a facts-only fetch also changes it. The snapshot
  is never modified; the page carries its version (`NOTES.v`). The file stores
  `series` and `lineups` packed (`notes.pack_inputs` / `unpack_inputs`, names
  interned), so it stays small as history grows (~85 KB a year). Since tool
  1.2.0 it also holds `maps` (round scores of every map at a tracked S/A event,
  packed and sharded with the series: ~80 KB a year), `team_geo` (team ->
  [location, region], per team) and `event_info` (event -> [type, country], per
  tracked event); the last two are infobox fields, not dated results. The published
  copy is split: `public/notes/<v>/core.json` plus one file per quarter of
  series, lineups and map rows (`notes.shard_inputs` / `join_shards`), each under 500 KB.
- The engine is a pure function
  `notes = f(snapshot, team_a, team_b, asof, match_day, event)`.
  Same arguments → same bytes, always (tests/test_notes.py).
- `asof` is **an information cutoff inside that snapshot**, applied by fixed
  rules on dated fields only: series, lineup and map rows dated before the cutoff
  day, facts with `observed_at` before the cutoff instant, fact expiry per
  section 1. Different `asof` values on one snapshot *deliberately* give
  different notes (a historical view of what was known then); that is a
  property of the arguments, not drift. Nothing reads a clock.
- `asof=latest` resolves to the snapshot's `live_cutoff`; the response echoes
  it as `asof_resolved`, so "latest" is fully determined by the snapshot.
- The cutoff is clamped to the start of `match_day` when that is earlier.

### HTTP contract

`GET /api/notes_api?v=<inputs_version>&a=<team>&b=<team>&asof=<YYYY-MM-DD|latest>[&day=YYYY-MM-DD][&event=<name>]`
or `...&team=<team>` for team notes. The body is exactly the section 3 tool
output (plus `asof_resolved`, `inputs_version`).

| Status | When | Cache |
|---|---|---|
| 200 | `ok: true` | `s-maxage=86400` (the URL carries `v`, so a new snapshot is a new URL) |
| 400 | `BAD_REQUEST` (missing / malformed parameter), `BAD_DATE`, `SAME_TEAM` | short |
| 404 | `UNKNOWN_TEAM` with `close_matches` (validated server-side, never a 500) | short |
| 409 | `STALE_VERSION`: `v` is not the snapshot this deployment serves; body carries `current` (the page reloads its version) | none |
| 503 | `UNAVAILABLE`: inputs could not be loaded | none |

The page builds canonical URLs (fixed parameter order, `latest` for unplayed
fixtures and team pages, the match day for played ones) so equal requests
share one cache entry. Cache layers: page memory → Vercel CDN (keyed by URL)
→ a small LRU inside the warm function.
