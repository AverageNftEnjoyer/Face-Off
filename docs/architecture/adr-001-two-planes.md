# ADR-001: Two data planes and the wall

Status: accepted, 2026-10-21. This supersedes the 2026-10-20 position that
there would be no B-tier data in the project.

## Context

The rated dataset (S/A tier, `data/matches.json`) is clean but thin:
- map pools rest on small samples;
- new teams arrive with no history;
- a team that plays mostly B-tier events looks inactive.

`data/matches_lower.json`, collected by `pipeline/lower_refresh.py`, already
holds 9,214 B-tier and qualifier series. Its only uses so far are team pages,
"ref only" map records, and an Elo path that is switched off.

## Decision

The project runs two planes.

- **Rated plane:** `data/matches.json`. It is the sole input to Elo, the blend
  and every published probability.
- **Context plane:** the context store, built from `matches_lower.json`
  (`data/context_store.json` until 2026-10-22; since then the Postgres tables
  `context_records` / `context_meta`, migration 0003). It holds coverage, roster continuity, map-pool depth
  and new-team history.

**The wall:** context data may decide whether a pick is published and what
context is shown. It never moves a rating, a probability or a pick's
direction, by any amount.

Enforcement is structural:
- the context code has its own folder, `context/`;
- `context/context_api.py` is the only read path, and only sanctioned
  consumers may use it;
- `checks/context_wall.py` runs a static import check, and pins the dormant
  `backtest.LOWER_TIER_ELO_WEIGHT` at 0;
- the V1 mutation test requires bit-identical model output when the context
  data is changed arbitrarily.

The enriched store is a separate file from `matches_lower.json`. Rated code
can already read `matches_lower.json`, through the dormant path. It never
names `context_store.json`, and the wall check fails if any module outside
`context/` does.

## Rejected alternative: fold B-tier results into Elo history

`LOWER_TIER_ELO_WEIGHT` already exists for this. It is rejected for three
reasons:
1. It mixes a much larger, noisier and weakly linked opponent pool into the
   ratings that every pick depends on.
2. Any influence it had on a pick would be invisible to a reader of the
   prediction.
3. The project's own evaluations never showed a gain that would justify it.

The path stays in `model/backtest.py`, switched off. Removing it would edit
rated code, which the directive forbids (§10). It is pinned at 0 instead.

## Consequences

- A future gate can use context (for example, "this team has 4 rated maps but
  60 context maps with this five") without changing a single probability.
- The page can show context labels, which follow the existing provenance rules
  ("ref only").
- Wiring any consumer is an explicit change: it adds the consumer to
  `SANCTIONED_CONSUMERS`, puts its reads behind its rollout flag, and passes
  that consumer's own ship gate.

## Amendment 1 (2026-10-22, by the owner): the matchup simulator

The rated plane is unchanged: Elo, the blend, every published pick, the
prediction ledger, rankings and stats read S/A series only, and
`LOWER_TIER_ELO_WEIGHT` stays 0.

The site's free matchup simulator (any two teams, picked by the visitor) is a
third output. It is not a prediction:
- It runs the same engine on a separate history: `backtest.History` with
  `all_tier` on and `lower_w = 0.25` (`viewer/sim_build.py`). A B-tier or
  qualifier series moves its Elo at a quarter of an S/A series (the best variant
  of the 2026-10-13 and 2026-10-22 re-tests), and counts fully as form, map
  records and veto evidence. The map pool stays the S/A one. Its win chances go
  through the calibration version in force (ADR-L5), as the page's own calls do.
- Its odds are static files (`sim/index.json`, `sim/teams/<slug>.json`), built
  beside the page and never part of the bundle. The page shows them with no
  pick and the label "Simulation, not a prediction".
- A pair with a real upcoming match shows that match's official call instead,
  so the site never shows two numbers for one match.
- It adds B-tier regulars (20+ series of any tier in 180 days) to the picker.
- Nothing reads its output: `checks/context_wall.py` fails when any module
  imports `sim_build`, or when a module other than `backtest.py` and
  `sim_build.py` names the all-tier history. The V1 check still compares every
  model number in the bundle.

Why: a team that plays mostly B-tier events (Eternal Fire: last S/A series
2025-03-29) was simulated from an Elo frozen at a former roster's value, and
the visitor had no current view of it. The owner's rule is that the site's
statistics and picks stay S/A, and all the data is still available to explore.
