# CS2 Major section: data contract (DATA agent)

Status: v1, 2026-11-11. Owner of this file: DATA (collectors/, `collectors/events.py`,
`viewer/major_data.py`, the Major parts of `viewer/build_viewer.py`). Read with
`docs/major/spec.md` (format, Swiss rules, Pick'Em rules) and `docs/major/tech.md` (INFRA).

Every number here is a pure function of the published data, computed at bundle time
(`viewer/build_bundle.py` -> `build_viewer.build_data` -> `major_data.build`), and moved out
of the page by `build_viewer.major_shards` at page time. **First paint makes zero fetches**:
the page inlines only the small index `DATA.major`; the stage files are fetched when the
visitor opens `#major` (or a stage tab).

## 1. Where the data comes from

| Step | Code | What |
|---|---|---|
| Liquipedia pages | `collectors/lpfetch.py` (cache, 2.5 s gap) via the daily / live refresh | `PGL/2026/Singapore` + `/Stage 1`, `/Stage 2`, `/Stage 3`, `/Playoffs` (already in `data/raw/lp_titles_selected.txt`) |
| Event parse | `collectors/events.py discover` | the event, its matches (ids `pgl-major-singapore-2026-<n>`), and since 2026-11-11 `e["stages"]` (one per stage subpage: seeds from `{{SwissStandings}}` / `{{SwissTableLeague}}`, tiebreakers, round count, the stage's own Format lines, its match ids), `e["major"]` (`publishertier=Major`), `e["streams"]` (`{{Streams}}` on the main page), per-match stream channels |
| Calls | `build_viewer.build_data` (unchanged) | each scheduled match's published call (`m["pred"]`), the event's pair grid (`epairs[slug]`, every participant pair, Bo3 `p` and Bo1 / Bo5 `pf`) as of the site's day |
| Major state | `viewer/major_data.py build` | per stage: records, Difficulty Score (Buchholz), status, the Bo rule table, the pair grid, the simulation (`model/swiss.py`, SIM agent) |
| Files | `build_viewer.major_shards` -> `lazy_files` | `major/<v>/<file>.json` + `DATA.major` |

Team names are Liquipedia team page names after the alias table (`TeamOpponent|gosh` ->
`BC.Game Esports`: Liquipedia's own `{{Team|gosh}}` template expands to BC.Game Esports in
the cache of 2026-11-10, so the brief's "Liquid v BC.Game" and the page's "Liquid v GOSH" are
the same team; a later rename on Liquipedia flows in with the next refresh).

## 2. The index in the page: `DATA.major`

```
DATA.major = {
  "v": "3f9c0a1b2c4d",            // 12-hex version: every file below lives under major/<v>/
  "e": [                          // one entry per Major in DATA.events (calendar year + 120 days ahead)
    {"s": "pgl-major-singapore-2026",   // event slug (DATA.events[i].slug)
     "k": [["stage-1", "live"], ["stage-2", "upcoming"], ["stage-3", "upcoming"], ["playoffs", "upcoming"]],
     "now": "stage-1",            // the stage in play (or next to play; the last one once finished)
     "a": {"BC.Game Esports": {"n": "GOSH", "lg": "img/<hash>.png", "c": "#ff6a00"}}}
                                  // optional: Major-only display aliases (major_data.DISPLAY_ALIASES):
                                  // shown name / logo / logo colour; every key stays the data's name
  ]
}
```

Growth: one entry per Major in the window (2 to 3), each about 150 bytes, plus ~100 bytes per
aliased team (a handful at most). Fixed per event.
The page shows an alias only in the #major section (`mjName`, `mjFull`, `mjLogo`, `mjColor` in
`viewer/web/js/major-data.js`); team pages, rankings, matches and every prediction keep the team's own name.
The page builds a URL only from this index: `major/${v}/${s}.event.json` and
`major/${v}/${s}.${k}.json`; it never guesses one.

## 3. The lazy files: `major/<v>/`

`<v>` is a hash of every file's content (`build_viewer.lazy_files`): older versions are
deleted at build, served `public, max-age=31536000, immutable` (`vercel.json` `/major/(.*)`),
allowed by `checks/public_files.py` (`major/[0-9a-f]{12}/[A-Za-z0-9._-]+\.json`), and link-
checked by `checks/page_smoke.py` (`major` in `_LAZY_DIRS`; a `stream` URL must be https on
`events.VOD_HOSTS`). A file over 500 KB fails the build.

Growth (per Major): one event file (~2 KB + the event simulation) and one file per stage (4),
each bounded by the stage's 16 teams and 33 series (Playoffs 7): ~15-25 KB before the
simulation sample, which SIM keeps at a fixed size (spec 4.2: ~30 KB). New Majors add files;
none grows with time or with the square of the team count beyond one stage's 16 x 16 grid.

### 3.1 `<event slug>.event.json`

```
{
  "v": 1,                                  // schema version of this contract
  "ev": "pgl-major-singapore-2026", "name": "PGL Major Singapore 2026",
  "as_of": "2026-11-12",                   // the site's day (DATA.as_of)
  "status": "upcoming" | "live" | "finished",
  "stages": [{"k": "stage-1", "name": "Stage 1", "kind": "swiss", "start": "2026-11-24",
              "end": "2026-11-27", "status": "upcoming", "teams": 16, "known": 16}, ...],
  "streams": [{"title": "Primary", "lang": "usuk",
               "twitch": "https://www.twitch.tv/PGL", "kick": "https://kick.com/PGL"}, ...],
  "pickem": { ...PICKEM_RULES, section 5... },
  "sim": null | { ...the event simulation, section 4... }
}
```

### 3.2 `<event slug>.<stage key>.json` (stage keys: `stage-1`, `stage-2`, `stage-3`, `playoffs`)

```
{
  "v": 1, "ev": "pgl-major-singapore-2026", "k": "stage-1", "name": "Stage 1",
  "kind": "swiss" | "bracket",
  "start": "2026-11-24", "end": "2026-11-27", "status": "upcoming" | "live" | "finished",
  "as_of": "2026-11-12",
  "fmt": [[1, "16 Team Swiss System: November 24th - 27th, 2026"], [2, "..."]],   // the stage page's Format lines
  "rules": {                               // swiss only
    "wins": 3, "losses": 3, "rounds": 5, "adv": 8,
    "tb": ["matchscore", "buchholz"],      // Liquipedia's tiebreakers, in order
    "bo": {"0-0": 1, "1-0": 1, "0-1": 1, "2-0": 3, "1-1": 1, "0-2": 3, "2-1": 3, "1-2": 3, "2-2": 3}
                                           // Bo by the record both teams carry INTO the match (spec: rule table,
                                           // read off Liquipedia's own match slots; Stage 3: every value 3)
  },
  "teams": [                               // seed order (1 first); a seed not yet decided has "n": null
    {"n": "Ninjas in Pyjamas", "seed": 1, "elo": 1471, "rank": 21,
     "series": 96,                         // rated S/A series in the history
     "nc": null,                           // newcomer: its prior S/A series when the model's newcomer rule applies, else null
     "rf": ["Stand-in: ..."],              // roster caution lines for this event (display only), omitted when none
     "w": 0, "l": 0, "bh": 0,              // stage record and Difficulty Score (sum of opponents' wins - losses, this stage)
     "st": "alive" | "adv" | "out",        // 3 wins / 3 losses
     "pos": 1,                             // current standing: W-L, then bh, then seed (spec "final stage seed")
     "next": "pgl-major-singapore-2026-12" | null}   // its next unfinished match with both teams known
  ],
  "rounds": [                              // swiss: r = 1..5; bracket: r = "Quarterfinal" | "Semifinal" | "Third-place match" | "Grand final"
    {"r": 1, "m": [
      {"id": "pgl-major-singapore-2026-1",   // DATA.events match id: opens the existing match page / matchup
       "pool": "0-0",                      // swiss: the record group (from Liquipedia's High / Mid / Low heading)
       "slot": 1,                          // bracket only: position in its round (R1M3 -> 3)
       "t1": "HEROIC", "t2": "Imperial Esports",   // null while TBD
       "bo": 1, "when": "2026-11-24T12:00:00+08:00", "day": "2026-11-24",   // ISO with offset; show in the visitor's zone
       "fin": false, "w1": 0, "w2": 0,     // maps won so far (live state as of the build)
       "maps": [["Mirage", 13, 9]],        // finished maps: map, t1 rounds, t2 rounds (null rounds: decided without a score)
       "win": null | 1 | 2,
       "p": 0.529,                         // the match's published chance that t1 wins AT ITS OWN Bo (Bo1 -> pred.pf[0],
                                           // Bo3 -> pred.p, Bo5 -> pred.pf[1]); absent without a call
       "b": [0.34, 0.75],                  // that chance's likely range
       "s": [0.31, 0.24, 0.23, 0.22],      // Bo3 only: 2-0, 2-1, 1-2, 0-2 (Bo5: 3-0 .. 0-3, six values)
       "stream": ["https://www.twitch.tv/PGL"]   // the match's own channels (https, VOD_HOSTS), omitted when none
      }]}
  ],
  "grid": {                                // every pair of the stage's known teams, as of the site's day
    "t": ["Ninjas in Pyjamas", ...],       // row / column order (known teams in seed order)
    "p1": [[null, 0.61, ...], ...],        // P(row beats column) in a Bo1   (4 decimals)
    "p3": [[null, 0.66, ...], ...],        // ... in a Bo3
    "p5": [[...]]                          // bracket stages only
  },
  "sim": null | { ...the stage simulation, section 4 (swiss.stage_file format)... }
}
```

The calls in `p` / `s` / `b` are the same numbers the match card shows (`DATA.events[].matches[].pred`);
the grid is the event's own pair grid (`DATA.epairs[slug]`, served in `pairs/<v>/e/<slug>/`).
Serving them here changes no value.

## 4. The simulation interface (SIM agent: `model/swiss.py`, `docs/major/simulation.md`)

`major_data.py` imports `swiss` (absent -> every `sim` is `null`, the page shows the standings
without chances) and calls it at bundle time through three adapters. It reads nothing inside
the results and stores them as they come. Finished stages and events get no simulation (their
records are final). A simulation that raises is reported in the build log (`::warning` on
Actions) and stored as `null`: it never fails the data refresh.

- **The chance function**, one for every call: `prob(a, b, bo) -> P(a beats b)` in a
  best-of-`bo` (1, 3, 5). It answers from the scheduled match's own published call when `a` and
  `b` have one at that Bo, otherwise from the event grid (`epairs[slug]`: Bo3 `p`, Bo1 `pf[0]`,
  Bo5 `pf[1]`), always reading the a|b entry of the alphabetically first team and mirroring it,
  so `prob(a, b) + prob(b, a) == 1`. A pair without a call gets 0.5 and the stage lists the team
  in `"unrated"` (none at Singapore: all 32 teams are rated).
- **Rules** (`major_data.sim_rules`): `{"wins", "losses", "bo": {"default": bo["1-1"],
  "decisive": bo["2-2"]}}` from the stage's Bo table (3.2), never per event in code.
- **State** (`major_data.sim_state`): `{"teams": seed order, "matches": [{"round", "t1", "t2",
  "bo", "winner"?}] (every match with both teams known; a winner once finished), "rules"}`.
- **Seeds**: each run's `seed` is a hash of its input, so identical data gives a byte-identical
  bundle.

| Stage object | Call | Stored as |
|---|---|---|
| Swiss stage, all 16 seeds known, not finished | `swiss.stage_file(swiss.simulate_stage(state, prob, seed=, rules=))` | the stage's `sim` (SIM's browser format: per-team record chances and P(advance), per-round opponents, Pick'Em suggestions, the joint sample) |
| Playoffs, once the last Swiss stage has 8 qualifiers | `swiss.simulate_playoffs(seeds, prob, seed=, results=)`; seeds = the qualifiers in final standing (W-L, Difficulty, seed), played QF / SF / final fixed | the playoffs file's `sim`: `{"n", "teams": [{team, seed, sf, final, win}], "codes": base64 of the 7-bit bracket codes (first SAMPLE_N runs)}` |
| The event, from its first seeded stage | `swiss.simulate_event(stages, prob, seed=)`: a seeded stage as `{"state", "rules"}`, a later stage with only its 8 invited teams as `{"invited", "rules"}` (the projected Stage 2 / 3, spec Q5) | the event file's `sim`: `{"n", "teams": {team: {s1, a1, s2, a2, s3, a3, sf, final, win}}}` |

Build cost: about 15 s for the Singapore stage + event simulations on one core (n as SIM sets it).

## 5. Pick'Em rules as data: `major_data.PICKEM_RULES`

The Budapest / Cologne format of spec section 2 (unverified for Singapore until Valve
publishes it, spec Q9; a change is an edit of this one constant):

```
{"verified": false, "source": "Budapest 2025 / Cologne 2026 format (spec 2)",
 "swiss": {"slots": [{"k": "30", "n": 2, "hit": ["3-0"]},
                     {"k": "adv", "n": 6, "hit": ["3-1", "3-2"]},
                     {"k": "03", "n": 2, "hit": ["0-3"]}],
           "challenge": 5},                    // "5 or more correct" per stage
 "playoffs": {"picks": {"Quarterfinal": 4, "Semifinal": 2, "Grand final": 1},
              "challenges": {"Quarterfinal": 2, "Semifinal": 1, "Grand final": 1}},
 "coin": {"Bronze": 1, "Silver": 4, "Gold": 8, "Diamond": 11}}
```

## 6. Fixtures (FRONTEND can build against these now)

- **Real, in the build today:** IEM Cologne Major 2026 (`intel-extreme-masters-cologne-major-2026`,
  finished June 2026, every stage with results) and PGL Major Singapore 2026 (upcoming, Stage 1
  seeded and paired, Stages 2 / 3 with their 8 invited seeds) are both in `DATA.major` of any
  local build (`python viewer/build_bundle.py viewer/data-bundle.json && python viewer/build_viewer.py out/index.html`).
- **Mid-stage snapshot:** `tests/fixtures/major/` holds files of the exact shape of 3.1 / 3.2,
  written by `python viewer/major_data.py --fixture tests/fixtures/major` from the bundle:
  - `cologne-finished.stage-1.json`, `cologne.event.json`: Cologne Stage 1 as it ended, and the event;
  - `cologne-live.stage-1.json`: the same stage cut after round 3 (round 4 paired with one Bo3
    a map in, round 5 TBD, records recomputed) with a simulation from that state on the stage grid;
  - `singapore.event.json`, `singapore.stage-1.json` (seeded, round 1 paired, simulated),
    `singapore.stage-2.json` / `.stage-3.json` (8 invited seeds, 8 TBD), `singapore.playoffs.json`.
  These are display fixtures only (no test reads them).

## 7. Live data during the Major

Results and pairings reach the page the same way ("two events at the same time" = the two parallel
matches of every slot, owner 2026-11-11: every match is tracked, nothing special per stream) as every tournament today: the live refresh
(`pipeline/daily_refresh.py --live`, `live-refresh.yml`) re-fetches running events' pages inside
the match watch windows (`events.watch_windows`), pushes the data, and the deploy hook rebuilds
the bundle and the page on Vercel, which rewrites `major/<v>/` (a new `<v>`, so no stale cache).
Each refresh therefore re-runs the simulation on the new results. Proposal for INFRA
(`docs/major/tech.md` decides; no schedule is added by DATA):

- The Major's Swiss days run 8 series in four 2-at-once slots (spec 1) from 04:00 UTC; a
  Liquipedia round's pairings appear on the page only after the previous round ends, so the
  value of a refresh is highest right after each slot ends.
- The watch windows already open 30 min before each scheduled match and stay open until it is
  finished, so the existing live cadence covers the Major without a new workflow. A TBD match of
  a later round has no time yet and so no window: the refresh that records a round's last result
  is the one that fetches the next round's pairings (same page).
- Cost: one live run fetches the five Major pages in one request (2.5 s gap) plus any other
  running event. INFRA measured that the `*/15` Actions schedule really runs 3 to 7 times a day
  and that a Major-days cron would cost ~1,900-3,700 Actions minutes; its plan (`docs/major/tech.md`
  1.4) runs the same live refresh on the Lightsail box (0 Actions minutes). Nothing in this
  contract depends on which runner fetches: any refresh that rebuilds the bundle rewrites the
  stage files. DATA adds no schedule.
- In-play (map score while a map is running) stays with the live engine and the Market tab; the
  stage files show only finished maps.

## 8. Open questions

- D1: YouTube channels on `{{Streams}}` are Liquipedia stream names, not URLs; only Twitch and
  Kick links are built (`https://www.twitch.tv/<name>`, `https://kick.com/<name>`). YouTube is
  left out until a verified URL rule exists.
- D2: Only Valve Majors (`publishertier=Major`) get a section. Every other Swiss event (IEM,
  BLAST) parses the same way; widening `major_data.majors()` is a one-line change if wanted.
- D3: The spec's 3 x 33 + 7 = 106 series: the Singapore page also lists a third-place match
  (107 in the parse). It is kept as Liquipedia shows it.
