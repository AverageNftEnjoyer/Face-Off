# ADR-L6: Champion / challenger (Stage 3)

Status: accepted, 2026-10-22, by the owner, on branch `claude/stage3-champion-challenger`
(the Stage 3 directive). ADR-L1 to L5 stand. Code: `model/champion.py`
(the variant config surface, the registry and the champion pointer) and
`ledger/ledger_cc.py` (admission, the shadow runner, the paired comparison,
the promotion controller, the metrics section). Contract fields:
`ledger/ledger_contract.py` (`entry_kind`, `SHADOW_SCHEMA`).

## Pre-registration

Every threshold below was fixed in the Stage 3 directive **before any live
paired data existed**: no challenger had a single shadow entry when they were
written into the code. None may be tuned after seeing a paired result; a
change is a new ADR. **Backfill evidence can never promote.** The 2026
backfill (`published` / `reconstructed` origins, ADR-L3) is history: it may
seed hypotheses and test fixtures, and it never enters a paired set, a
promotion or a demotion.

## Decision

A proposed model change earns production only on forward, live, paired
evidence: it shadows the champion on the same matches from the same state
and is promoted, rejected or demoted by fixed rules. Promotion is a config
flip, never a code change or a deploy.

1. **Variant = config.** A challenger is a named delta over the knobs
   `predictor.CONFIG` already has: weights, scales, caps, shrinkage,
   uncertainty and veto parameters. Each knob keeps its type, and a dict knob
   keeps its keys. `map_pool` is not a knob: `predictor.MAPS` aliases its
   list object. Not deltas:
   - the feature builder's constants (`model/backtest.py`: Elo, form
     windows, the lower-tier weight), because they change the engine input
     and a challenger reads the champion's snapshot unchanged;
   - the calibration map, which Stage 2 owns;
   - new inputs or data sources, which are Stage 4's and will be admitted
     through this pipeline.
   A variant's identity is the sha256 of its full effective config (the
   champion's config at admission plus the delta). The registry keeps that
   full config forever.
2. **One active challenger (v1).** Admission is a registry act:
   `ledger/ledger_cc.py admit` writes `data/cc_registry.json`. The new
   variant is active if the slot is free, otherwise `queued`. The controller
   activates the oldest queued variant when the slot frees. This bound
   changes only by ADR.
3. **Lifecycle.** `queued → active (shadow) → promoted | rejected`. An
   auto-demoted champion is `retired`. A config hash ever rejected or
   demoted is banned: it is never re-admitted unchanged.
4. **Shadow recording.** In the daily refresh, after the recorder, for
   exactly the champion entries this build recorded (`source.build` = the
   bundle's `generated_at`) whose match has not started:
   - the active variant's raw probability, from that entry's state snapshot
     under the variant's config, mapped by the entry's calibration version;
   - written as a schema-4 entry: `entry_kind: shadow`, `variant`,
     `shadow_of`, model_version config `<variant_id>.<hash16>` (so its
     `model_key` is the variant id and config hash), `published_at` null,
     `scoreline` null;
   - with the same `state_hash` as the champion entry;
   - idempotent on (match_key, state_hash, model_key). A changed state
     supersedes the variant's own open shadow entry, never a champion
     entry.
   At Stage 3 adoption champion entries were unchanged at schema 3. The later
   2026-11-09 map-call extension uses schema 5 for new live champions only;
   shadows remain schema 4 and series-only.
5. **Isolation**, explicit in code. Shadow entries are:
   - never in force for the recorder or the publish guard (`ledger_store.in_force`, `ledger_record`);
   - never in the calibration refit's fit set (`ledger_refit.reduce`);
   - never in the headline metrics (`ledger_metrics.report`);
   - never audited (`ledger_audit`): another model on the same state is expected to differ.
   The scorer closes them like any entry. They appear in the metrics' `champion_challenger` section.
6. **Paired set.**
   - One entry per model per match: the latest non-superseded entry
     recorded before the scheduled start (the match day's 00:00 UTC when it
     has none). Live origin only.
   - Paired = both reduced entries scored, with the champion's entry made
     under the config in force.
   - Values are the stored calibrated probabilities. Raw against raw is
     reported as sensitivity.
   - A variant earns credit only for matches it shadowed.
7. **Promotion.** Eligible at paired n ≥ 60 and ≥ 14 days since activation.
   Activation is when shadowing begins: the admission itself when the slot
   was free, otherwise the controller's activation of a queued variant.
   Once eligible, the rule is evaluated every refresh until a decision.
   **PROMOTE** iff all three hold:
   - the mean paired ΔLL (challenger − champion) ≤ −0.005;
   - the 95% CI, mean ± 1.96·SE with SE from the sample sd, lies entirely below 0;
   - the mean ΔBrier ≤ 0.
   If any of them fails, the variant is **REJECTED**: it retires and its hash is banned.
8. **Promotion act.** The controller appends a version to
   `data/cc_champion.json` pointing at the variant and appends an immutable
   record to `data/cc_decisions.json`. The record holds:
   - the old and new champion (variant id and hash);
   - n, the mean ΔLL, the CI, ΔBrier;
   - each condition's outcome, the eligibility and the raw sensitivity;
   - the paired matches and the timestamp.
   There are no code edits, deploys or workflow changes. The next build and
   recorder run under the new config (`champion.apply_in_force` in
   `build_viewer.build_data`, `sim_build` and `ledger_refresh`), so the
   first publish after the flip stamps the new `model_key`.
9. **Demotion (role swap).** On promotion the displaced champion becomes the
   active shadow: status `active`, role `incumbent-shadow`. Each refresh
   evaluates the matches scored since the promotion.
   **AUTO-DEMOTE** iff:
   - n ≥ 50;
   - the mean ΔLL (champion − incumbent) ≥ +0.005;
   - the CI lies entirely above 0.
   No minimum time applies. A demotion flips the pointer back to the
   incumbent; the demoted config is `retired` and banned. There are no
   other automatic flips. The thresholds are asymmetric on purpose: the
   reversal needs less evidence than the promotion.
   **Stand-down** (the owner, 2026-10-22, before any paired data): an
   incumbent that reaches 120 such matches (twice the promotion sample)
   without the demotion rule firing stands down. It is `retired`, not
   banned, and the slot frees. The decision log records the stand-down;
   the pointer does not change.
10. **The null challenger (commissioning control).** The first admission is
    `null`, with an empty delta. The daily refresh admits it on its own the
    first time it runs with no registry file and no shadow entry in the
    ledger (`ledger_cc.commission`). That happens once, and never over an
    existing registry. Its calls must equal the champion's to float
    precision; any paired difference beyond `NULL_TOL` (1e-12) is a
    **pipeline defect**, logged and never decided on. Within tolerance, its
    mean ΔLL is 0, the margin fails, and once eligible it is rejected. That
    completes one full shadow → decision cycle at zero model risk. The
    rejection bans nothing: the null's config is the champion's, so it
    tests no hypothesis.
    **Amendment (2026-10-24, the owner):** the null must equal the champion
    in force. When the champion's config changes in code (champion version 0
    is `predictor.CONFIG`, so a direct edit moves it; this is not a
    promotion), the active null no longer equals it and every paired match
    would read as a defect. `ledger_cc.refresh_null` then retires that null
    (no decision, nothing banned) and admits a fresh null
    (`null-<hash8>`) on the champion in force; its paired count starts at 0.
    Thresholds and every other rule are unchanged.
11. **Flags and rollback.**
    - `ledger_cc.CONFIG["champion_challenger_enabled"]` off: no shadow
      entries, no evaluations, no decisions. The champion and every
      published probability are the same either way.
    - The manual rollback of a promotion is one config change: set
      `in_force` in `data/cc_champion.json` to the previous version. The
      text is in the pointer's `rollback` field and in every decision
      record.
    - Champion version 0, the production default, needs no file.
12. **Failure semantics.** The shadow and controller steps log red and never
    block the data or the publish. A missing registry means nothing to do,
    with a warning. A broken registry or pointer means no challenger and no
    decision, the production default as champion, and an `::error::` line.
    It never crashes and never flips unrecorded.
13. **Verifier** (`checks/ledger_verify.py`).
    - A shadow entry is recomputed under its stamped variant's registered
      config and mapped by its stamped calibration version.
    - A champion entry under a past champion's config is recomputed under
      the registered config with that hash.
    - Pre-Stage-3 entries (no `entry_kind`) are champion entries, verified
      as before.

## Consequences

- The paired count starts at 0 for every newly admitted challenger,
  whatever the size of the corpus: pairing needs its own shadow entries.
- A decision needs at least 60 live paired matches over 14 days.
- Stage 4's features will need a config surface in `predictor.CONFIG` before
  they can be challengers. A delta the predictor cannot express as config
  is not a legal challenger.
