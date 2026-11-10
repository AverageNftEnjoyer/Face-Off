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
`LOWER_TIER_ELO_WEIGHT` stays 0 (superseded by amendment 2 below).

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

## Amendment 2 (2026-10-22, by the owner): B-tier results rate stale teams

Amendment 1 left the rated plane S/A only. The daily run's form guardrails then
flagged official calls built on stale ratings: Eternal Fire (last S/A series
2025-03-29) was favoured 75% over MIBR from an Elo its former roster earned.

Decision: `backtest.LOWER_TIER_ELO_WEIGHT = 0.25` in mode `"stale"`
(`LOWER_STALE_DAYS = 90`). A B-tier or qualifier series moves the Elo of a side
that has played no S/A series in the 90 days before it, at a quarter of an S/A
step, and leaves an active side's Elo alone. Form, map records, head-to-head,
veto evidence, the prior-series counts and the stats stay S/A only. Picks are
still made only for S/A matches.

Evidence (2026-10-22, 603 primary rows, the shipped engine): log loss 0.6143 vs
0.6166, better on both halves of the window; 0.5513 vs 0.5664 on the 47 rows
with a stale team. The favourite-view ECE (0.0386 vs 0.0298) misses the old L3
margin; the owner waived it, since the Stage 2 calibration layer (ADR-L5) refits
the published probability daily. The variant was designed after the first
stale-row result, so it was not pre-registered.

What changes in the wall: `checks/context_wall.py` pins the weight and mode to
these values (any other fails), and V1 now mutates only the context store,
because `matches_lower.json`'s results are a rated input. The context store
(lineups, environment, lineage) still never moves a number.
`evaluation/leakage_check.py` aims its lower-tier canary at days when a stale
team plays, the only days the shipped mode reads.

## Amendment 3 (2026-10-29, by the owner): B-tier results rate every team

Amendment 2 let B-tier results move only a stale team's Elo. The owner's rule is that Elo
always carries B-tier results, at a small weight: A-tier teams play far fewer S/A series
than S-tier teams, so an S/A-only Elo knows less about them.

Decision: `backtest.LOWER_TIER_MODE = "elo"`. A B-tier or qualifier series moves both
teams' Elo at a quarter of an S/A step (`LOWER_TIER_ELO_WEIGHT = 0.25`, unchanged), whether
or not they played S/A lately. Form, map records, head-to-head, veto evidence, the
prior-series counts and the stats stay S/A only. Picks are still made only for S/A
matches. The simulator's Elo now follows the same rule (its page label is plain "Elo";
it still counts B-tier series in form, maps and the veto).

Evidence (2026-10-29, shipped engine, raw probability, every S/A series since 2026-02-01,
any best-of, no history filter; paired bootstrap 95% CI):

| Rows | n | no B-tier | stale (amendment 2) | every team |
|---|---|---|---|---|
| all | 870 | 0.6197 | 0.6162 | 0.6132 |
| A-tier | 232 | 0.6723 | 0.6613 | 0.6595 |
| a team with < 5 S/A series | 112 | 0.6079 | 0.6071 | 0.5972 |
| S-tier | 638 | 0.6006 | 0.5998 | 0.5963 |
| Stake Ranked | 61 | 0.7286 | 0.7042 | 0.7147 |

Every team minus stale, all rows: -0.0030 (CI -0.0080..+0.0017). On the pre-registered rows
of the earlier re-tests (BO3, both teams 5+ S/A series, 639) it tied stale (0.6178 vs
0.6174), missed L2 (second half 0.6357 vs 0.6336) and had the better favourite-view ECE
(0.0308 vs 0.0477). The owner chose it on the full-row result and the A-tier concern; it
was not pre-registered. Effect on the 2026-10-29 build: the top 10 is unchanged, the median
team moves 16 Elo, the most HEROIC +71 (32nd to 19th); S-tier fixtures move under half a
point, Stake Ranked fixtures up to 5.

The wall: `checks/context_wall.py` pins (0.25, "elo"). `evaluation/leakage_check.py`'s
canary uses any day a team plays both tiers (in mode "elo" every team's Elo moves).

## Amendment 4 (2026-11-09): restore the hard rated-plane wall (superseded by amendment 5)

This amendment was written and shipped on 2026-11-09 in commit 1adeabc; the owner later said it was not intended (amendment 5).

Amendments 2 and 3 are superseded. `backtest.LOWER_TIER_ELO_WEIGHT` returns to
zero: S/A series in `data/matches.json` are again the sole input to Elo, the
blend and every probability. B-tier and qualifier results remain available as
labelled context and for explicit research, but never move a production
rating or probability.

The earlier lower-tier experiments remain recorded above as history. Their
point estimates do not override the data-plane contract, and their strongest
claim was not a pre-registered promotion result. Existing ledger entries are
immutable historical records and are never recomputed or rewritten; newly
published calls use the corrected S/A-only state and naturally receive a new
input hash.

The free matchup simulator follows the same wall: it may display labelled
lower-tier form as context, but its computed Elo, form, maps, head-to-head and
probabilities use S/A history only. `checks/context_wall.py` pins the rated
weight to `(0.0, "elo")`, and the isolation test requires a lower-tier record
to leave every engine input and output byte-identical.

## Amendment 5 (2026-11-10, by the owner): B-tier back in Elo at 1/4

Amendment 4 is reversed; amendment 3's rule is in force again. The owner (Jack, 2026-11-10)
had not intended the 2026-11-09 change to weight zero.

Decision: `backtest.LOWER_TIER_ELO_WEIGHT = 0.25`, `LOWER_TIER_MODE = "elo"`. Every B-tier
and qualifier series in `data/matches_lower.json` moves both teams' Elo at a quarter of an
S/A step. Nothing else in the model reads B-tier: form, map records, head-to-head, veto
evidence, prior-series counts and the stats stay S/A only, and picks are made only for S/A
matches. The matchup simulator returns to amendment 1's all-tier history (B-tier at 0.25 in
Elo and fully in form, maps and veto, labelled as a simulation). `checks/context_wall.py`
pins (0.25, "elo"); the context store still never moves a number.

Why (measured in docs/research/rated-plane-correction-2026-11-09.md, same 703-match test
set): weight zero worsened raw log loss by 0.0032 (0.62513 to 0.62832), Brier by 0.0014 and
ECE10 by 0.0096, and flipped 47 of 703 winner directions. It also froze the Elo of teams
that now play mostly B-tier events at their last S/A result (Eternal Fire's case, the reason
for amendment 2).

Ledger entries recorded while the weight was zero (2026-11-09 to the next refresh after this
change ships) stay as recorded; open calls are superseded normally when their inputs change.
