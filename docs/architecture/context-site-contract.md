# Context data for the site: build contract (frozen 2026-10-22)

Goal: every team in our data (rated or unrated) has its full data available to the
site, refreshed daily, while B-tier data never reaches the algorithm. This delivery
is the DATA side only; the team-page layout is being redesigned by the owner and is
out of scope (no template.html changes).

## Rules (from the owner)

- Show everything, use nothing: S/A and B-tier results, maps, head-to-head and veto
  map records are all shown; Elo, probabilities, H2H in the pick and the veto
  simulation keep reading the rated plane only. `checks/context_wall.py` stays green.
- No C-tier, ever (`context_contract.TIERS` = S, A, B).
- Rating state, from the rated plane only (`data/matches.json`), as of a day D:
  - `unrated`: 0 rated (S/A) series before D. Elo is **null** (the page shows "N/A"),
    no rank.
  - `provisional`: 1-4 rated series (`backtest.MIN_HISTORY` = 5).
  - `rated`: 5 or more.
  A team becomes rated automatically the day its first S/A series is in
  `matches.json`: the state is recomputed from the data on every build, nothing is
  stored by hand.
  `elo` = the series Elo the site uses (`backtest.Replay(matches, []).until(D)`), `rank` =
  the site's rank (teams with an Elo and a series of any tier, rated or lower-tier,
  in the last 90 days, by Elo, 1..n; `events.ranked_teams`), null when not ranked.
  (Amended 2026-10-23: a rated series only, before.)
- The export day D is the site's day: the newest date in `data/matches.json` + 1
  (the rule `viewer/build_viewer.py` uses for `as_of`), so Elo and rank equal the
  site's; `--asof` overrides. (Amended 2026-10-22: at `date.today()` a same-day S/A
  series made the index disagree with the site.)
- Point-in-time: every number is as of the export day D (results dated < D); each
  result carries its date so the page can cut any list at a match date (no leakage
  on past match cards).

## Outputs (written by `python context/context_export.py OUT_DIR`, OUT_DIR = public/ or out/)

`OUT_DIR/ctx/index.json` (owner: W-A, `context/team_index.py`):

```
{"v": 1, "asof": "YYYY-MM-DD", "through": "YYYY-MM-DD",     # newest result in either plane
 "teams": [{"n": name, "s": slug, "st": "rated|provisional|unrated",
            "elo": int|null, "rk": int|null, "rs": rated series, "cs": context series,
            "lp": last played (any tier) | null, "logo": bool}]}   # every team, sorted by name
```

`OUT_DIR/ctx/teams/<slug>.json`, one per team in the index (owner: W-B, `context/context_export.py`):

```
{"v": 1, "n": name, "s": slug, "asof": D, "st": ..., "elo": ..., "rk": ...,
 "results": [{"d": date, "o": opponent, "w": 0|1, "sc": "2-1"|null, "ev": event, "pg": event_page,
              "t": "S|A|B", "p": "rated|context", "env": "lan|online|unknown",
              "m": [[map, 0|1], ...]}],                      # every series, newest first
 "maps": {map: {"rated": [played, won], "all": [played, won],
                "lan": [p, w], "online": [p, w], "unknown": [p, w]}},   # last 365 days
 "cov": {"90": coverage(), "365": coverage()},              # context_api.coverage
 "roster": roster_together(),                               # context_api, unknown = None counts
 "profile": team_context_profile()}                         # context_api
```

Head-to-head is derived by the page from either team's `results` (opponent = the other
team), so no pairwise file exists. Slugs: `events.slug(name)`; a collision gets
`-2`, `-3` in name order (reported).

## Ownership (no agent edits a file it does not own)

| Owner | Files | Delivers |
|---|---|---|
| W-A | `context/team_index.py` (new) | `build(api, rated, as_of) -> index dict` (above); rating state + Elo + rank; self-check: for the teams with a page in `viewer/data-bundle.json` (when present), elo, rank, rated series count and newest result equal the bundle's (amended 2026-10-21) |
| W-B | `context/context_export.py` (new), `context/context_ingest.py`, `context/context_api.py` | ingest **every** S/A/B lower-tier record (the tracked-pool filter goes; `pool` stays in the store as information); per-team files; `main(argv)` writes index (via `team_index.build`) + team files, prints counts and size; exits 1 when the self-check finds team data out of step with the bundle (amended 2026-10-21), else 0 |
| W-C | `checks/context_freshness.py` (new), `context/context_quality.py`, `.github/workflows/daily-refresh.yml`, `.github/workflows/ci.yml`, `vercel.json`, `.githooks/pre-push` | freshness check (newest context record older than 2 days, or store refreshed > 2 days ago, or DQ degraded -> loud fail + GitHub annotation; daily-refresh opens/updates an issue like the roster check); add `python context/context_export.py public` (or the build's out dir) after the page build everywhere the page is built |
| Lead (Claude) | `context/context_contract.py`, `ARCHITECTURE.md`, `docs/architecture/*`, `viewer/*` | contract, integration, gates (suite, V1 `--bundle`, site build) |
| Manager agent | read-only review + checks | review against this contract after integration |

Common rules for every agent: stdlib only; flat imports via the `paths` bootstrap; data
paths from `paths.DATA`; no git commit/push; no branches/worktrees; no new tests; do not
edit `ARCHITECTURE.md` (the lead does); do not touch `viewer/template.html`; run
`python checks/context_wall.py` and the relevant module before reporting.
