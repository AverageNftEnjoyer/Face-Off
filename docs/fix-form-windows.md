# Fix #3: form windows that can't see a slump

Branch `fix/form-windows`, 2026-10-20. **Recommendation: ship the guardrails only.**
Neither new use of form beat the status quo held out; both stay in the code, off.

## 1. The failure

2026-10-20, 1win Private Club #2: The MongolZ 71.43% over BIG (2-0 predicted). On the
card: team strength -20.9 points toward The MongolZ, last 30 days -0.7, last five
+0.2. Nothing on the card said that The MongolZ had played one rated series in 30
days, after a 40-day gap, and had lost their two series before the gap as 71%
favourites (MIBR 1375, 5star 1347).

## 2. Root cause: how form30 / form5 are built today

Measured on our data at 2026-10-20 (`backtest.History.team_feats`, `predictor._compute`):

| Flaw | Today | MongolZ-BIG |
|---|---|---|
| Fixed calendar window | form30 = win rate over exactly 30 days | The MongolZ' window held one series (Alliance, a win, the new lineup's debut); the losses to MIBR and 5star 41-42 days earlier were invisible. |
| Minimum sample | Handled, but silently: form30 is shrunk by the harmonic series count (shrink 0.14 here), so the term all but vanishes (+0.034 logit) | Correctly discounted, but the card showed "-0.7" with no hint that it rested on one series. |
| Opponent adjustment | form30 subtracts the gap in MEAN opponent rating; form5 has none | Last five read 2-3 for both teams (40% vs 40%), although BIG's losses came to G2, Spirit, BetBoom (as 11-33% underdogs) and The MongolZ' to MIBR and 5star (as 71% favourites). |
| Recency within the window | None: a series yesterday weighs the same as one 29 days ago | The single in-window win (one day old) counted as fully as an old one would. |
| Inactivity | Not represented: a 40-day gap is just an empty window | Days since the last series and the gap before it were nowhere in the inputs or on the card. |
| Granularity | Series win/loss only (maps and rounds unused) | A 1-2 loss and a 0-2 loss count the same. |

Scored against what the Elo expected in each series, the last 90 days tell the story
the windows missed: The MongolZ **-1.6 wins** below expectation over 8 series, BIG
**-0.1** over 9.

## 3. The new representation (`backtest.History.form_evidence`)

For team t on day D, over its rated (S/A) series dated in [D - 90, D):

- residual per series: r_i = won_i - e_i, e_i = the Elo expectation before that series
- recency weight: w_i = 0.5 ^ (age_i / half_life), half_life 21-45 days
- **adjusted form**: adj = sum w_i r_i / (sum w_i + k), k = prior series (shrinks toward 0,
  i.e. toward "exactly what the base rating says")
- **evidence**: neff = sum w_i; also n30 (series in 30 days), the window residual
  sum r_i, the window's mean opponent Elo
- **inactivity, explicit**: days since the last series and the gap before it

Engine options (`model/predictor.py`, both off):

- **(a) `form_mode: "adjusted"`** replaces form_30d and form_last5 with one term,
  d = w_formadj x rel x cap((adj_a - adj_b) / 0.10), rel = ne / (ne + 2), ne the
  smaller side's neff, and **d = 0 when ne < 1.5** (about one fresh series moves
  nothing; `tests/test_form_windows.py`).
- **(b) `form_uncertainty`** never moves p: it widens the band by
  1 + 0.5 x thin-evidence + 0.25 x back-from-a-gap + 0.25 x form-disagrees, and the
  reliability tier follows the band.

## 4. Ablation (`evaluation/form_ablation.py`; writes `data/form_ablation_report.json`, gitignored, so every number is copied here)

Walk-forward over the same rows and 91-day blocks as `evaluation/walkforward.py`
(out-of-fold n = 1,284, 2024-11-02 to 2026-10-20). (a): per block, on earlier rows,
the half-life (21/30/45) x prior (1/2/4) setting and the weight w_formadj >= 0 are
fitted; every other weight stays as shipped (veto 0.0 untouched). (b): pre-registered
settings. The brief's baseline (n = 1,134, 0.6104 / 0.6163) is an older evaluation;
today's data gives the rows below.

| Model | Log loss | Brier | Back from a gap (n=280) | Fav. schedule weaker (n=109) | Fav. schedule stronger (n=484) |
|---|---|---|---|---|---|
| Elo only | **0.6162** | 0.2137 | 0.6402 | 0.6772 | 0.5769 |
| (c) status quo | 0.6180 | 0.2145 | 0.6354 | 0.6791 | 0.5772 |
| (a) adjusted form, directional | 0.6192 | 0.2151 | 0.6357 | 0.6775 | 0.5799 |
| (b) uncertainty only | 0.6180 (p unchanged) | 0.2145 | 0.6354 | 0.6791 | 0.5772 |

(Log loss per slice. "Back from a gap": either team's last series 30+ days back, or
within 7 days after a 30+ day gap. "Schedule": the favourite's mean 90-day opponent Elo
50+ below / above the underdog's.)

(a) vs status quo: +0.0012 log loss (CI -0.0005..+0.0029, not significant); vs Elo only
+0.0031 (CI -0.0030..+0.0089). The fitted weight fell block by block (0.23 -> 0.08):
the more data, the less the walk-forward trusted the term.

(b): the current 80% band already contains the actual favourite win rate in every
probability bin (coverage 100% on the rows it widens and elsewhere), so widening could
not improve coverage; it only made those bands wider (32 -> 42 points). Worse, the rows
it widened (771 of 1,284) were the MORE predictable ones (log loss 0.599 vs 0.647).

**Gates.** (a): beats Elo only? no. Brier <= 0.205? no (no model here reaches it,
the status quo included). Slices not worse? no (schedule-stronger 0.5799 vs 0.5772).
(b): better coverage on the widened rows? no. **Neither ships.**

## 5. Guardrails (shipped)

- **Match card**: under "What moves the number", per team: series in the last 30 days,
  days since the last series (and the gap before it when it was 30+ days), and wins
  above / below Elo expectation over the 90-day window; plus the flags in words.
- **Build flags** (`viewer/build_viewer.py`, printed by every site build; GitHub
  `::warning::` in Actions): every scheduled call where
  - **thin**: either team has fewer than 2 rated series in 30 days. Evidence: where one
    side had exactly one (a team just back, n = 142) favourites won **61%** when the
    model said **67%** (log loss 0.687 vs 0.618 overall); with none on either side
    (n = 130) the calls held (70% / 70%).
  - **disagree**: opponent-adjusted form favours the rating's underdog by >= 0.15 wins
    per series (18% of calls). Shown as context, not a warning: in those calls the
    rating's favourite won MORE often than stated (74% vs 70%, n = 230), so recent
    over-performance mostly regressed. At 0.05 it fired on 44% of calls with no signal.

**Regression case** (`tests/test_form_windows.py`, real data): for 2026-10-20 the card
shows The MongolZ with **1 series in 30 days, last series 1 day ago after a 40-day
gap, -1.6 wins vs Elo expectation over 8 series** (adjusted form negative), BIG with
4 series and -0.1 over 9; the thin-evidence flag fires for The MongolZ and the build
prints it.

## 6. Reproduce

```
python evaluation/form_ablation.py         # data/form_ablation_report.json (~30 min)
python evaluation/leakage_check.py         # form evidence is in every row's meta: tests 1-2 cover it
python -m unittest tests.test_form_windows
```
