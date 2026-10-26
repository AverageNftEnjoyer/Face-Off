# Map data provenance

Branch `fix/map-data-provenance`, 2026-10-20. Display only: no model input or output changes.

## Problem
Map numbers counted only tracked S/A main events but read as a team's full record.
Fnatic's Cache showed "100% of 3"; Fnatic played Cache 16 times in that window.

## Sources
| Record | Source | Used by the model |
|---|---|---|
| Counted | `data/matches.json` (S/A main events) | Yes: the 90-day map records the veto uses |
| Reference | `data/matches_lower.json` (Liquipedia: B-tier, qualifiers, online cups) | No |

No HLTV. Reference = counted + Liquipedia lower tier. Where Liquipedia lacks a team's
games (1w Team's open qualifiers), the reference is lower than reality; nothing is
filled in.

## Isolation
- `viewer/map_record.py` builds `data.maplog` for the page; nothing in `model/` imports it.
- The model reads `matches_lower.json` only through `History.add_lower` (Elo at weight 0: off).
- Tests (`tests/test_map_provenance.py`): a reference-only map leaves every input, meta,
  Elo, map record and probability identical; counted records equal the model's own
  `maps_raw` on real matches; no `model/` file imports `map_record`.
- Point in time: the page computes a match's records from maps dated before its day (`pred.dy`).

## Labels (every map number)
| Where | Text |
|---|---|
| Counted | `13 maps (S/A events) · 9-4 · 69%` |
| Counted, under 5 maps | `3 maps (S/A events) · 3-0 · too few to rate` (no %) |
| Small slots (veto cards, strip, map pool) | `13 · 69%`, or `3 maps` under 5 |
| Reference | `All events (incl. qualifiers, online cups): 16 maps · 13-3 · ref only` (dimmed) |
| Coverage | `S/A events coverage: Fnatic 13% · Liquid 13%` |
| Low coverage | `Low coverage: Fnatic 9 of 69 maps · Liquid 7 of 54 maps are S/A events. Map rates are partial.` |
| Per map | `Tournaments` (expands: event · maps · W-L, reference rows marked `ref only`) |

Reference lines appear only when they add maps; complete teams (Vitality) show just the basis.

## Thresholds
| Setting | Value | Why |
|---|---|---|
| Low coverage | < 70% | LAN regulars sit at 96-100%; qualifier-heavy teams at 13-66%. 70% splits them, and below it 3 in 10 maps are unseen. |
| Minimum counted maps | 5 | Under 5 maps one map moves the rate by 20+ points. The team table still dims under 3 (existing). |
| Window | 90 days (veto, map pool), 180 days (team Map stats, Analytics) | The windows the site already uses. |

## Regression cases (as of 2026-10-21)
| Case | Before | After |
|---|---|---|
| Fnatic, Cache | `100.00% of 3 maps` | `3 maps (S/A events) · 3-0 · too few to rate` + `All events (...): 16 maps · 13-3 · ref only`; coverage 15%: low-coverage flag |
| 1w Team, Dust2 | `50.00% of 4 maps` | `4 maps (S/A events) · 2-2 · too few to rate` + `All events (...): 17 maps · 9-8 · ref only`; coverage 19%: low-coverage flag |
| B8, Mirage | `20.00% of 5 maps` | `5 maps (S/A events) · 1-4 · 20%` + `All events (...): 12 maps · 5-7 · ref only`; Tournaments lists PGL Bucharest + IEM Beijing qualifiers as ref only; coverage 43%: flag |
| Vitality | `70.00% of 10 maps` | `10 maps (S/A events) · 7-3 · 70%`; coverage 100%, no reference line, no flag |
