# Fix: roster data staleness and roster continuity

## The failure

On 2026-10-20 the site picked The MongolZ over BIG at 71.43% (2-0) at 1win
Private Club Season 2. BIG won map 1 13-8. The match card's roster note said
MongolZ had two new players, DarkMeister and tikuak, "known through 9 Sep 2026".
Both had been benched on 2026-09-15; on 2026-10-05 MongolZ signed nin9 and
brought back cobrazera. The five that played had one series together. The note
was display-only, and nothing said its data was five weeks old.

## Root cause

The "new lineup" flag (`insights/roster_flags.py`) read the team's latest lineup
from `data/lineups.json`: Valve's per-roster pages, published monthly and listing
a series only weeks after it was played. That file ended on 2026-09-09 for
MongolZ, so the flag described the July-September five.

The correct data was already in the repo. The daily refresh re-reads every
Liquipedia team page with an upcoming match, and `data/event_lineups.json`
already held each team's dated squad history (joins, benchings, departures). But
only the tenure notes used it; the flag never did. And no check compared what the
card showed with what Liquipedia listed, so staleness was silent.

Three parser gaps in the squad history were also found and fixed:

- A bench spell inside a stint lives only in the join date's tooltip
  (`{{abbr|2025-12-31|Was inactive from 2026-07-12 to 2026-10-05}}`); it was
  dropped, so cobrazera counted as active while benched. Stints are now split
  around it.
- Entries with `role=Loan` / `Trial` were skipped as staff (10 of 65 site teams
  were missing a player). Only roles containing "coach" or staff squads are
  staff now (`events.is_coach`).
- `status=former` entries with no leave date were open-ended, so old 2019
  players looked active. They are now zero-length stints.
- `fetch_assets.active_roster` read a team's staff squad when it had no player
  squad (owners shown as players); staff squads are skipped.

## Architecture

```
Liquipedia team pages (re-read each daily refresh, lpfetch)
   │  lpfetch.VERIFIED: titles Liquipedia answered this run
   ├─► data/roster_status.json   last verified day per team (daily_refresh.record_roster_status)
   ├─► data/event_lineups.json   squads: dated stints;  pages: each event's lineups
   │        │
   │        ▼
   │   insights/roster_state.py     five on day D, last move, recent moves,
   │        │                    series / maps this exact five played before D
   │        ├─► roster_flags     "N new players since <date>; this five has played k series together"
   │        ├─► build_viewer     m.rs on every match → match card Roster panel
   │        └─► notes            notes inputs "roster_state", team sheet, AI pre-match brief
   └─► viewer/assets.json        roster the site shows

checks/roster_freshness.py  (daily workflow step + site build)
   reads roster_status, squads, cached team pages, assets, the cards' flags
```

Point-in-time: state for day D uses squad dates <= D and series dated < D (the
`event_lineups` rule; squad dates are historical facts). The leakage check
passes unchanged.

## Freshness SLA and alert

**Scope:** every team with an unfinished match in the next 14 days (the
refresh's look-ahead).

**SLA: team page verified with Liquipedia within 2 days.** The daily refresh
re-reads each page in scope every 6 hours, so 2 days means about eight refreshes
in a row failed to reach it. That is long enough that one throttled day does not
cause a red run, and short enough that a roster move is caught well before the
match. The MongolZ move came 15 days before their match. A mid-event stand-in
arrives through the tournament page, which the 15-minute live refresh re-reads.

The check **fails** on any of these:

| problem | meaning |
|---|---|
| unverified | page not answered by Liquipedia within 2 days (a move may be waiting upstream) |
| not ingested | squad history's five for today differs from the cached team page's active roster |
| site behind | the roster the site shows differs from the team page |
| card stale | a card's roster note comes from lineups that end before the last squad move (the 2026-10-20 failure) |

A team with no cached page is split three ways. If it was never looked up,
that's our gap: **fail**. If Liquipedia answered "missing" within the SLA, it's an
external absence: **warn**, and the match card shows "Roster unverified: no
Liquipedia team page". If it was reported missing but not re-checked within the
SLA: **fail**. (CI 2026-10-20 failed on "PRIVATE", 1win Private Club's undisclosed
team. Its team template links a page that does not exist; five lookups,
14–20 Oct, all answered "missing".)

It **warns** on these, without failing: Valve lineups lag the last squad move
(context only, since the card no longer uses them), and teams with no squad
history.

**How it's surfaced:**

- **Daily workflow:** the step "Check the roster data is current" runs after the
  commit, so results still publish. A failure turns the run red, opens or
  comments on a `data-pipeline` issue, and adds `::error::` annotations and a run
  summary.
- **Site build:** `build_viewer` prints the same report and puts failing teams in
  `data.rfresh`. Their match cards show a red "Roster data stale" line.

## Part B: roster state, display only

**What it holds**, per team per day: the active five, the last squad move with
the days since, recent moves in and out, series and maps this exact five has
played together, and series since the move whose lineup is unknown. Stand-ins
stay on the existing caution flags.

**Where it appears:**

- the Roster panel on every match page, with its as-of date;
- the bundle's `roster_state` on fixtures and results;
- the notes inputs and the team sheet (`roster.state`);
- the AI pre-match brief (`series_played_together_by_this_five`, `last_roster_move`).

**HARD LOCK.** No roster-derived term enters the win probability. A roster-tenure
weight already failed walk-forward validation here.

### Ablation spec for a future non-display mechanism (not built)

**Mechanism:** widen the uncertainty interval only, never the point estimate. For
a side whose five has played `k < K` series together, scale the interval
half-width by `1 + w·(K − k)/K`.

**Protocol:** the existing walk-forward, with the same folds, day-by-day
point-in-time features and n = 1,134. `K` and `w` are fitted on training folds
only; the candidate is compared on held-out folds against:

- the current blend, log loss 0.6163;
- Elo-only, log loss 0.6104.

**Pass criteria:** the point estimate is unchanged, so log loss and Brier are
identical by construction. The gate is interval calibration. The share of held-out
outcomes inside the 80% interval must move toward 80% overall, and inside the
new-lineup bucket (`k < K`) without hurting the settled bucket. Report coverage
per bucket with bootstrap CIs.

Ship only if new-lineup coverage improves with a CI excluding zero and overall
coverage does not get worse. Any variant that touches the point estimate must
beat Elo-only held-out log loss with Brier ≤ ~0.205. Until then: off.

## What the check would have said on 2026-10-19

Replaying 2026-10-19 with the old card logic (Valve lineups only), every page
verified:

```
ROSTER DATA STALE: 1 of 29 teams with an upcoming match
  FAIL The MongolZ: the match card's roster note comes from five-man lineups known
  through 2026-09-09, before the 2026-10-05 squad move: "2 new players in the last
  7 series: darkmeister, tikuak"
```

With the fix, the same day gives MongolZ "2 new players since 2026-10-05:
cobrazera, nin9; this five has not played a series together yet" (the one series
together was on 10-19 itself), and the check passes.

## Not verified

- **Liquipedia itself can be late.** If editors haven't recorded a move, nothing
  here can see it. Liquipedia is the sanctioned upstream; HLTV is not scraped.
- **The first verification record was made locally.** `roster_status.json` was
  first written on 2026-10-20 by re-reading the 29 in-scope pages (2 requests).
  Until then only cache dates existed, and an unchanged page's cache date does
  not move.
- **The workflow step has not run in GitHub Actions yet.** It ran locally, and
  the YAML parses.
