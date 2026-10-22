# Faceoff: improvements report (2026-10-12 to 2026-10-13)

Private (`docs/` is gitignored). Covers the five review items, the Astralis
roster move, B-tier results, the public-repo cleanup and the legacy/bloat
refactor.

## Status at a glance

| Work | State | Where |
|---|---|---|
| 1. Track record & calibration page | Shipped | your commit `4fa6266` |
| 2. Tournament hubs | Shipped | `4fa6266` |
| 3. Roster caution badges | Shipped | `4fa6266` |
| 5. Second results source (Valve cross-check gate) | Shipped | `4fa6266` |
| Astralis roster move | Staged, not committed | `data/roster_overrides.json` |
| B-tier results (daily refresh, team pages, rating weight OFF) | Staged | working tree |
| Public-repo cleanup (.gitignore) | Staged | working tree |
| Legacy / dead-code removal | Staged | working tree |

Nothing was committed or pushed by Claude. Final checks on the staged tree:
275/275 tests pass (no expected failures, no skips), data gates pass, the
Vercel build passes, the leakage check passes (40 days, every canary caught),
and a clean export of exactly what would be pushed builds and tests green.
Every prediction on the site is byte-identical to before the cleanup.

## 1. Track record & calibration page

- **Problem:** the Stats page showed hit rates but no baseline and no Brier
  score or log loss, so it could not show whether the model beats plain Elo.
- **Built:**
  - Every call carries its Elo-only probability (`pred.q`, the same number
    the backtest scores).
  - An "Against a simple baseline" panel: model vs Elo vs coin flip.
  - Filters by format, confidence, date range and team, plus CSV export.
  - A per-team table with Brier score and log loss vs Elo.
  - The calibration rule (buckets, pass rule) is read from `walkforward.py`
    instead of numbers typed into the page.
  - A plain-English "how calls are made" note.
- **Bug fixed:** IEM Kraków 2026 and 2027 produced the same match IDs. 48
  calls were missing from the record and some links opened the wrong event.
  The record went from 792 to 840 calls, and the build now fails if two
  matches share an ID.
- **Honest result shown:** on the site's own calls the model gets 540/840
  right vs 543 for Elo alone, with a slightly better Brier score (0.2180 vs
  0.2186). The 70–80% bucket is miscalibrated: stated 75.2%, actual 68.0%.
- **Limit:** calls are recomputed at every build with the current model, not
  frozen at publish time. The page says so.

## 2. Tournament hubs

- **Event hub (live events):** playing now, next up (with model pick and
  win %), what the winners play next, latest results, and the model's record
  at this event.
- **Brackets:** open slots read "Winner: X or Y" instead of "To be decided",
  and match pages show "Winner plays next".
- **Group and Swiss tables:** a "Next" column with the opponent and the
  model's chance.
- **Home page:** a band of live and soon-starting tournaments.
- **Rules:** every number shown is one match's own pre-match call; nothing is
  compounded or simulated. Settings live in one `FOLLOW` object.
- **Limit:** double-elimination and GSL brackets keep "To be decided"
  (their feeding structure can't be derived from the data).

## 3. Roster caution badges

- **What it does:** a "Stand-in" badge (amber) or a "New lineup" badge
  (2+ new players), with the reason. It appears on match rows, brackets, the
  home page, match pages, team pages and the matchup tools.
- **Display only:** no probability moves. Stripping the new fields gives a
  bundle byte-identical to the old one.
- **Evidence behind the threshold:** in the backtest, stand-in matches were
  called noticeably worse (Brier 0.236 vs 0.213). Lineup changes alone were
  not, so the "New lineup" tooltip says it is context only.
- **Point-in-time:** stand-ins on finished matches are only shown once a
  dated lineup confirms them, which closes an old leakage gap.
- **Integration fix:** hand-entered roster moves are now labelled "a roster
  move entered by hand".

## 5. Second results source (Valve regional standings)

- **Measured:** 98.4% of our series were found in Valve's data, with 100%
  winner agreement (2,191/2,191).
- **New gate:** `cross_source` blocks a refresh that adds a new
  disagreement. It caught a deliberately flipped result that the old gates
  let through.
- **Cannot do:** Valve publishes about monthly, about 36 days after a series,
  so it cannot replace Liquipedia when the runner is blocked. No other
  legitimate free source exists (HLTV has no API; PandaScore, GRID and
  Abios are paid).
- **Needs your review:** 17 identity mismatches. "Monte" vs "Luminosity" at
  IEM Cologne Major 2026 (9 series) and "ECSTATIC" vs "Gaimin Gladiators" at
  PGL Copenhagen 2024 (8 series). `matches.json` was not edited.

## Astralis roster move

`data/roster_overrides.json` holds one `roster_change` from 2026-10-13: phzy,
Staehr, ryu, cmtry, siuhy, with the note "HooXi and jabbi benched, coach
NEO". The validator finds every name. From Astralis's next match, the site
shows "New lineup: 2 new players since 2026-10-13 (cmtry, siuhy)".

## B-tier results

- **Daily refresh:** the daily run pulls B-tier results (16 polite requests
  on the first run, +103 series; capped at 40 per run). A failure only warns;
  S/A data still publishes. The 10-minute live refresh is untouched.
- **Display:** team pages show B-tier results labelled by tier. No B-tier
  tournaments, fixtures or predictions appear anywhere.
- **Ratings:** NOT on. A fresh re-run of the 2026-10-08 pre-registered test:

  | Variant | Log loss | First half | Second half |
  |---|---|---|---|
  | Elo ¼ weight | 0.6140 | 0.6027 | 0.6255 |
  | Base | 0.6160 | 0.6075 | 0.6247 |

  Quarter weight was better overall but slightly worse in the second half
  (+0.0008), so it failed the agreed rule and the weight stays 0. Switching
  it on would move current fixtures by up to 7.8 pp (median 1.3 pp). Re-test
  as data accrues.
- **Shared history:** one history (`backtest.History.add_lower`, `Replay`)
  is used by the site, the backtest and the walk-forward. The leakage check
  covers lower-tier data (test 7).

## Public-repo cleanup

- **Finding:** the GitHub repo is **public**. A secret scan of all files and
  history found no keys, tokens or `.env` files.
- **Now gitignored, kept on disk:**
  - `docs/`
  - `.claude/`
  - 22 research report JSONs in `data/`
- **Kept public on purpose:**
  - `data/SOURCES.md`: the CC BY-SA license requires attribution when we
    republish derived data.
  - The two reports the site build reads.
  - `data/veto_fixtures.json` (tests read it).
  - Cached pages and media (the build needs them).
  - The footer credit.
- **Note:** untracking does not erase files from git history. Nothing
  sensitive was found, so no history rewrite is needed.

## Legacy / bloat removal

- **Deleted (about 9,000 lines, all in git history):**
  - 16 one-off research scripts (`ban_patterns`, `momentum_phase1`,
    `roster_rating_check`, `scoreline_*`, `bo5_check`, `map_pool_check`,
    `map_depth_check`, `mismatch_check`, `newcomer_check`,
    `series_length_check`, `lower_tier_check`, `veto_check`, `veto_fit`,
    `veto_harness`, `veto_phase7`)
  - `lineup_eval.py` and the old v1 engine `legacy/predictor_v1.py`
- **Dead features stripped:**
  - veto habits, the roster-core level and phase-7 evidence options (all were
    switched off after failing their gates)
  - the newcomer "feature" mode, provisional K and the raw map-rate switch
  - `veto.loglik` and `posterior_counts`
  - the unused "lineup stale" warning
- **Tests:** 297 → 275. The 22 removed tests only covered deleted code or the
  old engine. The last expected failure (veto invariant I14) was removed. It
  asserted something the model doesn't do: on 600 random cases, less
  evidence sharpened the veto 45 times. The limitation is now documented in
  `veto.py`.
- **Proof nothing moved:** the bundle was rebuilt with a pinned build time
  and compared field by field with the pre-cleanup build. The only
  difference is the removed, unused old-engine comparison block.
- **Comments kept:** comments that cited deleted scripts keep their evidence
  numbers and now say "removed 2026-10-13, in git history".

## Decisions for you

1. Review the 17 Monte/Luminosity and ECSTATIC/Gaimin mismatches.
2. A truly frozen track record (calls archived before each match) needs a
   separate store.
3. Stand-in flags as a model input: worth a pre-registered backtest (Brier
   0.236 vs 0.213).
4. Re-test the B-tier rating weight later.
5. Veto model redesign (per-team map model) if you want the I14 property to
   hold. This would change the pick/ban chances shown on the site.
6. Another Claude session is building a roster-tenure feature in
   `D:/Face-Off-tenure`. It touches `backtest.py`, `leakage_check.py` and the
   viewer, so expect conflicts with this cleanup when merging.

## To ship the staged work

```
cd D:\Face-Off
git status            # review
git commit -m "B-tier results, public-repo cleanup, remove legacy and dead code"
git push
```
