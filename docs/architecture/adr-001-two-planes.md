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
