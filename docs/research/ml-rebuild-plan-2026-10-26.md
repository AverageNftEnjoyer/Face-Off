# The machine-learning rebuild: plan (2026-10-26)

**Status: decided by Jack on 2026-10-26; run on 2026-10-27, every model study failed: see
[ml-program-2026-10-27.md](ml-program-2026-10-27.md), "Outcome".** This is the starting brief for
the next sessions. It records why the model is being rebuilt, what it is today, what Jack has
decided will change, what data exists, and how the new model will be trained, shipped and judged.

## 1. Why

- **Pre-match, Polymarket beats the model.** On 869 past S/A matches, the market's closing price had
  a log loss of 0.6015 against the model's 0.6243, a significant difference. When the two disagreed,
  outcomes landed on average where the market said, at every size of gap
  ([look-back](lookback-model-vs-polymarket-2026-10-26.md)).
- **Tweaking the formula has been tried and failed.** The 14 engine-overhaul candidates
  ([engine-overhaul](engine-overhaul-2026-10-14.md)) and top-tier sharpening
  ([top-tier-sharpening](top-tier-sharpening-2026-10-26.md)) could not beat Elo alone.
- **The market knows things the model never sees:** player form, roster news and stand-ins, map
  pools and vetoes, LAN or online, motivation. The fix is new information and a model that learns
  from it, not new arithmetic on the same inputs.
- **Jack's goal** is not a higher hit rate. It is to find where the market price is wrong (above all
  underdogs it undervalues) and to know when and at what price a gap is worth acting on.

## 2. What the model is today

| Part | What it does | Learned from data? |
|---|---|---|
| Elo (`model/backtest.py`) | Team ratings updated after every series; decay variants exist, all off | Rule-based |
| Factor blend (`model/predictor.py`) | Log-odds sum of skill, form, head-to-head, maps/veto, roster, stakes, weights in `CONFIG` | Hand-built structure; a few multipliers fitted (`evaluation/fit_weights.py`) |
| Veto engine (`model/veto.py`) | Exact probability distribution over legal map vetoes | Rule-based |
| Calibration (`model/calibration.py`) | Platt or isotonic map from raw to published probability | Yes (a standard ML step) |
| Testing | Walk-forward (`evaluation/walkforward.py`), champion/challenger, leakage checks | Sound; kept |

- **Almost all of the model's skill is Elo.** The full blend is barely ahead of Elo alone (0.6243
  against 0.6276 log loss).
- Player data, roster state and tenure are collected but **display-only**; tenure failed its
  held-out test.
- **The market price is not an input.**

## 3. Jack's decisions (2026-10-26, settled)

1. **A model that learns from data replaces the hand-built blend:** gradient-boosted trees (or a
   neural network if it earns its place), trained on many features. The odds and the algorithm can be
   redone entirely.
2. **Player-level features go into the prediction**, not only onto the site.
3. **The market price becomes a model input.**
4. **Machine-learning libraries are allowed** for training (section 6).

## 4. Data: what exists and what is missing

**Already in the repo**

| Data | File | Notes |
|---|---|---|
| S/A series results with maps | `data/matches.json` | 2,454 series since 2024-02; map order and map winners, no round scores |
| Lower-tier results | `data/matches_lower.json` | Context plane (ADR-001); the model reads it only for stale teams' Elo |
| Lineups per series | `data/lineups.json` | Five players per side, by date |
| Event lineups | `data/event_lineups.json` | Rebuilt each refresh |
| Roster moves | `data/roster_events.json`, `data/roster_overrides.json` | Human-confirmed, dated |
| VRS rankings | `data/vrs_snapshots.json` | Point-in-time via `model/vrs_ref.py` |
| Player ids | `data/hltv_players.json` | HLTV id + slug per player |
| Environment | context plane (ADR-002) | LAN / online / unknown |
| Prediction ledger | Neon `ledger_*` | Every call, with published and Elo probabilities |
| Polymarket prices | Neon `market_map`, `market_prices` (Sub-prompt C) | Recording from the next refresh; past prices fetchable from the CLOB history API |

**Missing, to collect**

- **Per-player performance** (rating, ADR, KAST, opening duels, per map). The biggest gap.
- **Round scores per map** (a 16-14 and a 13-2 carry very different information).
- **Map pick / ban order per series** (what was actually vetoed, not only maps played).
- **Stand-in flags at match time** as a clean feature (partly derivable from lineups).
- **Schedule and motivation:** days of rest, matches in the last week, stage (elimination,
  qualification spot, prize gap), travel.
- **Market history** for every past S/A series (pre-match and in-play), stored, not one-off scratch.

Each new source must be point-in-time (only what was known before the match) and pass
`evaluation/leakage_check.py`. The data-source permissions and the scale rules in `CLAUDE.md`
(shard what grows, nothing per-pair inline) still apply.

**A caution on size.** About 2,500 S/A series is small for hundreds of features. Map-level rows
(about 6,000 maps) and player-level rows help. Strong regularisation and walk-forward checks are
required, and the model must beat simple baselines, not just fit the past.

## 5. What gets built, in order

1. **In-play model first.** It is where the one significant gap is: after map 1 the map-1 winner is
   under-priced by about 5 points, and our own model under-rates it the same way because it treats
   maps as independent ([after map 1](after-map-1-2026-10-26.md)). Train on real map-by-map series
   to learn what winning map 1 says about the series, plus map pool and veto.
2. **Data collection** for the missing sources above, starting with per-player performance.
3. **Pre-match learned model** (gradient-boosted trees) on all features, the market price included,
   replacing the factor blend if it passes the bar in section 7.
4. **A market-error model:** predicts outcome minus market price directly, from market price, model
   view, tier, volume, odds band, form and the rest, to find where the market is wrong.
5. **Entry timing:** when and at what price a gap is worth taking, using the recorded order books
   (spread, depth, fees), e.g. the map-2 dip entry for the map-1 winner.

## 6. Libraries and where training runs

- **`requirements-ml.txt`** (new): scikit-learn, LightGBM, pandas and the like. Used only by
  training: a GitHub Actions workflow and local runs. **Vercel never installs it**, so the site
  build stays fast and within Vercel's size limits.
- **Training runs in GitHub Actions** (nightly or after a refresh) and writes a versioned model file
  (like `data/calibration.json`), kept in Neon with the other data files.
- **Prediction stays plain Python.** A boosted-tree model is a list of if/else splits, evaluated
  by a small reader in `model/`. The daily predictions and the site work without the ML libraries.
- When this starts, the "Stdlib only" line in `CLAUDE.md` changes to: plain Python for the site and
  the daily predictions; machine-learning libraries allowed in training.

## 7. How every model is judged

- **Walk-forward only:** trained on the past, scored on matches after its training cut-off.
- **Main score:** outcome minus market price on the side the model rates higher, after fees, split
  underdog / favourite, at the closing price (pre-match) or at the in-play entry price. Log loss
  against the market is reported beside it.
- **Pre-registered:** the rule and the threshold are written down before the test data is looked at.
- **Forward tests already running** (from 2026-10-26): the pre-match underdog gap
  ([look-back](lookback-model-vs-polymarket-2026-10-26.md)) and the map-1-winner gap
  ([after map 1](after-map-1-2026-10-26.md)). Proposed, awaiting Jack: map-2 dip rule B.
- **Leakage check** on every new feature. The champion/challenger machinery promotes a new model
  only on paired, out-of-sample evidence.
- **Product copy** keeps the wording rule: gaps in markets, do your own research; no betting
  language.

## 8. Open questions

- Source and permission for per-player stats and round scores (which site, its terms, rate limits).
- Polymarket data permission for stored history (not yet confirmed).
- Lower tiers: whether the new model should make B-tier calls (ADR-001 says no today).
- Recorder upgrade for in-play: 1-minute prices and book snapshots from the start to T+4h.
