# Face-Off overhaul plan: from prediction widget to a full CS2 analytics hub

Branch: `feature/hltv-overhaul`. Written 2026-10-17.

## Why

HLTV is where CS2 fans go for everything around a match: the matches and results
lists, rankings, team and player pages, map stats and pick'em. Face-Off
already has things HLTV does not: a calibrated win probability, a simulated
veto, an honest track record, and plain-language notes. But a user who wants
anything around the prediction (who is ranked where, how a team plays a map,
who a player has played for, what happened yesterday) has to leave for HLTV.

The audit found a lot of data we already collect and never show:
- the 380-team Valve table;
- Elo history beyond 40 points;
- per-map round and side scores;
- five-player lineups for every series since 2024 (2145 series);
- the `results` list in the bundle (only used by a guard);
- `DATA.recent`;
- the walk-forward backtest.

Most of HLTV's non-player-stat features can be built from this data with no
new scraping.

## What we can and cannot match

| HLTV feature | Face-Off status | Data |
|---|---|---|
| Matches list (live / upcoming by day, star importance, filters) | **new `#matches`** | events, fixtures, VRS |
| Results list (by day, scores, upsets) | **new `#matches` → Results** | events, `RESULTS`, model calls |
| World ranking + Valve ranking, movement | **new `#rankings`** | Elo timeline, `vrs.json` |
| Team page: map stats, side win rates, streaks, rank history, lineup eras | **`#t-` overhaul** | events maps + sides, matches.json, lineups.json |
| Player page: team history, record, teammates, events | **new `#p-`** | lineups.json, event_lineups.json |
| Match page "Analytics": map-by-map comparison, recent form, H2H by map | **new matchup tab** | the above |
| Stats hub: map meta (CT/T, OT, closeness), leaderboards | **`#record` → Stats hub** | events maps |
| Pick'em | **new, on `#matches`** | local to the browser (no accounts) |
| Rating 2.0/3.0, ADR, KAST, KPR, per-round data, heatmaps | **not possible** | needs per-round player stats Liquipedia does not carry |
| News, forums, comments, fantasy | out of scope | needs accounts / editorial |

## What the HLTV research changed (2026-10-17)

The HLTV research read the match, analytics, matches, results, team, player,
ranking and event pages. Its most valuable finding: HLTV's own "Analytics" page
shows no win probability, only historical frequencies. Face-Off already has the
calibrated probability, so the gain is in putting the evidence next to it:
- **Analytics tab on every matchup:**
  - reasons for and against each team, generated from the data (form, rank, stand-ins, map edges);
  - a per-map table: win %, maps, round handicap (avg rounds conceded in wins / won in losses), CT/T;
  - historical scorelines (2-0 / 2-1 / 1-2 / 0-2, OT rate) next to the model's scorelines;
  - past matches (3 months) with opponent strength;
  - head-to-head by map.
- **Matches list:**
  - grouped by day, live pinned on top;
  - filters: tier, best-of, region, minimum importance;
  - "for you" (favourite teams).
- **Results list:** filters for tier, stage, best-of and map; model hit/miss on every row.
- **Spoiler-free mode:** hides scores until clicked (a setting, stored in the browser).
- **Team page:** rank history, peak rank, weeks in top 10, current streak, win rate by map.

## Architecture

### Backend: one new pure module, `viewer/stats_build.py`

It is pure and deterministic: inputs are `data/matches.json`, the events built in
`build_viewer.build_data()` (with per-map scores and sides), `data/lineups.json`,
`data/vrs.json` and the Elo timeline. It is called from `build_data()` and is
output as the optional additive key `DATA.stats` (bundle stays v2; schema
documented in `docs/bundle-schema.md`). It contains no model math: it only counts.

```
DATA.stats = {
  "v": 1, "as_of": "YYYY-MM-DD", "window_days": 180,
  "teams": { "<team>": {
      "rec":    {"all": [w, l], "d90": [w, l], "maps90": [w, l]},
      "streak": ["W" | "L", n],                 # current series streak
      "best":   n,                              # longest win streak in the window
      "sl":     {"20": n, "21": n, "12": n, "02": n},   # Bo3 scorelines in the window
      "ot":     [ot_maps, maps_with_round_data],      # window
      "peak":   [best_rank, date] | null,       # best weekly Elo rank among DATA.teams, last 365 days
      "top10w": n,                              # weekly samples ranked in the top 10
      "recent": [[date, opp, own_maps, opp_maps, opp_elo | null, event, bo], ...],  # <= 12, window, newest first
      "maps":   { "<map>": {"n", "w", "rn", "rd", "ct": [won, played], "t": [won, played],
                            "hw", "hl", "last"} },  # hw/hl: avg rounds conceded in wins / won in losses
      "elo":    [[date, elo], ...],             # <= 1 point / 7 days, last 365 days
      "eras":   [{"p": [ids], "from", "to", "n", "w"}]   # lineup eras, newest first, <= 6
  }},
  "players": { "<player key>": {               # key = lowercase handle (= DATA.players key, = lineups.json id)
      "teams": [{"team", "from", "to", "n", "w", "mw", "ml"}],  # newest first
      "n", "w", "ev",                           # series, wins, distinct events
      "mates": [[key, n], ...]                  # top 5 teammates by series together
  }},
  "maps":    { "<map>": {"n", "ct", "rounds", "ot", "close"} },
  "elo_rank": [[team, elo, rank_now, rank_30d_ago], ...],
  "vrs":     {"date", "global": [[rank, name, points]], "europe": [...], "americas": [...], "asia": [...]}
}
```

The size budget is under 1 MB added to the page. The page is about 13 MB and must stay
well under Vercel/browser comfort.

### Frontend: `viewer/template.html`

| Route | View | Owner |
|---|---|---|
| `#matches` | `viewMatches`: Live / Upcoming / Results, star importance, filters, pick'em | FE-A |
| `#rankings` | `viewRankings`: Face-Off Elo (movement, sparkline), Valve global + regions, "model vs Valve" disagreement | FE-B |
| `#p-<key>` | `viewPlayer`: profile, team history timeline, record, teammates | FE-B |
| `#t-<slug>` | `viewTeam` overhaul: stat tiles, map stats table with CT/T, Elo history chart, lineup eras, upcoming | FE-C |
| matchup tab `analytics` | map-by-map comparison, recent form vs ranked opponents, H2H by map | FE-C |
| `#record` | Stats hub: model record (existing) + Map meta + Leaderboards + Backtest | FE-D |

The nav becomes: Matchups · Matches · Tournaments · Rankings · Teams · Stats.

The scaffolding (nav links, `route()` branches, stub views and CSS/JS marker
comments) lands first, so the four frontend streams edit disjoint regions.

### Design rules (from Jack's feedback on the Tournaments redesign)

- Use the site's teal-green palette and `.ho-p` panel style. No glassy or blurred panels and no
  generic "Tailwind" cards. Status is plain uppercase coloured text, not pills.
- Show only what is useful, with logos large enough to read. Rows fit the window. No dead space.

## Delivery order

1. The plan and the `DATA.stats` contract (this doc).
2. Backend: `stats_build.py`, wiring, tests and schema doc.
3. Scaffolding: nav, routes, stubs, markers.
4. Four parallel frontend streams (FE-A to FE-D), merged into the branch.
5. Integration: full test suite, bundle and page build, page smoke check and a browser check of every route.
6. Push `feature/hltv-overhaul` for review (never main).

## Later (needs decisions or money)

- Player stats (rating, ADR): needs a per-round source (HLTV has no public API; a
  licensed feed such as GRID or PandaScore costs money).
- Real pick'em leaderboards across users: needs storage (Vercel KV) and identity.
- VRS history: start keeping one snapshot per release in `data/vrs_history/`.
- Actual (not simulated) vetoes: parse Liquipedia's veto boxes into `matches.json`.
