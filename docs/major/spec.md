# CS2 Major section: spec (team reference)

Status: final v2, 2026-11-11 (spec agent). Event facts come from the Liquipedia pages
already in the collectors' cache (`data/raw/pages`, fetched 2026-11-11 14:17 UTC) and
Valve's public rulebook. Lines marked **(unverified)** need a second source, or the
in-game text, before they ship on the site. Sources are listed at the end.

## 1. The event

| | |
|---|---|
| Name | **PGL Major Singapore 2026**: the second Valve Major of 2026, after IEM Cologne Major 2026 |
| Organiser | PGL. The Major is Valve-sanctioned |
| Prize pool | $1,250,000 (champion $500,000) |
| Venue | Stages 1-3: studio, with no audience **(unverified, fan guide)**. Playoffs: Singapore Indoor Stadium, Kallang |
| Map pool | Ancient, Anubis, Cache, Dust II, Inferno, Mirage, Nuke |
| Rulebook | Valve, `ValveSoftware/counter-strike_rules_and_regs`, file `major-supplemental-rulebook.md` |
| Seeding | Valve Global Standings (VRS) of 2026-11-02 (`counter-strike_regional_standings`, `invitation/2026/standings_global_2026_11_02.md`) |
| Times | Listed in Singapore time (SGT, UTC+8). Stage 1 opens at 12:00 SGT on 24 Nov, which is 04:00 UTC on 24 Nov and **23:00 ET on 23 Nov**. That is why "the Major starts 2026-11-23" in US time. Store times in UTC and show them in the visitor's zone. Some outlets say 25 Nov; Liquipedia and the HLTV event page say 24 Nov. |

Liquipedia titles. The collectors already select all five (`data/raw/lp_titles_selected.txt`):

| Stage | Page title | Dates (SGT) | Teams |
|---|---|---|---|
| Main | `PGL/2026/Singapore` (display title "PGL Major Singapore 2026") | 24 Nov - 13 Dec | 32 |
| Stage 1 | `PGL/2026/Singapore/Stage 1` | 24-27 Nov | 16 |
| Stage 2 | `PGL/2026/Singapore/Stage 2` | 28 Nov - 1 Dec | 8 invited + 8 from Stage 1 |
| Stage 3 | `PGL/2026/Singapore/Stage 3` | 2-6 Dec | 8 invited + 8 from Stage 2 |
| (break) | | 7-9 Dec | |
| Playoffs | `PGL/2026/Singapore/Playoffs` | 10-13 Dec | 8 |

Teams by the stage they enter (Liquipedia, in VRS order within each stage):

- **Stage 3 invites (seeds 1-8):** MOUZ, Vitality, FURIA, Aurora, Spirit, BB Team, Falcons, Legacy.
- **Stage 2 invites (seeds 1-8):** FUT, Nemiga, G2, The One, NAVI, Astralis, The MongolZ, MIBR.
- **Stage 1 (seeds 1-16):** NiP, PARIVISION, HEROIC, FaZe, Liquid, Eternal Fire, 100 Thieves,
  9z, M80, DENDELE, Imperial, Wildcard, GOSH, FlyQuest, Chinggis Warriors, Lynn Vision.

Stage 1 round 1 pairs seed i with seed i+8. All are Bo1, on 24 Nov SGT, and **two matches
start in every slot**:

| SGT (UTC) | Match A | Match B |
|---|---|---|
| 12:00 (04:00) | HEROIC (3) v Imperial (11) | 9z (8) v Lynn Vision (16) |
| 13:00 (05:00) | NiP (1) v M80 (9) | 100 Thieves (7) v Chinggis Warriors (15) |
| 14:00 (06:00) | PARIVISION (2) v DENDELE (10) | Liquid (5) v GOSH (13) |
| 15:00 (07:00) | FaZe (4) v Wildcard (12) | Eternal Fire (6) v FlyQuest (14) |

> **Conflict to resolve (DATA agent):** the brief lists "Liquid - BC.Game", but the cached
> Liquipedia page (2026-11-11) has Liquid v **GOSH**, seed 13. That is either a late
> replacement or a rename, or the brief is stale. The site shows whatever Liquipedia shows
> after the next refresh. Check `data/team_aliases.json` if GOSH turns out to be a renamed
> BC.Game.

### "Two events at the same time"

In plain terms, **the Major plays two matches at once.** In Stages 1 and 2, every slot starts
two series in parallel: PGL's main stream carries one and a second PGL stream carries the
other. A Swiss day has up to 8 series, with two live at any moment. The page must show two
live matches side by side, not a single "now playing" card, and the simulator must accept
results arriving in any order within a round. No other S-tier event is in the cache for
24 Nov - 13 Dec. If the owner means a second tournament that overlaps the Major, see Q1.

### Format of every stage

| | Stage 1 | Stage 2 | Stage 3 | Playoffs |
|---|---|---|---|---|
| Teams | 16 | 16 | 16 | 8 |
| System | Swiss: 3 wins advance, 3 losses eliminate | same | same | single elimination |
| Bo1 | every match that is not an advancement or elimination match | same | none | none |
| Bo3 | advancement (2-x) and elimination (x-2) matches | same | **every match** | QF, SF |
| Bo5 | | | | Grand Final |
| Advance | top 8 to Stage 2 | top 8 to Stage 3 | top 8 to the Playoffs | |

How the formats fall in Stages 1 and 2:

- Rounds 1 and 2 are Bo1.
- In round 3, the 2-0 and 0-2 matches are Bo3 and the 1-1 matches are Bo1.
- Rounds 4 and 5 are all Bo3, because every match there is 2-x or x-2.

Each Swiss stage has 33 series (8+8+8+6+3). The whole Major has 3 x 33 + 7 = **106 series**,
the same count as each earlier Major in `data/matches.json`.

The rulebook and Liquipedia disagree in two places. The rulebook says "Bo3: all elimination
and advancement matches" and "all playoff matches are Bo3". Liquipedia says Stage 3 is
all Bo3 and the Grand Final is Bo5. Both are PGL's announced choices for this event. The
contract therefore carries a **rule table of Bo per (stage, round, record)**; neither the
simulator nor the page hard-codes the format.

### Seeding and Swiss pairing (Valve Major Supplemental Rulebook, "Format")

- **Initial seeds:** all 32 teams are ordered by global VRS.
  - Stage 1 uses those pre-event seeds 1-16.
  - In Stages 2 and 3, the 8 invited teams are seeds 1-8 in pre-event order. The 8
    qualifiers are seeds 9-16 in order of their **final seed in the previous stage**.
- **Round 1:** 1v9, 2v10, 3v11, 4v12, 5v13, 6v14, 7v15, 8v16.
- **Mid-stage seed:** before every round, the teams inside each record group are ranked
  again. The tie-break order is:
  1. current W-L in the stage;
  2. **Difficulty Score** (Buchholz): the sum of the current wins minus the sum of the
     current losses of every opponent the team has faced in this stage;
  3. initial seed in the stage.
- **Rounds 2 and 3:** in each record group, the highest seed plays the lowest-seeded team
  still available that it has not already played in this stage. Repeat down the group.
- **Rounds 4 and 5:** each group has 6 teams (2-1 and 1-2 in round 4, 2-2 in round 5). Use
  the first row of this table that has no rematch:

  | # | pairs | # | pairs | # | pairs |
  |---|---|---|---|---|---|
  | 1 | 1v6 2v5 3v4 | 6 | 1v4 2v5 3v6 | 11 | 1v4 2v3 5v6 |
  | 2 | 1v6 2v4 3v5 | 7 | 1v6 2v3 4v5 | 12 | 1v3 2v4 5v6 |
  | 3 | 1v5 2v6 3v4 | 8 | 1v5 2v3 4v6 | 13 | 1v2 3v6 4v5 |
  | 4 | 1v5 2v4 3v6 | 9 | 1v3 2v6 4v5 | 14 | 1v2 3v5 4v6 |
  | 5 | 1v4 2v6 3v5 | 10 | 1v3 2v5 4v6 | 15 | 1v2 3v4 5v6 |

  The rulebook does not say what happens when every row has a rematch. The simulator falls
  back to row 1 and counts how often that happens.
- **Rematches** are avoided "if possible", and only within a stage. Two teams that met in
  Stage 1 can meet again in Stage 2.
- **Final stage seed** orders the teams for the next stage and for the playoffs. It uses
  W-L, then Difficulty Score, then initial seed. Liquipedia calls these the `matchscore`
  and `buchholz` tiebreakers.
- **Veto:** the higher mid-stage seed chooses to be Team A or Team B.
  - Bo1: A bans 2 maps, B bans 3, A bans 1, then B picks the side on the last map.
  - Bo3: A bans, B bans, A picks map 1 (B picks the side), B picks map 2 (A picks the
    side), B bans, A bans. The map left over is map 3 (B picks the side).
  - **SIM agent:** `model/predictor.py` simulates the generic veto. Its Bo1 alternates
    single bans (A, B, A, B, A, B), and in its Bo3 the last two bans go A then B. At the
    Major the Bo1 order is A A B B B A and the Bo3 ends B then A. The match simulator should
    take the veto order from the rule table, but **must not change the existing site
    predictions** (CLAUDE.md "Serving changes never change values"). A Major-specific veto
    order is a model change, so it needs Q4.
- **Playoffs:** seeded by final Stage 3 seed. The QFs are 1v8 and 4v5 in one half and 2v7 and
  3v6 in the other. Single elimination: QF and SF are Bo3, the final is Bo5.

How the 16 teams finish a Swiss stage: 3-0 (2 teams), 3-1 (3), 3-2 (3), 2-3 (3), 1-3 (3),
0-3 (2).

## 2. Pick'Em (Valve, in game)

Valve has **not yet published** the Singapore Pick'Em rules (the fan guides say "as of
28 Oct"). The rules below are the format of Budapest 2025, which Cologne 2026 repeated.
They are **(unverified for Singapore)**. Confirm them in the in-game Major hub when it opens,
which is usually a few days before Stage 1.

- **Access:** Pick'Em counts toward the coin only with the Viewer Pass ($9.99 at Budapest).
  Activating the pass gives the Bronze coin. Without a pass, a player can still make picks,
  but they earn nothing.
- **Each Swiss stage** takes 10 picks, one team per slot:
  - **2 x "3-0":** the pick is correct only if the team finishes 3-0.
  - **6 x "advances":** the pick is correct only if the team finishes **3-1 or 3-2**. A
    team that goes 3-0 does not count in this slot.
  - **2 x "0-3":** the pick is correct only if the team finishes 0-3.
- **Playoffs:** 7 bracket picks (4 QF winners, 2 SF winners, the champion).
- **Challenges:** 11 in all, and each one completed is one point toward the coin:

  | # | Challenge |
  |---|---|
  | 1 | Activate the coin |
  | 2, 4, 6 | Submit all 10 picks for Stage 1, 2, 3 |
  | 3, 5, 7 | **5 or more correct** in Stage 1, 2, 3 |
  | 8 | Submit all 7 playoff picks |
  | 9 | 2 or more correct QF picks |
  | 10 | 1 or more correct SF pick |
  | 11 | the champion pick correct |

- **Coin levels (challenges completed):** Bronze 1, Silver 4, Gold 8, Diamond 11.
  - Diamond needs every "correct" challenge.
  - Gold needs all 4 submits, the activation and 3 of the 6 accuracy challenges.
  - One source (csdb.gg) gives other numbers (3 / 5 / 8 / 10). We treat the official text,
    once out, as the truth.
- **Lock:** each stage's picks lock at that stage's start, about an hour before its first
  match. Picks can be edited until then. Stage 2 and Stage 3 picks are made after the
  previous stage ends, so **each stage is optimised on its own**.

What follows for the product:

- In a Swiss stage, each accuracy challenge is a yes/no: did the set get 5 or more right?
  The target that matters is **P(>= 5 correct)**, not "the most likely record for each
  team".
- The coin chance chains stages: P(Gold) and P(Diamond) multiply over the stages and the
  bracket. They are estimates made before each stage, so the page shows them as "if you
  keep the suggested set at every stage".
- The scoring lives in the contract as **data** (`pickem_rules`: the slots, what counts as a
  hit, the thresholds, the coin levels). A rule change is then a data edit.

## 3. What other sites offer, and how Faceoff does better

| Site | What it offers |
|---|---|
| HLTV Swiss Simulator (since Austin 2025) | The visitor clicks winners through 5 rounds, with Buchholz pairing and the Bo1/Bo3 split. A what-if tool with no probabilities. |
| BLAST.tv Major simulator | Free click-through bracket ("make predictions without the pass") |
| majors.im | A click-through simulator, run many times to look for patterns |
| csdb.gg/pickems | A Pick'Em builder saved in the browser, a share link and "AI" strength tiers (Strong / Average / Weak by win rate). No probabilities and no optimiser. |
| Liquipedia | Qualification chances from 10,000 futures run through Valve's VRS model (before the event). No Pick'Em view. |
| Open source (claabs `cs-buchholz-simulator`, ndunnett `major-pickems-sim`) | Monte Carlo from head-to-head odds the user types in, with Valve seeding. A developer tool, not a product. |
| rdy.gg "supercomputer", dotesports, games.gg, win.gg, cs.money, skin-site blogs | Articles with per-team odds or "best picks" for the Diamond coin, written once before each stage |

Nobody combines a calibrated match model with an exact Pick'Em optimiser. Faceoff can,
because it already has the model:

1. **Win chances that know the format.** Bo1, Bo3 and Bo5 each come from the per-map model
   and the simulated veto (`model/predictor.py`), not from one team rating. The Bo1 rounds
   are where Swiss upsets happen, and most sites treat every match alike.
2. **The real veto.** The higher mid-stage seed picks A or B on the 7-map pool, and map pools
   decide Bo1s.
3. **Exact Valve pairing.** Difficulty Score re-seeding and the rematch table make the round 4
   and 5 opponents (the path) right. Some simulators pair at random.
4. **An optimiser built on the real scoring.** For each pick, the chance it hits. For the
   set: expected correct, and P(>= 5) computed **jointly**, because picks are correlated (the
   two 3-0 teams cannot both get there if they meet). Then the set that maximises each.
5. **Live.** The stage is simulated again after every result, so "chance to hit" moves as
   the stage plays out, and the two parallel matches are handled.
6. **The path, explained.** For each team: its likely opponents by round, its win chance at
   each step, and where its run most often ends.
7. **Round tendencies** (`model/round_tendencies.py`, `model/round_dist.py`) on the match
   card: close-map risk in Bo1s.
8. **Honesty.** Back-test the stage simulator on the five Majors already in
   `data/matches.json`: what P(>= 5) we would have given, and how many sets got 5+. Show
   that record on the page, the way the tournament pages' "Model record" tab does.

## 4. Product spec

### 4.1 The Major page (`#major`, or the existing `#e-<slug>` tournament page with Major tabs)

**Owner update, 2026-11-14: focused predictor and matchup decision dialog.**
The Swiss and playoff predictors occupy the centered main panel. Detailed
information appears only when a visitor explicitly opens a matchup; there is no
hover-driven information sidebar. Each complete matchup is one keyboard-accessible
target. Its dialog contains the two teams and explicit winner choices, the model
chance and uncertainty, format and status, stakes, Pick'Em impact, map evidence,
scoreline distribution, recent form, head-to-head, rosters and cautions. Details
remain accessible in the scrollable dialog rather than being hidden to fit the
bracket's height. BO5 shows all five selected maps with its own format's estimates.

Choosing a team saves through the existing browser-only bracket logic, repairs
dependent rounds and closes the dialog automatically. The user then opens the
next matchup. Choosing an already selected winner keeps it selected; reopening
allows a different choice. X or Escape dismisses without changing a pick; keyboard
focus returns to the matchup after it is redrawn. Played matches are read-only and
unknown opponents cannot be picked. Late lazy-data responses cannot reopen a
dismissed dialog or replace a newer matchup. Existing storage and data endpoints
remain the source of truth; this flow adds no account, server-side pick storage,
or new browser storage key.

**Match intelligence architecture, 2026-11-14.** Three composition studies were
compared before implementation:

| Direction | Composition | Assessment |
| --- | --- | --- |
| Trading Terminal | Shared evidence matrix, probability instrument and independent decision column; supporting evidence expands in place. | Selected: best for compact numerical comparison and repeated bracket decisions. |
| Editorial Match Report | Single typographic report, narrative lead and evidence appendices; restrained light surface. | Strong reading experience, but prose and whitespace slow repeated decisions and consume popup height. |
| Broadcast Intelligence Desk | Opposing team lanes around a central forecast and map runway; expandable team dossiers. | Immediate identities, but repeats team structures and spends more width on framing. |

The selected architecture uses a single matchup header with tournament, date,
format and status. Rank, Elo, last-five form and head-to-head align in a shared
comparison matrix. Native disclosures expose map intelligence (open initially),
series distribution, form and meetings, bracket/Pick'Em impact and lineups with
source context. Map estimates remain distinct from historical records and sample
sizes. The remaining veto pool expands separately, labeled hypothetical.

The forecast column stays visible while evidence scrolls. It contains the favored
team, both model probabilities, a probability-axis point and uncertainty interval,
and compact explicit team choices with saved state. On phones it becomes a compact
fixed region above the scrolling evidence, preserving access to the pick controls.
No analysis tabs, giant selection cards, decorative gradients or nested dashboard
panels are used. Disclosure state, evidence scroll and keyboard focus survive lazy
updates. Reduced-motion preferences suppress nonessential transitions.

- **Overview:**
  - the event card: dates, prize, map pool, a stage timeline with "now";
  - the stage in play and the next pair of parallel matches;
  - the champion chances of the top 8 teams;
  - a Pick'Em teaser: "your set's chance of 5+".
- **One tab per stage** (Stage 1, Stage 2, Stage 3, Playoffs). In a Swiss stage:
  - **Standings:** the record groups (3-0, 2-0, 2-1, 1-1, ...) with each team's Difficulty
    Score and seed, and for each team P(3-0), P(3-1 or 3-2), P(0-3) and P(advance).
  - **Rounds:** the usual Swiss diagram, one column per round, one card per match. A
    future round shows its most likely pairings, marked as projected.
  - **Match card:** opens the matchup decision dialog above. It shows the win chance,
    Bo, simulated veto and likely maps, score spread, start time and live state;
    the full match page remains available as a link from that dialog.
- **Live:** up to **two live cards at once** (map, score) from the existing live refresh.
  This page shows no market price. Prices stay on the Market tab, which gets them from the
  engine.
- **Playoffs:** the existing Bracket tab, plus each team's chance of reaching each round.

### 4.2 Pick'Em simulator

- The visitor fills the 10 slots of a stage, or the 7 bracket picks. Picks are kept in
  `localStorage` only (a per-viewer convenience); the new storage key needs a Privacy
  Policy update.
- **For each pick:** the probability it hits.
- **For the set:** expected correct (0-10), P(>= 5) and the 0-10 distribution.
- **Suggested sets:**
  - (a) the most expected correct;
  - (b) the highest P(>= 5).
  They can differ: (b) gives up an unlikely 0-3 for a safer advance pick. Show both, with
  the trade-off in one line.
- **Team path:** likely opponents by round, the win chance at each step, and where its run
  most often ends.
- **Coin outlook:** P(Silver / Gold / Diamond) if the visitor keeps the suggested sets.
  It is tentative before Stage 3 is seeded.
- **Data (SIM + DATA agents).** The Monte Carlo runs in the build (`model/swiss.py`):
  - The per-team marginals go in one small lazy file per stage.
  - To score a visitor's own set exactly, the page needs joint outcomes. Ship a fixed
    **sample of N simulated finishes per stage** (for example 5,000 x 16 records, packed
    3 bits per team, about 30 KB) and count hits on that sample in the browser. Never
    multiply marginals.
  - Growth: 4 files per Major (one per stage), each a fixed size. Lazy, hash-named, listed in
    the `DATA` index and with an immutable cache header, as in `pair_shards`. First paint
    makes no fetches.
  - The optimiser searches C(16,2) x C(14,2) x C(12,6) sets, about 10M, which is too many for
    the browser. Precompute (a) and (b) in the build with a greedy search plus local swaps
    on the sample, then refresh them after every round.

### 4.3 Free vs paid candidates (the owner decides)

| Free (proposed) | Paid candidate (RotoBot Pro-style) |
|---|---|
| Standings, rounds, match cards with win chances | Suggested set for the highest P(5+), with the trade-off explained |
| Per-team P(3-0) / P(advance) / P(0-3) | Live re-optimising after each round, before the lock |
| The visitor's own set: per-pick chances, expected correct, P(5+) | Coin outlook (P Gold / Diamond) across stages |
| One "most expected correct" set | Team path deep-dive (the veto against each likely opponent) |
| | Alerts: "your set's P(5+) moved" |

Gated parts are served only by `api/` behind `_beta.check`, `no-store`, and never in the page
or a lazy file (CLAUDE.md). That rule matters here: the suggested set is a pure function of
the public sample, so **the sample itself would leak a paid optimiser**. If (b) is paid, the
browser gets the marginals only, and the server scores sets.

### 4.4 Wording

- Valve's game terms are fine: "Pick'Em", "picks", "3-0 pick", "advance pick", "0-3 pick",
  "coin", "Diamond".
- Model output is research: "chance", "estimate", "most likely", "the set the model scores
  highest for 5+". Never "lock", "bet", "sure thing", "guaranteed Diamond", or a pick
  framed as a tip.
- Anything about markets uses the Market tab's words: "gaps in markets, do your own
  research", and the labels Green / Monitor / Pass only.
- The Terms of Service and the Privacy Policy cover the new feature and the storage key
  (FRONTEND agent, `viewer/template.html`).

## 5. Open questions for the owner

Each line gives the question, then the recommendation.

- **Q1** Does "two events at once" mean two parallel matches, or a second tournament that
  overlaps the Major? -> Build for parallel matches (confirmed in the schedule); a second
  event works through the existing tournament pages.
- **Q2** Should the Major be its own top-level tab or Major tabs on the tournament page? ->
  Its own tab (`#major`) during the event, falling back to the tournament page afterwards.
- **Q3** Which parts are free and which paid? -> Free: chances, the visitor's own set, the
  "most expected correct" set. Paid candidates: the P(5+) set, live re-optimising and the
  coin outlook. Ship everything free in the beta, and gate later.
- **Q4** Should the match model take the Major's Bo1 and Bo3 veto order (it differs from the
  generic one)? -> Yes for the Major simulator only, after a back-test on past Majors.
  Leave the published per-match predictions unchanged until the back-test passes.
- **Q5** Should Stage 2 and 3 invited teams be shown before Stage 1 ends (Stage 2 projected
  from Stage 1 simulations)? -> Yes, with "projected" marked. It costs one more lazy file.
- **Q6** Should the visitor's picks be saved anywhere but their own browser? -> No.
  localStorage only until accounts exist (the security "Before the user system ships" list).
- **Q7** Should the record of past Majors (back-tested P(5+) against actual hits) be shown?
  -> Yes. It is the honest pitch, and the data is already in `data/matches.json`.
- **Q8** Should Polymarket prices for Major matches appear on the Major page? -> No. Keep
  them on the Market tab, and link to it from the match card.
- **Q9** Should the Pick'Em rules be confirmed by hand when Valve publishes them, before
  Stage 1 locks? -> Yes. The owner checks the in-game hub around 22 Nov, and DATA edits
  `pickem_rules`.

## Sources

- Liquipedia `PGL/2026/Singapore` and the `/Stage 1`, `/Stage 2`, `/Stage 3` and `/Playoffs`
  pages (collector cache, fetched 2026-11-11).
- Valve, Major Supplemental Rulebook:
  https://github.com/ValveSoftware/counter-strike_rules_and_regs/blob/main/major-supplemental-rulebook.md
- Valve Global Standings 2026-11-02:
  https://github.com/ValveSoftware/counter-strike_regional_standings
- Budapest 2025 Pick'Em challenges and coin levels:
  https://www.esports.net/wiki/guides/starladder-budapest-major-pickems-diamond-coin/
- Cologne 2026 Pick'Em format, and that Singapore assumes no change:
  https://games.gg/news/cs2-major-pick-em-guide/
- Singapore guide (studio stages, parallel streams, Pick'Em not yet published), updated
  2026-11-02: https://www.globalgameguide.com/article/pgl-cs2-major-singapore-2026-guide
- csdb.gg Pick'Em tool: https://csdb.gg/pickems
- HLTV Swiss Simulator launch:
  https://community.skin.club/en/news/hltv-launches-swiss-simulator-ahead-of-blast-austin-major-2025
- Open-source simulators: github.com/claabs/cs-buchholz-simulator,
  github.com/ndunnett/major-pickems-sim
