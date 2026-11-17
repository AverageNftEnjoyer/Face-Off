# Stage 4 (Forward Features) preflight (2026-10-25): stopped at Phase 0

**Status: closed, nothing built.** Kept from the GitHub branch
`claude/stage4-forward-features-o28zz5` (commit `7d8fdbc`, a report only), closed 2026-10-26
without merging. The session that wrote it ran in the cloud with no Neon access, so it could not
read the data it needed; local sessions on Jack's machine can (`db/datasync.py pull`).

**What it means now:**
- Candidate A (player form) needs a new data source (no per-player stats are collected), the same
  wall as H3 in [engine-overhaul-2026-10-14.md](engine-overhaul-2026-10-14.md).
- Candidates B (roster continuity) and C (Elo vs VRS divergence) were blocked, not refuted: resume
  them from a session with Neon access (section 4), after Jack answers the two design questions in
  section 2 (zero-weight code paths without a promotion; parallel challengers, ADR-L7).
- Prior evidence against B: tenure and roster-reset rules already failed held-out tests
  (engine-overhaul H5).

The original report follows unchanged (paths and states as of 2026-10-25).

---


Date: 2026-10-25. Branch: `claude/stage4-forward-features-o28zz5` (the session's assigned
branch; the work order names `claude/stage4-forward-features`).

**Outcome: STOP.** Phase 0 hit two hard stops: §7.2/§7.3 could not be determined, and
Candidate A needs a new data source. Nothing was built. No candidate, registry entry, shadow
plumbing, feature code, test or ADR-L7 exists on this branch. This report is the only file it adds.

The root cause is that this session cannot reach Neon. Since 2026-10-22 every data file lives in
Neon and git holds none (`ARCHITECTURE.md` "Where the data lives", `docs/data-in-neon.md`, commit
`cda9a5d`). This session has no `DATABASE_URL` and no `psycopg` (`requirements.txt`), so
`data/` holds no working copy. The in-force champion pointer, calibration artifact, ledger
checkpoint, registry and every input the §7.7 audits need are unreadable here.

---

## 1. Phase 0 results

### 7.1 Stage 3 machinery: PRESENT

| Component | Where (read this session) |
|---|---|
| Variant config surface, registry, champion pointer | `model/champion.py` (`delta_problems`, `effective`, `load_registry`, `load_pointer`, `in_force`) |
| Admission, shadow runner, paired comparison, promotion controller, null commissioning | `ledger/ledger_cc.py` (`CONFIG["champion_challenger_enabled"] = True`, `NULL_TOL = 1e-12`, `commissioned`, `refresh_null`) |
| Contract fields (`entry_kind`, `SHADOW_SCHEMA`) | `ledger/ledger_contract.py` (per ADR-L6) |
| Wired into the daily refresh | `.github/workflows/daily-refresh.yml:210` (`ledger_cc.py shadow`), `:224` (`ledger_refit.py`), `:240` (`ledger_cc.py control && checks/ledger_verify.py`) |
| ADR | `docs/architecture/adr-l6-champion-challenger.md` |

ADR numbering matches the prompt: L1–L6 exist in `docs/architecture/` (L4 = Postgres store, L5 =
recalibration, L6 = champion/challenger). No `adr-l7` exists yet.

### 7.2 Champion config and calibration: CANNOT BE DETERMINED (STOP)

- **Champion config.** Champion version 0 is `predictor.CONFIG`, built in and needing no file
  (`model/champion.py:19`, `:125`). Any promotion would be recorded in `data/cc_champion.json`,
  which lives in Neon only and has never been in git. ADR-L6 §7 requires at least 14 days of shadow
  from activation, and Stage 3 shipped on 2026-10-22, so a promotion should not have happened yet.
  That is an inference from the rules, though, not a reading of the pointer. The config hash of
  the champion actually in force could not be confirmed.
- **Calibration in force.** The repo has resolved the symmetric-refit question.
  `docs/architecture/adr-l5-recalibration.md` ("Symmetry") records the owner's ruling (intercept
  fixed at 0). It also says the two-parameter fit (a = 0.875, b = −0.061) was never committed and
  that **version 1 = slope-only Platt, a = 0.8594, b = 0**. The last git copy of
  `data/calibration.json` (`git show cda9a5d^:data/calibration.json`, 2026-10-22) agrees:
  `in_force: 1`, platt `{a: 0.859416569608082, b: 0.0}`. The daily refit
  (`ledger/ledger_refit.py`) may have minted later versions in Neon since then. The version in
  force today could not be read.
- **Discrepancy with the prompt.** §5 calls the two-parameter fit (a = 0.8746, b = −0.0612)
  "the v1 fit". In the repo, v1 is the slope-only map, and the two-parameter map was never a
  version (ADR-L5). The prompt's own §7.2 allows for this outcome, so this is reported here and
  not treated as a separate stop.

### 7.3 Store state: AMBIGUOUS, CONTRADICTS PROMPT (STOP)

- The store abstraction is Postgres: `ledger/ledger_contract.py:69` has `LEDGER = "postgres"`,
  and the checkpoint is written by `ledger/ledger_store.py:219` `write_checkpoint`.
- **Contradiction.** The prompt (§3) says git keeps the daily checkpoint
  `data/ledger_checkpoint.json`. The repo stopped committing it at `cda9a5d` ("Data lives in Neon",
  2026-10-22). It is now published to Neon `data_files`
  (`.github/workflows/daily-refresh.yml:180`, `docs/data-in-neon.md`).
- The last git copy (`cda9a5d^`) shows `row_count 1758` and head
  `c84d1ba9b929e8a83dc79676fb2e398cd7bba68dec07b202e45aaaddf37f4494`, computed
  2026-10-22T16:27:01Z. That predates three daily refreshes, the Stage 3 shadow entries and live
  recording, so it is stale by construction. The current row count and head hash are unknown.

### 7.4 Working tree: CLEAN

`git status`: nothing to commit, on `claude/stage4-forward-features-o28zz5`. There were no other
sessions' changes. (The clone was shallow; it was unshallowed with `git fetch --unshallow` to
check the cited commits.)

Cited commits verified: `0417b79` "Prediction ledger (Stage 1)…" exists, and `c6a9835` is
"Merge pull request #14 … prediction-ledger-backfill", with #11–#13 at `865a2f3`, `990cbd8` and
`5d2d2b5`. The backfill branch has also been merged since then, via #16–#18 and #23 (HEAD
`6524aba`).

### 7.5 Wiring: DAILY ONLY

The recorder, the shadow runner, the refit and the controller run only in `daily-refresh.yml`.
`grep -i "ledger" .github/workflows/live-refresh.yml` finds nothing. Shadow recording follows the
same daily-only wiring. Nothing was changed.

### 7.6 Test baseline (this session, without a data pull)

`python -m unittest discover -s tests`: **Ran 178, failures 1, errors 7, skipped 8**
(162 passed). All 8 non-passing tests fail on a missing data file (`data/matches.json` or
`data/roster_overrides.json`), because there is no Neon working copy:
`test_context_plane.TestV1Isolation` (setUpClass),
`test_context_plane.TestV3Private.test_degraded_store_is_insufficient_everywhere`,
`test_data_gates.TestIdempotentBuild.test_rebuild_twice_byte_identical`,
`test_db_pipeline.TestPgsyncOffline.test_unset_url_changes_nothing`,
`test_db_pipeline.TestSourceSwitchOffline.test_default_path_is_the_json_path`,
`test_db_pipeline.TestSourceSwitchOffline.test_default_path_imports_no_db_module` (FAIL),
`test_map_provenance.RealData` (setUpClass),
`test_roster_overrides.CheckScript.test_committed_file_is_valid_list`. CI pulls from Neon before
running the suite (`.github/workflows/ci.yml:46`). This is therefore not a code-health baseline.
A valid baseline needs `db/datasync.py pull`.

### 7.7 Data-availability audit, per candidate

The coverage gates were not set and no outcome was examined, because the data needed to measure
any gate is unreachable. What the repo's code and docs show:

- **A, player-level form: STOPPED at audit (needs a new data source).**
  - The rated plane's map records hold only `{"map", "winner"}`
    (`collectors/collect_liquipedia.py:433`).
  - `data/SOURCES.md` states "Per-player statistics are not collected" (Notes section), and
    `insights/notes_summarize.py:433` lists "per-player statistics (ratings, ADR) are not in
    the data" as a data gap.
  - The only per-player numbers in the system are HLTV 30-day ratings reached through OpenAI web
    search. They live in `data/notes_facts.json` (`collectors/notes_fetch.py`), are display-only,
    are not per map, cover only teams with a fixture in the next 3 days, and come from HLTV.
  - Candidate A would therefore need either a new Liquipedia scoreboard collector (a new data
    source) or HLTV-derived data. Both are §14 hard stops. Its coverage is 0 for every `origin`.
- **B, roster continuity: NOT MEASURED (no data access).**
  - Likely inputs: `data/lineups.json` (`collectors/lineups.py`, Valve repository, per-series
    fives), `data/event_lineups.json` and `data/roster_events.json`.
  - Existing point-in-time logic: `insights/roster_state.py` (series and maps the exact five played
    together, display only) and `insights/tenure.py`.
  - Prior evidence to weigh: `ARCHITECTURE.md` (`insights/tenure.py` row) records that "tenure
    failed its held-out test, so it is not a model input".
  - This candidate needs no wall exception if it stays rated-plane-only.
- **C, Elo-vs-VRS divergence: NOT MEASURED (no data access).**
  - Inputs: `data/vrs_snapshots.json` (`collectors/vrs.py`, dated with published = first seen)
    through `model/vrs_ref.py` `snapshot_for(day)`, which returns only tables published before the
    day, so a point-in-time rule exists.
  - The current warning is `checks/vrs_divergence.py`. Related prior work:
    `research/elo_decay_ablation.py` (the VRS anchor candidate and the divergence thresholds).

## 2. Design questions for the owner

These came up during preflight. They were not acted on.

1. **Config surface.** ADR-L6 ("Consequences") says Stage 4 features need a config surface in
   `predictor.CONFIG` before they can be challengers. `champion.delta_problems` rejects any key
   that is not already a knob. Candidates B and C therefore need new predictor code paths and new
   `CONFIG` knobs, defaulting to zero effect so the champion stays byte-identical. The program
   invariant says "rated-plane model code is modified only through Stage 3 promotions". ADR-L7
   should say explicitly whether adding a zero-weight code path, without a promotion, is allowed.
2. **Parallel shadowing.** ADR-L6 §2 caps active challengers at one ("changes only by ADR"). The
   null control currently holds the slot (`ledger_cc.refresh_null`, amended 2026-10-24).
   Parallel shadowing needs ADR-L7 plus a `ledger_cc` change. Until then, candidates queue
   behind the null.

## 3. Readiness verdicts

| Candidate | Verdict | Reason |
|---|---|---|
| A, player form | STOPPED | Its inputs need a new data source or HLTV-derived data (§7.7). |
| B, roster continuity | STOPPED (blocked) | Preflight §7.2/§7.3 stop and no data access for its audit. Can be resumed. |
| C, divergence | STOPPED (blocked) | Preflight §7.2/§7.3 stop and no data access for its audit. Can be resumed. |

Admission mode: not applicable, because nothing was admitted.

## 4. To resume

Run a session that can read Neon: `DATABASE_URL` set in the environment and `psycopg[binary]`
installed (`requirements.txt`). Then:

1. Run `python db/datasync.py pull`.
2. Read `data/cc_champion.json`, `data/cc_registry.json`, `data/calibration.json` and
   `data/ledger_checkpoint.json`.
3. Re-run the suite to get a real baseline.
4. Do the B and C coverage audits.

The owner also needs to answer the questions in §2.

## Attestation

- Nothing beyond the Stage 4 Phase 0 preflight was done. No Stage 4 component was built.
- No published probability, front-end file, workflow, wiring or data store was changed. Nothing
  was merged or deployed.
- No candidate result exists: A is an audit by repo evidence, and B and C are unmeasured.
- Every number above comes from a repo path, a `git show` of a committed file, or the test run
  in this session.
