# The machine-learning program: workstreams and order (2026-10-27)

**Status: done 2026-10-27.** Every model study failed its pre-registered test (results below);
their code was removed and the write-ups kept. What shipped: the recorder fix (W3), the market
history backfill (W2) and rule B (W4). This is the plan of work for
[ml-rebuild-plan-2026-10-26.md](ml-rebuild-plan-2026-10-26.md) (the decisions, which stand
unchanged). That doc says *what* and *why*. This one says *who builds what, in what order, and how
each piece is accepted*. Each workstream is built by its own agent on the branch
`claude/ml-rebuild-plan-continue-npjj4l` and reported back before the next wave starts.

## Jack's answers (2026-10-27)

1. **Player stats: deferred.** Build on the data we already have first: round scores from the
   cached Liquipedia pages, lineups, rosters, market prices. A priced comparison of player-stat
   sources (GRID, PandaScore, bo3.gg and others) is written for Jack to choose from later. No HLTV.
2. **Market history: stored, internal only.** Past Polymarket prices are kept in Neon as training
   and research data. They never reach the site; only the beta endpoint could ever show a number.
   (Polymarket's data-use permission is still not confirmed: `docs/live-edge/terms-draft.md`.)
3. **Live Edge items: all three approved.** Pre-register map-2 dip rule B; upgrade the recorder
   (1-minute prices and in-play books to T+4 h); find and fix why the recorder has written no rows.
4. **Pushing:** commits on this branch, pushed at milestones. Nothing goes to `main`; Jack merges.

## What was found on 2026-10-27, before any build

- **Round scores already exist.** The cached Liquipedia pages (`data/raw/pages/`) carry, per map,
  each team's rounds by half and side (`t1t`, `t1ct`, `t2t`, `t2ct`, `t1firstside`) and overtime
  (`o1t1t`, ...): about 123,000 maps across both tiers. Nothing parses them today. That fills the
  plan's "round scores per map" gap with no new source (CC BY-SA, already fetched).
- **Vetoes mostly do not exist** in the pages (a few events have a veto table). Pick/ban order stays
  a gap.
- **Per-player stats are not on Liquipedia.** The pages hold HLTV match and map-stats ids only.
- **The market recorder has written nothing.** Migration 0006 was applied on 2026-10-27 03:03 UTC,
  but `market_map` holds 0 rows and `market_prices` none.

## Workstreams

### Wave 1 (parallel; no workstream depends on another)

| Id | Workstream | Delivers | Accepted when |
|---|---|---|---|
| W1 | **Round scores** | A collector that parses every rated (S/A) map's rounds by half, side and overtime from the cached pages, into a Neon table `map_rounds` (migration 0008) keyed like the `maps` table, written by `db/pgsync.py`; no data file, `matches.json` unchanged | Coverage reported (share of rated maps with rounds); every parsed map's winner agrees with `matches.json`; rounds consistent (a regulation winner has 13, overtime rules hold) |
| W2 | **Market history store** | A backfill of every past S/A series' Polymarket prices (series and map markets; pre-match window at 5 min, in-play at 1 min), written into the existing Neon tables `market_map` and `market_prices` (one store with the live recorder), run by a manual workflow | The look-back's numbers reproduce from the stored data (closing-price log loss 0.6015 on its 869 series, within rounding) |
| W3 | **Recorder: diagnose, fix, upgrade** | Why `market_map` / `market_prices` are empty, fixed; then 1-minute history and in-play book snapshots from the start to T+4 h | Root cause named with evidence (workflow logs, the code); fix checked by a dry run against live Polymarket; Neon growth re-estimated |
| W4 | **Rule B pre-registration** | Map-2 dip rule B written into `after-map-1-2026-10-26.md` as pre-registered today, before any post-2026-10-26 data is read; read by the same checks as rule A | Text fixed and hashed (as `top-tier-sharpening` did); no new data looked at |
| W5 | **ML foundation** | `requirements-ml.txt`; the `CLAUDE.md` stdlib line changed as the plan says; a plain-Python reader for boosted-tree models (`model/`) whose output matches LightGBM's own to 1e-9; a shared walk-forward evaluation harness (folds, log loss and "won minus price" against the market, paired bootstrap, pre-registration hashing) | Reader parity proven on a trained model; harness reproduces Elo-only's walk-forward log loss (0.6153 on 1,310 rows, `top-tier-sharpening`) |
| W6 | **Player-stat sources** | A priced comparison of player-stat sources (coverage, fields, terms, cost, history depth) | A recommendation Jack can decide on; nothing integrated |

### Wave 2 (needs W1, W2, W5)

| Id | Workstream | Delivers |
|---|---|---|
| W7 | **In-play model** | P(series win \| map score) learned from real map-by-map series: pre-match strength, the map just played (rounds margin, overtime, side), the maps still to come. Walk-forward against the independent-maps rule and against the market's post-map-1 price (W2). A pre-registered evaluation, then a plain-Python model file |

| W8 | **Player ratings from results** | Our own player data, no new source: a point-in-time rating per player learned from who played each series (Valve five-man lineups: 2,145 of 2,456 rated series; Liquipedia squad histories and stand-in flags for the rest) and how it went (map winners, W1's round margins), as a regularised plus-minus. Team strength = the five who actually play. Player facts (role, join date) from Liquipedia player pages. It measures a player's share of winning, not individual play: it is informative mainly across roster changes and stand-ins. Pre-registered walk-forward test against team Elo before it touches any prediction |

### Wave 3 (later sessions)

- **Pre-match learned model** (boosted trees, market price included) against the factor blend and
  the market, through champion / challenger.
- **Market-error model:** predicts outcome minus market price.
- **Entry timing** on the recorded books (W3).
- A training workflow in GitHub Actions once a model is worth retraining nightly.

## Rules every workstream follows

- **Data lives in Neon tables, not new JSON files.** Nothing new is added to `matches.json` or
  `data/`. The site does not change: series scores stay 2-1; rounds are a model input only.

- `CLAUDE.md` and `ARCHITECTURE.md` bind: module map and change log updated in the same change,
  scale rules (shard what grows), no tests added unless a check needs one, the site's page size
  unchanged (none of this is inlined).
- **Point in time.** Every feature uses only what was known before the moment it predicts. New
  features pass `evaluation/leakage_check.py` or a check of the same kind.
- **Pre-registered.** An evaluation's rule and bar are written down before its test data is read.
- **The wall (ADR-001) holds.** Model features come from the rated plane; the context store is
  never read.
- **Never from this sandbox:** `db/datasync.py push`, writes to production Neon, pushes to `main`.
  Data reaches Neon through the workflows.

## Outcome (2026-10-27)

| Id | Result | Kept? |
|---|---|---|
| W1 round scores | Parsed for 5,484 of 5,486 maps; added nothing to any model | Code removed |
| W2 market history | 884 of 891 2026 series; reproduces the look-back exactly | **Kept**: `edge/market_history.py`, `market-history.yml` |
| W3 recorder | Had never run; fixed, failures visible, 1-minute in-play prices | **Kept** |
| W4 rule B | Pre-registered in `after-map-1-2026-10-26.md` | **Kept** |
| W5 ML toolkit | Built and verified (reader matches LightGBM to 1e-16) | Code removed (nothing uses it) |
| W6 player-stat sources | `player-stat-sources-2026-10-27.md` | **Kept** (doc) |
| W7 in-play model | FAIL: no state beats independent maps | Code removed; doc kept |
| W8 player ratings | FAIL (closest: −0.0027, not significant) | Code removed; doc kept |
| O1 / O2 model overhaul | FAIL: no learned model beats the shipped engine or Elo; the market beats all | Code removed; doc kept |

**What it means.** On results-only data, Elo is as good as anything learned from it, and the market
knows more. The next gain needs new information (per-player stats), not a new algorithm. All removed
code is at commit `09b52d6` on `claude/ml-rebuild-plan-continue-npjj4l` if it is ever needed again.
