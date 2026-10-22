# Context plane: design

Status: built, shadow mode (2026-10-21). Directive: "Faceoff Context Plane —
Architecture & Build Directive" (owner, Oct 21). Decisions: ADR-001 (two planes,
the wall), ADR-002 (environment), ADR-003 (API versioning, unknown as a result).
Verification: [verification.md](verification.md).

## The wall

| Plane | Data | May influence |
|---|---|---|
| Rated | `data/matches.json` (S/A) | Elo, the blend, every probability, every pick |
| Context | the Postgres context store (`context_records`, `context_meta`; B-tier and below, from `data/matches_lower.json`) | whether a pick is published (a future gate), what context is shown |

Context data never moves a rating, a probability or a pick's direction. Zero is
the spec: there is no small influence.

How it is enforced, not just agreed:

1. **Trust zone.** All context code is in its own folder, `context/`. The
   rated folders (`model/`, `evaluation/`) import nothing from it.
2. **One read path.** `context/context_api.py` is the only reader the rest of
   the repo may import, and only a module listed in
   `context_contract.SANCTIONED_CONSUMERS` may do so (empty today). Outside
   `context/`, `context_store` is imported only by the wall check.
3. **The dormant path is pinned.** `model/backtest.py` can fold
   `matches_lower.json` into Elo (`LOWER_TIER_ELO_WEIGHT`), a path left over
   from an earlier experiment. It is switched off (0.0), and
   `checks/context_wall.py` fails if anyone turns it on. The rated code was not
   edited (directive §10).
4. **Checked by experiment as well as by static rules.** V1 mutates both
   context files (winners flipped, 300 synthetic series between rated teams,
   lineups and environments changed) and requires every model number to be
   bit-identical. It also turns the dormant path on to prove the harness would
   catch a leak.

## Components

```
 data/matches_lower.json ──┐   (pipeline/lower_refresh.py, unchanged)
 data/event_lineups.json ──┤
 Liquipedia page cache ────┤   (environment, lineage; no network)
 data/matches.json ────────┘   (tracked pool, rated ids: read only)
          │
          ▼
 C1 context/context_ingest.py ──► C2 context/context_store.py ──► Postgres context_records / context_meta
          │                                                           │
          ▼                                                           ▼
 C4 context/context_quality.py ──► data/context_dq.json      C3 context/context_api.py
      (+ checks/context_wall.py static status)                   (sole read path; no consumer yet)
```

| ID | Module | Contract |
|---|---|---|
| C1 | `context/context_ingest.py` | §5.3: idempotent upsert keyed on `match_id`; a failure keeps the prior store and marks the DQ report degraded |
| C2 | `context/context_store.py` | §5.1 records + lineage, versioned (`rev`, `revised`, `absent_since`); atomic, one record per line |
| C3 | `context/context_api.py` | §5.2 v1, point-in-time `as_of` on every function |
| C4 | `context/context_quality.py` | §6 observability: measured every refresh |
| — | `context/context_contract.py` | the frozen contracts (Phase 0), rollout flags |
| — | `checks/context_wall.py` | V1 (`--bundle`) and V2 |

**Tracked pool (C1 scope):** teams with a rated series in the trailing 365
days, plus teams with a scheduled rated match in the next 14 days
(`checks/roster_freshness.scope`). An event page is ingested when at least one
of its teams is in the pool, and its out-of-pool opponents come with it. A
lower-tier record whose `match_id` is a rated series is skipped, because the
rated plane owns it.

**Cadence:** a soft step in `pipeline/daily_refresh.py` ("context plane"),
after the lower tier and the event lineups. It needs no network and takes
about 3 seconds. The daily workflow commits `data/`, so the store and the DQ
report are committed with the rest.

**Degradation:** if the store is missing or unreadable, or the DQ health is
"degraded", the API still answers from the rated plane. Context-only fields
come back as None, and every profile carries `context_unavailable`, which is
an insufficient-data flag. The rated pipeline never imports context code, so
it cannot be affected.

## Contracts (frozen, v1)

### Canonical record (`STORE_SCHEMA` 1)

| Field | Notes |
|---|---|
| `match_id` | from the source (`matches_lower.json`) |
| `date`, `event`, `event_page`, `tier`, `kind` | as sourced (`kind`: main / qualifier / sa_gap) |
| `environment` | `lan` / `online` / `unknown` (ADR-002) |
| `teams`, `winner`, `best_of`, `maps[] {map, winner}` | as sourced |
| `lineups {team: {players, source}}` | `source`: `match` (the team's registered lineup on this record's event page or its nearest ancestor), `roster_asof` (the squad history active on the date, 5-6 players), `missing` (players `[]`). Nothing is backfilled silently. |
| `lineage` | `source_page`, `retrieved_at` (the page's cache time), `env_page` (the page the environment was read from), `rev`; `revised` and `absent_since` when they apply |

### Context API v1

```
coverage(team, window=90, as_of)     -> {counted_maps, all_maps, counted_matches, all_matches}
roster_together(team, as_of)         -> {status: known|unknown, matches, maps,
                                         by_environment: {lan, online, unknown: {matches, maps}},
                                         span: [from, to] | None, five, (reason when unknown)}
map_depth(team, map, as_of)          -> {played, won, by_plane: {rated, context},
                                         by_environment: {lan, online, unknown}}
team_context_profile(team, as_of)    -> {first_seen, last_played, freshness, dq_flags}
```

Point-in-time: a result counts when it is dated before `as_of`, and a squad
move counts when it is dated on or before `as_of` (the existing `roster_state`
rule). `as_of` defaults to today. `unknown` is a result: its counts are None,
never 0. The insufficient-data flags are `roster_unknown`, `no_history` and
`context_unavailable` (`context_contract.insufficient_data(profile)`).

Additions made when the contract was frozen (ADR-003), relative to the
directive's sketch:
- `unknown` in `by_environment`;
- `five` and `reason` on `roster_together`;
- `window` defaults to 90 days;
- a lineup may list 6 players when the event page registered a sixth.

### Rollout flags (Phase 3)

`context_contract.CONSUMERS = {"gate": False, "presentation": False, "notes": False}`.
For a local trial, `FACEOFF_CONTEXT_<NAME>=1` turns one consumer on. Wiring a
consumer means four steps:
1. add its module to `SANCTIONED_CONSUMERS`;
2. read the API only behind `enabled("<name>")`;
3. pass that consumer's own ship gate;
4. turn the flag on.

## DQ baseline (measured 2026-10-21, real data)

From `data/context_dq.json` and the store:

| Metric | Value |
|---|---|
| Records / events | 8,318 series / 273 event pages (2025-01-09 .. 2026-10-20) |
| Source records skipped (no tracked-pool team) | 720 of 9,214 |
| Tracked pool | 80 teams |
| Tier as sourced | B 7,973 · A 305 · S 40 (A/S here are qualifier and gap pages outside `matches.json`); only S, A and B are ever ingested |
| Environment | online 6,864 · lan 1,519 · unknown 111 → **98.7% resolved**; 7,828 read from the record's own page, 666 from a parent page; unknown = 3 hybrid "Online/Offline" events |
| Lineup source (team-slots) | match 95.3% · roster_asof 1.2% · missing 3.5%; for tracked-pool teams: 5,093 / 86 / 13 (99.7% from the event page) |
| Lineage | 0 records without `retrieved_at`; 0 absent from source |
| Idempotency | second run: all records unchanged, byte-identical file |
| Isolation | static check pass; end to end pass (12,733 model values, 0 changed) |

What the context plane adds (365 days to 2026-10-21, tracked pool):

- Pool teams with maps in the window: 80. 71 of them have context maps. Total
  maps go from 4,668 rated to 10,639 with context.
- Teams with fewer than 20 rated maps: 35. With context, 32 of those reach 20
  or more. The biggest gains: Nemiga Gaming 10 → 252, Eternal Fire 0 → 196,
  Team Nemesis 15 → 201.
- BIG: 26 rated series in 180 days, 38 with context. The directive's "312 days
  unmoved" premise does not hold on the current data: BIG played rated series
  on 10-02, 10-03, 10-19 and 10-20.

Gaps found:

- **16 of the 80 pool teams come back `roster_unknown`.**
  - 15 have no squad history: 3DMAX, BBL Esports, Change The Game, Fisher
    College, Fluxo, Gaimin Gladiators, Gentle Mates, Haunted House, Last
    Bullet (Chinese team), PRIVATE, Passion UA, RED Canids, SemperFi Esports,
    THUNDERdOWNUNDER and The Huns Esports. `event_lineups.json` reads squads
    only from cached team pages, and the site caches those pages only for
    teams with a current lineup. Fetching the team pages of pool teams would
    close most of this gap. It is not done here, because it needs network
    requests in the refresh budget.
  - Virtus.pro has 4 active players since f0r3ver left on 2026-10-09. That is
    a true unknown.
- The 111 unknown-environment records are three hybrid events. They stay
  unknown (ADR-002).

## Not in this delivery

- **C5 consumers.** The data-sufficiency gate was scrapped on 2026-10-21, so no
  gate reads the API. V3 is verified to the contract boundary: the PRIVATE
  profile carries `roster_unknown`, and `insufficient_data()` returns it.
- **Removing the dormant Elo path** from `model/backtest.py` would edit rated
  code, which §10 forbids. It is pinned at 0 instead.

## Store in Postgres and the daily B-tier audit (2026-10-22)

- **Store:** the context store is the Postgres tables `context_records` (one row
  per record, `match_id`, the record as JSONB, queryable columns generated from
  it) and `context_meta` (schema, api, refreshed, pool, envs). Migration 0003,
  `db/DATA_DICTIONARY.md`. `context_store.load()` / `save()` keep their
  interface. A save writes only the records that changed. A missing database
  degrades the Context API to rated-only, as a missing file did. The first
  refresh against an empty database carries the last `data/context_store.json`
  over (lineage and revisions) and deletes it.
- **Who needs `DATABASE_URL`:**
  - the daily refresh (ingest);
  - the site build check, and the Vercel build (`context_export`);
  - the context freshness check;
  - the ledger step (its context snapshot).

  Without it the team pages show rated series only.
- **Window:** every lower-tier run works on the last 30 hours only (that day's
  events plus a buffer). A page fetched under 3 hours ago is not fetched
  again. The rebuild drops a series listed on two event pages (same day, pair,
  winner and maps; a same-day rematch stays), so no series is stored twice.
- **Sweep:** once a day (the evening refresh) `pipeline/lower_refresh.py`:
  - reads the B-tier category's additions of the last 30 hours;
  - lists every running event's stages again;
  - spends up to 60 requests.
- **Audit:** `checks/lower_coverage.py`, `data/lower_coverage.json`.
  - **Our pages:** every played match on our in-scope pages in the last 30
    hours must be in the lower file.
  - **Valve:** Valve's series between teams we know that neither results file
    has are classified. Forfeits are closed as such. Every other gap is
    searched on Liquipedia once:
    - a B-tier page is added and the lower file rebuilt in the same run, so the
      context store gets it the same day;
    - a rated event, or nothing found, goes to the "B-tier coverage gaps" issue;
    - any other tier is out of scope.

