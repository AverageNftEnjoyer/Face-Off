# The plays record and the rules learning loop (2026-11-10)

Owner: Jack. Code: `ledger/plays_record.py` (the grader), `db/queries.py plays_inputs` (its one read),
`viewer/build_viewer.py plays_file` (the lazy files), template `liveCalls` (the Stats Calls log). Engine side:
`engine/live_alerts.py` / `engine/live_engine.py alert_pass` (one play per match, market and side).

## What is graded

- **A play** is one per (match, market, side). The first `edge_alerts` row is the entry (time, price after the fee);
  any later row on the same side (another situation, amber then green, an `upgrade:<situation>` note) is a note on
  that play. Results posts (`rule = 'result'`) are not plays. Plays logged by the paused 2026-11-03 rules (`model`,
  `B`) have no rating and count apart ("earlier rule", rules version `2026-11-03`).
- **Outcome**: the confirmed result only (owner, 2026-11-11): the market's settlement (the side's last `history` point
  at >= .98 or <= .02 after the start, else the last book bid at >= .98) AND our own series result (bundle events by
  `match_key`), the same winner. One source alone stays "open" (an in-play price at 99c is not a settlement; our data
  before the market settled is not either), a disagreement reads "check"; neither counts in any return. Results posts
  and their corrections (`rule` `result` / `correction`) are not plays.
- **Return per $1** at the entry price: win 1 / price - 1, loss -1. **Outcome minus price**: (1 or 0) - price.
- **CLV**, pre-match plays only: the side's last `history` price before the start minus the price paid after the fee.
- **Flags**: rating, pre-match / in play, favourite / underdog (the side's close under 50c), event, tier, rules version.
- **Every moment**: each `ev_moments` row graded at its ask plus the fee, by rating (all / quality / posted) and by
  situation, plus the estimator's Brier against the market mid on the same rows. Rows of one match are correlated.

## On the site

- **Stats > Calls** (2026-11-10): every settled play of the current rules (one with a rating) is a row of the call
  log, marked by a yellow bolt after its date (same columns as the pre-match calls: date, match, the backed side with
  its posted price and Green / Monitor rating, market, hit / miss). Filters > Type (All / Prior / Live) picks the rows;
  the headline numbers count the pre-match calls only. Template `liveCalls`, reading the month files when the tab opens.
- The full record (periods, splits, drawdown, every moment) is dev only: `python ledger/plays_record.py`. The Stats
  page's Plays tab was removed (owner, 2026-11-10).

## Where it runs (no Actions minutes)

In the Vercel site build, with the build's read-only login (the same path as `market_index`): one read of
`edge_alerts`, `ev_moments`, `market_map` and key-probed `market_prices` rows, then one
`plays/<v>/<YYYY>m<MM>.json` per month beside the page (content-hashed folder, immutable cache, `DATA.playix`
index, fetched when the Calls tab opens). The build runs after every refresh's deploy hook, so the record
follows the data with no new workflow step and no engine change. Without a database the log shows only the prior calls.

Public content: each play's posted price and, pre-match, its close; no book, depth, token or price series
(`checks/public_files.py` names this exception). Training rows are never published.

## Training data for the refit

`python ledger/plays_record.py --training PATH` writes JSONL (refused under `data/` or `public/`): one row per play
(`kind = play`) and per moment (`kind = moment`) with `rules_version`, situation, rung, focus, underdog, best-of,
mid / bid / ask / fee rate / spread / ask depth, baseline, pre-match close, the published chance and range, the
estimate and its range, the limits, rating, quality, posted, minutes from the start, phase, tier, event, price paid,
outcome, outcome minus price, return per $1 and CLV. Everything is rebuilt from Neon on demand (all inputs are kept
forever), so no training file needs storing.

## The learning loop (built 2026-11-10, owner-approved)

Code: `ledger/ev_refit.py`; `engine/live_ev.py` `rules_version` / `bar`; migration `0016_rules_version.sql`.

1. **Rules version.** `live_ev.rules_version(t)` = `<table_version>+<8 hex>` of every threshold that decides a rating
   or a post (z, min / max ask, fee rate, the amber +points bar, max spread, min depth). It rides in every rating
   (`rate_match`), and the engine logs it in `ev_moments.rules_version` and `edge_alerts.rules_version` once migration
   0016 exists (`queries._has_column`: the engine can be redeployed before or after the migration). Today:
   `2026-11-04.1+fb84f556`. Rows before it keep NULL and are read by their `table_version`.
2. **Schedule.** The daily refresh's evening run (`FACEOFF_LOWER_SWEEP=1`) calls `daily_refresh.refresh_ev_rules` ->
   `ev_refit.main([])`: a few seconds inside the existing job, Neon read-only, writes only `data/ev_rules_report.json`.
   No new workflow, no extra Actions minutes beyond those seconds. The migration rides the same workflow's existing
   "Apply database migrations" step: no extra minutes.
3. **Minimums.** Nothing is fitted until **300 settled moments from 40+ matches**: the report says
   `"not enough plays"` and nothing else happens. A situation's row is refitted only with **30 matches** in it; z and the
   amber bar move only with **60 settled plays**.
4. **Fit.** Per situation, the table's row is the prior (beta, covariance: all earlier evidence, never faded) and the
   new rows update it to the posterior mode of the engine's own logistic model (damped Newton, convergence checked;
   the new covariance is the inverse Hessian). Each match counts once per situation. Only rows after the table's
   `absorbed_through` and before the cut-off D are used, so nothing is counted twice. With 60+ plays, z (1.282 / 1.645 /
   1.96) and the bar (1 to 4 points) are picked on the same pre-D rows by outcome minus price per post.
5. **Walk-forward gate (as ADR-L6).** D = the start of the latest 30% of matches. On those held-out moments both
   versions decide what they would have posted (green, amber at the bar, quality passed, pre-match within 3 h, one play
   per match and side), paired by match. Accepted only if the mean outcome-minus-price difference per match has its
   90% interval above zero, the estimate's log loss is no worse, and posts are not cut by more than half.
6. **Registry and rollback.** An accepted candidate is applied by hand only (`python ledger/ev_refit.py --apply`), since
   the table ships with the engine: it writes `engine/ev_table.json` (with `absorbed_through` = D and `parent`) and
   `engine/ev_rules_registry.json` (every version with its full table, parent, fit window, counts and gate; the first
   apply also records the starting table). Then commit and run the engine deploy. `--rollback` restores the parent
   table and logs it. Every pass, accepted or not, is a line in the report's history (the last 100).
7. **Never** refit on `forward_reserved`, never tune on the rows that judge it, never fade history.

Verified on fixtures (scratch, not in the suite): 30 matches -> "not enough plays"; 120 matches with a fair market ->
fitted, gate rejected (no posts, no paired gain); 120 matches where the map-2 focus team truly wins more than its
price -> both rows refitted, thresholds moved, gate accepted (+19.1 points per match, 90% [+6.2, +32.0], log loss
0.6447 vs 0.6653); `--apply` then a re-run -> "no change" (no double counting); `--rollback` restored the starting table
byte for byte in content.
