# Context plane: verification report (V1–V4)

Run on 2026-10-21 against real data through 2026-10-20, on `main`. The work
is uncommitted.

| Gate | Result | How |
|---|---|---|
| V1 isolation (ship blocker) | **PASS** | see below |
| V2 import boundary | **PASS** | `checks/context_wall.py` (static), `tests/test_context_plane.py` |
| V3 PRIVATE regression | **PASS** (to the contract boundary) | `tests/test_context_plane.py` |
| V4 suite green | **529 / 530 pass, 1 failure that predates this work** | `python -m unittest discover -s tests` |

## V1: isolation

The rated inputs were left as they are. Both context files were replaced by
mutated copies (`context_wall.mutate_series`, `mutate_store`):
- every winner and map winner flipped;
- 300 synthetic series added between rated teams over the last 120 days;
- every store lineup replaced with fake players;
- every environment rotated;
- 200 synthetic store records added.

The model output was then compared with the output on the real files.

- **End to end**: `python checks/context_wall.py --bundle` builds the full
  site data twice. It compared 12,733 model values in the bundle
  (probabilities, series and map probabilities, intervals, Elo, ratings,
  ranks, picks), and **0 changed**.
- **In the suite**: `TestV1Isolation.test_mutated_context_changes_no_model_number`
  covers all 2,426 rated rows' model inputs, the last 150 full predictions
  (`p_a_exact`, pick, series and map probabilities) and the final Elo table.
  All are bit-identical.
- **The harness can detect a leak**: `test_the_harness_sees_a_leak` turns the
  dormant `LOWER_TIER_ELO_WEIGHT` on (0.5) with the same mutation, and the
  golden set changes. A pass therefore means the wall held, not that the test
  was unable to see a difference.

## V2: import boundary

`context_wall.static_violations()` reports no violations on the repository.
It checks four things:
1. no `model/` or `evaluation/` module imports a `context/` module;
2. no module outside `context/` imports `context_api` unless it is in
   `SANCTIONED_CONSUMERS` (empty: shadow mode);
3. only the wall check imports `context_store` from outside `context/`, and no
   module outside `context/` names the store file in a string literal;
4. `backtest.LOWER_TIER_ELO_WEIGHT == 0`.

`test_a_planted_leak_is_caught` plants violations of rules 1-3 and requires
the checker to report all three.

The same static check runs on every ingestion. Its status is recorded in
`data/context_dq.json` (`isolation`), and a failure turns the DQ health to
`degraded`.

## V3: PRIVATE

- `roster_together("PRIVATE", "2026-10-21")` returns
  `{"status": "unknown", "matches": None, ...}` with the reason "no squad
  history". The counts are None, never 0.
- `team_context_profile("PRIVATE")` has `dq_flags = ["roster_unknown"]`, and
  `context_contract.insufficient_data()` returns `["roster_unknown"]`.
- A degraded API (no store) flags every team `context_unavailable`, which is
  also insufficient-data evidence.

There is no gate to propagate to yet: the data-sufficiency gate was scrapped
on 2026-10-21. V3 is therefore proven up to the contract boundary, the
insufficient-data evidence a gate would read. When a gate is built, its own
ship gate must show that it consumes this evidence.

## V4: suite

530 tests ran (the directive's baseline was 524, and this work adds 6). 529
passed and 16 were skipped.

The one failure is `test_map_provenance.RealData.test_fnatic_cache`. It
hard-codes Fnatic's live Cache record as `[3, 3]`, and the data refreshed on
2026-10-20 now gives `[4, 4]`. The test reads only `matches.json` through
`viewer/map_record.py`; neither file is touched by this work. It was already
failing before the context plane existed. It needs its expected value
updated, or the test made independent of the live data; that is a separate
fix.

The site was rebuilt after these changes: `build_bundle.py` and
`build_viewer.py` both ran cleanly.

## Departures from the directive

| Directive | What was done | Why |
|---|---|---|
| Branch `feat/context-plane` | Built on `main`, uncommitted | The project's standing rule: main only, no branches; the owner commits |
| Multi-agent, one component per agent | One agent, built in contract order: the contract was written first, then C2, C1, C4, C3, then the V harnesses against the contract | No cross-editing risk; the same order and the same contracts |
| Store = `matches_lower.json` | A separate `data/context_store.json`, derived from it | Rated code can already read `matches_lower.json` (the dormant path). The enriched store lives in a file no rated module names (ADR-001) |
| Removing context influence | The dormant Elo path is pinned at 0, not removed | §10: rated code untouched |
