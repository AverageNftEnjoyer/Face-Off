# Fix #2: Elo decay / ranking inertia

Branch `fix/elo-decay`, 2026-10-20. **Recommendation: ship the monitoring only.**
No decay mechanism cleared the ship gate; all of them stay in the code, switched
off, so they can be re-tested as data grows.

## 1. The failure

2026-10-20, 1win Private Club #2: the site called The MongolZ over BIG at 71.43%
(2-0). The base-strength factor carried it: Elo 1493 (#13) vs 1372 (#28). On the
newest Valve Regional Standings (VRS) table published before the match (as of
2026-10-05, published 2026-10-05) BIG were world #25 with 1,482 points and The
MongolZ #49 with 1,318. Inside our own active pool of 48 teams that is VRS #24 for
BIG and #39 for The MongolZ: the model's favourite sat 15 places below the
underdog. (The figures quoted in the brief, #51 / 1,250 and #28 / 1,420, are close
to but not exactly Valve's 2026-10-05 table; the table in the repository is used
throughout.)

## 2. Root cause: why a results-only Elo keeps a stale rating

Measured on our data (`model/backtest.py`, replayed day by day):

| Date | The MongolZ Elo (rank) | BIG Elo (rank) | VRS MongolZ (newest table published before the date) | VRS BIG |
|---|---|---|---|---|
| 2025-09-01 | 1692 (#3) | 1355 (#28) | #4, 1805 | #34, 1169 |
| 2026-01-01 | 1587 (#7) | 1355 (inactive) | #6, 1758 | #45, 1282 |
| 2026-05-01 | 1616 (#6) | 1355 (inactive) | #8, 1747 | #18, 1526 |
| 2026-08-01 | 1527 (#11) | 1381 (#24) | #13, 1644 | #26, 1371 |
| 2026-10-20 | 1493 (#13) | 1372 (#28) | #49, 1318 | #25, 1482 |

Our Elo did follow The MongolZ down, from #3 to #13. It is not frozen at the
2025 peak; it moves too slowly, and BIG's rating is the stale one. Four mechanisms:

1. **K-factor memory.** A series moves Elo by K x (result - expected), K = 32 for
   a BO3. Near an even matchup that corrects 32 x ln(10)/400 x 0.25 = **4.6% of a
   rating error per series**, so halving an error takes about **15 series**. The
   MongolZ play 2-5 rated series a month, so an over-rating built at the peak
   decays over 3-7 months, longer with gaps.
2. **No time decay.** A rating changes only when the team plays. The MongolZ had
   a 40-day gap (2026-09-09 to 10-19) and six gaps of 34-52 days since 2024; over
   each, the rating is frozen however the rest of the scene moves.
3. **Unrated lower-tier play.** Only S/A-tier series move Elo
   (`LOWER_TIER_ELO_WEIGHT = 0`, kept off after its own test failed). BIG played
   **no rated series for 312 days** (2025-07-25 to 2026-06-02) while going 35-25 in
   lower-tier events and qualifiers: its Elo sat at 1355 the whole time, while its
   VRS points rose from 1,176 (2025-07-07 table) to 1,526 (2026-04-06).
4. **Peak opposition.** Wins over top teams during the peak were worth large
   steps (the opponents were rated highly), so the cushion is large and, by (1),
   slow to give back. VRS, by contrast, ages old results out by design (results
   older than about six months fade), so it reprices a team that stops winning
   big events even before it loses much.

## 3. Candidate mechanisms

All live in `model/backtest.py` as `ELO_DECAY` (all off). Each was judged on
principle before testing.

| Candidate | Rule | Failure modes, whipsaw risk |
|---|---|---|
| `inactivity` | After `inact_grace_days` without a rated series, `elo' = 1500 + (elo - 1500) x 0.5^((gap - grace) / half_life)`; read at prediction time, written back when the team plays again. | Pulls toward the mean, not toward the truth: an elite team back from a break is under-rated (whipsaw on its first series back); a weak team gets a free lift. In low-activity regions and tiers it mostly measures schedules, not strength. It barely moves a team rated near 1500 (The MongolZ at 1493). |
| `k_scale` | Every series moves Elo by K x k_scale. | Faster forgetting for everyone, so more noise for stable teams; BO1-heavy teams whipsaw most. |
| `return_k` | A team's first `return_k_series` series after a gap of at least `return_k_gap_days` move its own Elo by K x (1 + boost) (Glicko-style: uncertainty grows while idle). | Over-reacts to one upset on return; does nothing for a team that is never idle. |
| `vrs_anchor` | Prediction-time only, never written back: `elo + clamp(w x (Elo of the team holding the same VRS rank in our active pool - elo), +-cap)`, from the newest table published before the match. | Imports VRS's own biases (prize money, open-qualifier volume, region weighting); monthly tables lag a sudden roster change; a team missing from the table gets no correction. Bounded by `cap`, so it cannot overrule a large Elo gap. |
| `inact+return` | The two Elo-only mechanisms together. | Both of the above. |

## 4. VRS ingestion and use

- **Source**: `github.com/ValveSoftware/counter-strike_regional_standings`,
  `live/<year>/standings_global_<YYYY_MM_DD>.md` (47 global tables, 2024-08-06 to
  2026-10-05; monthly since 2025). The `invitation/` tables are a different list
  and are not read.
- **Storage**: `data/vrs_snapshots.json`, one record per table: `as_of`,
  `published`, and rows `[standing, points, Valve name, our team or null]`. Valve
  names map to ours through `valve_results.py`'s derived name index (never a hand
  list); an organisation's best-ranked row carries the team.
- **Publication date**: Valve sometimes commits a table days after its as-of date
  (2025_01_16 on 01-20, 2026_09_07 on 09-08). The backfill (`collectors/vrs.py
  --from-clone`) takes the date of the commit that first added the file; the daily
  refresh (`refresh_vrs`) records the day it first sees a new table, which is never
  earlier than Valve's commit.
- **Point in time**: `model/vrs_ref.snapshot_for(day)` returns only tables with
  `published < day`. A table used for a match it was published on or after is
  leakage: `evaluation/leakage_check.py` test 9 replaces every table published on
  or after D with a reversed one and requires every day-D feature to be
  bit-identical, with a canary (a lookup that accepts a same-day table must be
  caught).
- **Use**: monitoring (section 5) now. As a model input (`vrs_anchor`) only if a
  future ablation clears the gate (section 6); today it does not.

## 5. Divergence monitoring (shipped)

`checks/vrs_divergence.py`, run in the daily refresh after the bundle is built:
GitHub `::warning::` annotations and a table in the run summary; it never blocks
the data (`--strict` exits 1 on a matchup flag, for later). Thresholds and their
evidence (`data/elo_decay_report.json`, 1,367 evaluation series with a VRS table):

| Flag | Fires when | Why this threshold |
|---|---|---|
| matchup | a scheduled match's favourite sits >= **5** places below the underdog in the VRS pool ranking | Where the Elo favourite trailed by 5+ VRS pool places (n = 106) it won **44%**, while the engine said 58% and Elo 57%. At 0-4 places it won 57% (engine 60%), at < 0 places 69% (engine 69%). 5 is where the call stops being reliable. |
| rank | an active team's Elo rank and VRS pool rank differ by >= **15**, either rank inside the top 30 | Historical gap quantiles 50/90/95/99% = 3/9/13/19 places: 15 is about the 97th percentile, rare enough to read. |
| stale | Elo unchanged for >= **45** days while VRS points moved >= **150** | 45 days is about one and a half monthly tables; 150 points is roughly ten places mid-table. 30 days / 100 points flagged 11 teams on 2026-10-20 (noise); 45 / 150 flags 4. On 2026-05-01 it flags BIG (Elo unchanged for 279 days, VRS 1,176 -> 1,526). |

**Regression case** (`tests/test_vrs_divergence.py`, on the real data): for
2026-10-20 the check finds The MongolZ (model 71.43%) 15 VRS pool places below BIG
(world #49 vs #25, 1,318 vs 1,482 points) and raises the **matchup** flag; The
MongolZ also raise the **rank** flag (Elo #13, VRS pool #39, gap 26).

## 6. Validation

`evaluation/elo_decay_ablation.py`: walk-forward over the same rows and 91-day
blocks as `evaluation/walkforward.py` (eval rows = BO3 series with >= 5 prior
series on both sides; out-of-fold n = 1,282, 2024-11-02 to 2026-10-19). Every
candidate's grid value is chosen per block on earlier rows only. The engine runs
with the shipped blend weights frozen (w_base 0.7955, w_form30 0.1049, w_form5
0.0436, w_h2h 0.177, w_veto 0.0): only base strength changes.

The brief's baseline (n = 1,134, Elo-only 0.6104, blend 0.6163) is an older
evaluation quoted in `predictor.py`; on today's data the same rows give the
baselines below.

Stress slices (point in time): **gap30**, either team's last rated series 30+ days
earlier (n = 131); **vrs_collapse**, either team's VRS standing 20+ places worse
than its best in tables published in the prior 183 days (n = 117).

| Model (OOF) | Log loss | Brier | Acc. | gap30 LL | vrs_collapse LL |
|---|---|---|---|---|---|
| Current Elo only | **0.6159** | 0.2136 | 66.7% | 0.5834 | 0.5849 |
| Current engine | 0.6176 | 0.2144 | 66.4% | 0.5842 | 0.6030 |
| inactivity, engine | 0.6186 | 0.2148 | 66.1% | 0.5748 | 0.5996 |
| k_scale, engine | 0.6189 | 0.2148 | 65.7% | 0.5871 | 0.6080 |
| return_k, engine | 0.6206 | 0.2155 | 65.9% | 0.5901 | 0.6074 |
| vrs_anchor, engine | **0.6130** | 0.2123 | 66.4% | 0.5896 | 0.6008 |
| inact+return, engine | 0.6201 | 0.2154 | 66.2% | 0.5801 | 0.6072 |

Paired bootstrap against the current engine (log loss): inactivity +0.0009 (CI
-0.0035..+0.0053), k_scale +0.0012 (-0.0009..+0.0035), return_k **+0.0030
(+0.0005..+0.0055, significantly worse)**, vrs_anchor -0.0047 (-0.0122..+0.0025,
not significant), inact+return +0.0025 (-0.0022..+0.0073).

Elo-only versions: inactivity 0.6177, k_scale 0.6167, return_k 0.6164,
vrs_anchor 0.6120, inact+return 0.6182 (current 0.6159).

**Gate** (G1 engine LL < current Elo-only; G2 Brier <= 0.205; G3 neither stress
slice worse than the current engine):

| Candidate | G1 | G2 | G3 | Ship |
|---|---|---|---|---|
| inactivity | no | no | yes | no |
| k_scale | no | no | no | no |
| return_k | no | no | no | no |
| vrs_anchor | yes | no | no (gap30 0.5896 vs 0.5842) | no |
| inact+return | no | no | no | no |

Note on G2: no model here reaches Brier 0.205, the current ones included
(0.2136 / 0.2144). As written, the gate cannot pass on this data; the decision
below does not rest on it alone.

## 7. Recommendation

**Ship the monitoring (section 5); ship no model change.** The Elo-only
mechanisms (inactivity decay, larger K, return-K) make held-out calls worse,
return-K significantly so: the data says the current K is not too small, and
pulling idle teams to the mean hurts more than it helps. The one promising
candidate is the **VRS anchor** (-0.0047 log loss vs the current engine, better
on the VRS-collapse slice), but the gain is not significant, Brier misses the
gate and the gap-30 slice is slightly worse. Re-test it when another ~6 months of
tables and series exist (the ablation is one command), and consider a gate on
the paired confidence interval rather than an absolute Brier.

What else would address the root causes, outside this fix's scope: rating the
lower tier (cause 3), last tested 2026-10-13 and kept off by its own gate;
a per-team rating uncertainty shown on the page so a stale rating reads as one.

## 8. Reproduce

```
python collectors/vrs.py --from-clone <clone of Valve's repo with history>
python evaluation/elo_decay_ablation.py        # data/elo_decay_report.json
python evaluation/leakage_check.py --all       # test 9 covers the candidates + VRS
python checks/vrs_divergence.py                # on the current bundle
python -m unittest tests.test_elo_decay tests.test_vrs_divergence
```
