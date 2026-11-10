# Docs index

Start with [HANDOFF.md](HANDOFF.md) (where things stand now), then `ARCHITECTURE.md` at the repo
root (the map of the code). Every doc is in one folder by topic; add new ones to the right folder
and list them here.

| Folder | What is in it |
|---|---|
| [`HANDOFF.md`](HANDOFF.md) | Current state, decisions, next steps: read first in a new session |
| [`live-edge/`](live-edge/) | Model vs Polymarket: the plan, one doc per finished sub-prompt, the live engine and the public Market tab, the Terms research |
| [`research/`](research/) | Experiments and their findings, including closed branches; one doc per study, dated |
| [`security/`](security/) | The 20-item security audit (2026-10-27): [README](security/README.md) has the status of each item and **the rules the user system must follow from day one**; one report per item |
| [`architecture/`](architecture/) | Decision records (ADRs) and design contracts: data planes, context plane, prediction ledger |
| [`database/`](database/) | Neon: where the data lives, the Postgres contracts, archived reports |
| [`pipeline/`](pipeline/) | The data pipeline: collectors, refresh order, lower-tier results |
| [`site/`](site/) | The site's data contracts: the bundle schema, matchup notes |
| [`fixes/`](fixes/) | Model and data fixes, one doc each, with their evidence |
| [`history/`](history/) | Older change log entries (newest are in `ARCHITECTURE.md`) |

## Every doc

**Live Edge** (`live-edge/`)
- [plan.md](live-edge/plan.md): the master plan, sub-prompts A to K
- [a-beta-gating.md](live-edge/a-beta-gating.md): A, beta keys and the `#beta` page (done, live)
- [b-market-mapping.md](live-edge/b-market-mapping.md): B, Polymarket markets mapped to Faceoff matches (done, merged)
- [plays-record.md](live-edge/plays-record.md): the graded plays record (Stats > Plays), its training rows and the rules learning-loop design
- [c-market-recording.md](live-edge/c-market-recording.md): C, every mapped market's books and closing window recorded in Neon (built, awaiting push)
- [d-engine.md](live-edge/d-engine.md): D/E, the always-on live engine on AWS Lightsail (design, request budget, Neon cost, deploy steps)
- [g-market-tab.md](live-edge/g-market-tab.md): G (amended 2026-11-02), the public Market tab on a matchup
- [terms-draft.md](live-edge/terms-draft.md): Terms / Privacy changes for the beta and the public Market tab, open questions for counsel

**Research** (`research/`)
- [ev-program-2026-11-04.md](research/ev-program-2026-11-04.md): the per-play EV ratings that ship in the engine, the alerts and the Market tab: results, the `dog_won_m1` case, the skeptic's fixes and every caveat; nothing proven
- [ml-rebuild-plan-2026-10-26.md](research/ml-rebuild-plan-2026-10-26.md): the machine-learning rebuild: Jack's decisions (2026-10-26, still standing); run 2026-10-27 and every model study failed, see ml-program-2026-10-27.md
- [ml-program-2026-10-27.md](research/ml-program-2026-10-27.md): the ML program's workstreams, order and acceptance (W1-W8), with Jack's 2026-10-27 answers
- [player-stat-sources-2026-10-27.md](research/player-stat-sources-2026-10-27.md): per-player CS2 stat sources compared (GRID, PandaScore, Abios, bo3.gg, demos and others), with terms, prices and citations and a ranked recommendation for Jack (W6; research only, nothing integrated)
- [props-series-maps-2026-11-09.md](research/props-series-maps-2026-11-09.md): series and map sub-markets (totals, handicaps, exact score, map winners) priced from the model and backtested; maps in a series are not independent (2-0s ~5 pts more common), the one amber case; team-strength markets red
- [props-rounds-2026-11-09.md](research/props-rounds-2026-11-09.md): round-level sub-markets per map (totals, round handicaps, OT, regulation 1x2, first half, winner & total, series rounds) from the empirical score distribution at the map chance; walk-forward on 3,975 S/A maps: totals are base rates, team tendencies add nothing, the first half is far less one-sided than the map (only green: the map underdog's half, at a price); real clash.gg prices unknown
- [props-round-data-sources-2026-11-09.md](research/props-round-data-sources-2026-11-09.md): round-by-round CS2 sources for pistol / round props (Liquipedia, PandaScore, GRID, ESL ProDB, bo3.gg, demos, Valve and others), with terms, a sample match and a modelling estimate; research only, two emails for Jack
- [props-stake-backtest-2026-11-10.md](research/props-stake-backtest-2026-11-10.md): series, map and round props backtested against Stake's real closing prices (OddsPapi history, 636 S/A fixtures, rounds only from 2026-10-09): Stake is as sharp as Pinnacle on winners and handicaps (model red); BO3 under 2.5 maps beats Stake in both periods (amber, +13% at a 6-pt gap, holdout CI includes zero); pistols untestable
- [engine-overhaul-2026-10-14.md](research/engine-overhaul-2026-10-14.md): 14 candidates tested against Elo-only; none passed (closed)
- [stage4-preflight-2026-10-25.md](research/stage4-preflight-2026-10-25.md): Stage 4 forward features, stopped at preflight (closed)
- [top-tier-sharpening-2026-10-26.md](research/top-tier-sharpening-2026-10-26.md): sharpening Elo for top-20 pairs, pre-registered; failed (closed)
- [lookback-model-vs-polymarket-2026-10-26.md](research/lookback-model-vs-polymarket-2026-10-26.md): 869 past S/A matches, model vs Polymarket's closing price; the market wins, the model adds nothing
- [after-map-1-2026-10-26.md](research/after-map-1-2026-10-26.md): 718 BO3s priced 5 min after map 1 against the model's conditional view; no underdog gap, but the map-1 winner is under-priced (~5 points); forward test (rule A) pre-registered 2026-10-26 and map-2 dip entry (rule B) pre-registered 2026-10-27, fixed by SHA-256; follow-ups: the 0-1 reverse sweep fails, a map-2 dip entry looks better per dollar (unproven)
- [inplay-model-2026-10-27.md](research/inplay-model-2026-10-27.md): in-play model (W7), P(series | map score) learned from real series against the independent-maps rule, pre-registered; failed (no state improves; map-1 winners +2.7 points over independent maps); market comparison pending W2
- [player-ratings-2026-10-27.md](research/player-ratings-2026-10-27.md): player ratings from results (W8), a plus-minus over the five who played, tested against team Elo, pre-registered; failed (players alone match Elo, blended into Elo −0.0027 log loss, not significant; roster changes too rare to judge)
- [model-overhaul-2026-10-27.md](research/model-overhaul-2026-10-27.md): the model overhaul (O2): learned pre-match models (elastic net, LightGBM, stack, market blend) on 146 point-in-time features, nested walk-forward against the shipped engine, Elo and the market close, backdated over every held-out match; pre-registered; failed (no candidate beats the engine or Elo; the market beats all; a model-market blend puts about zero weight on the model)
- [build-time-2026-10-27.md](research/build-time-2026-10-27.md): why the Vercel build took ~8 min (two fixed 200-step bisections in the predictor, ~70% wasted) and the fix (stop when a step changes nothing; bundle 82 s -> 38 s, simulator 82 s -> 34 s locally, every output byte-identical), with the savings left (prebuilt deploys from Actions first)
- [map-markets-and-lower-tiers-2026-10-26.md](research/map-markets-and-lower-tiers-2026-10-26.md): map 1 markets add ~79 S/A comparisons a month and the market wins there too; no lower-tier calls exist to compare (ADR-001)
- [rotobot-gap-plan-2026-11-09.md](research/rotobot-gap-plan-2026-11-09.md): the RotoBot research checked item by item against Faceoff: what exists, what is missing, the plan (P1 correlated maps in the published series scores, CLV in the ledger, publish the record; P2 a round-level simulator, sim cards, rating uncertainty, veto) and the owner's decisions
- [rotobot-model-research-2026-11-09.md](research/rotobot-model-research-2026-11-09.md): RotoBot (NFL sims) dissected and mapped to CS2: model vs de-vigged fair price, closed form plus a Monte Carlo cross-check that must agree, per-map Bayesian shrinkage, the veto, calibration and CLV; with the three calculators at their default inputs (converted from the owner's HTML)
- [rated-plane-correction-2026-11-09.md](research/rated-plane-correction-2026-11-09.md): impact and validation of restoring S/A-only Elo under ADR-001 amendment 4 (reversed 2026-11-10 by amendment 5: B-tier back at 1/4)
- [market-situational-mispricing-2026-11-02.md](research/market-situational-mispricing-2026-11-02.md): where Polymarket's CS2 closing price misses, by stage, finals / third place, team, price band, best-of, volume, tier and region (10,956 settled series, market-only, discovery / holdout split); stage, teams and best-of show nothing; favourites at 0.80-0.90 win ~3.4 points over price in both halves; own-volume slices are biased (upsets draw volume); forward tests S1 and S2 pre-registered 2026-11-02, fixed by SHA-256; region and Swiss records blocked pending Liquipedia / Neon

**Architecture** (`architecture/`)
- [adr-001-two-planes.md](architecture/adr-001-two-planes.md): two data planes and the wall
- [adr-002-environment.md](architecture/adr-002-environment.md): LAN / online / unknown, no inference
- [adr-003-api-versioning.md](architecture/adr-003-api-versioning.md): context API versioning
- [adr-l1-ledger-append-only.md](architecture/adr-l1-ledger-append-only.md): the ledger is append-only
- [adr-l2-state-hash.md](architecture/adr-l2-state-hash.md): state hash and purity audit
- [adr-l3-ledger-backfill.md](architecture/adr-l3-ledger-backfill.md): historical backfill, labelled by origin
- [adr-l4-ledger-store-postgres.md](architecture/adr-l4-ledger-store-postgres.md): the ledger lives in Postgres
- [adr-l5-recalibration.md](architecture/adr-l5-recalibration.md): rolling recalibration (Stage 2)
- [adr-l6-champion-challenger.md](architecture/adr-l6-champion-challenger.md): champion / challenger (Stage 3)
- [prediction-ledger.md](architecture/prediction-ledger.md): the ledger contract (Stage 1)
- [simulator.md](architecture/simulator.md): the match simulator (rotobot plan A2): one 10,000-run Monte Carlo of the published call, every market from one run, the closed-form cross-check, the C1 card numbers and the typical series; what replaced the removed BO3 challenger and why
- [context-plane-design.md](architecture/context-plane-design.md): context plane design
- [context-site-contract.md](architecture/context-site-contract.md): context data for the site
- [verification.md](architecture/verification.md): context plane verification (V1 to V4)

**Database** (`database/`)
- [data-in-neon.md](database/data-in-neon.md): every data file lives in Neon; pull / push
- [postgres-migration.md](database/postgres-migration.md): Postgres contracts
- [data-archive.md](database/data-archive.md): archived research reports in Neon

**Pipeline** (`pipeline/`)
- [pipeline.md](pipeline/pipeline.md): the data pipeline

**Site** (`site/`)
- [bundle-schema.md](site/bundle-schema.md): `data-bundle.json` schema (v2)
- [notes-contracts.md](site/notes-contracts.md): matchup notes contracts; [notes-tool-manifest.json](site/notes-tool-manifest.json)

**Fixes** (`fixes/`)
- [fix-elo-decay.md](fixes/fix-elo-decay.md): Elo decay / ranking inertia
- [fix-form-windows.md](fixes/fix-form-windows.md): form windows that miss a slump
- [fix-map-data-provenance.md](fixes/fix-map-data-provenance.md): map data provenance
- [fix-roster-freshness.md](fixes/fix-roster-freshness.md): roster staleness and continuity

**History** (`history/`)
- [changelog-archive.md](history/changelog-archive.md): change log, 2026-10-14 to 2026-10-19
