# Test suite audit

Audited 2026-10-21. 530 tests in 37 files; a full run takes about 160 s.

**Applied 2026-10-21 at the stricter line: every test scored 5 or lower was deleted (396 tests, ten whole files), the fuzz test was cut to 300 cases, and the helpers and imports only those tests used were removed. Result: 133 tests, all passing, about 22 s for the full run (was 530 tests and about 160 s). In the tables below, the verdict column still shows the original "cut at 4" proposal; the line actually used was 5.**

## The bar

A test earns its place when it guards something big that can break without anyone noticing: numbers leaking from the future, probabilities that don't add up, bad data shipping, the page shipping broken, a refresh that dies on one failure, money or secrets leaking. Tests that pin one past incident, a number from live data, a stub, a switched-off feature, a formatting detail, or something another test already covers do not.

| Score | Meaning |
|---|---|
| 9–10 | Core guarantee: a failure here means wrong numbers or a broken site would ship |
| 7–8 | Real pipeline/safety behaviour (refresh resilience, cache correctness, spend cap, secrets) |
| 5–6 | Useful but secondary; keep while cheap |
| 3–4 | Narrow: one rule, one edge case, overlaps another test, or guards a switched-off feature |
| 1–2 | Filler: pinned to live data, tests a stub or a constant, or one past match |

## Recommendation

**Delete everything scored 4 or lower: 341 tests (64%), about 120 s of the 150 s spent inside tests.** That leaves 189 tests and a run of roughly 41 s.

Also:

- `test_predictor.TestFuzz.test_fuzz_2000` (kept, 6): cut it to about 300 cases. Same protection, about 1 s instead of 8.8 s.
- The three `TestRandomizedMonotonicity` sweeps (83 s together) cost more than half the whole suite, and they re-prove what `test_monotone_in_rating_gap` and `test_monotone_in_form` already check. Delete them.
- The four `test_map_provenance.RealData` pins and `test_context_plane.TestV3Private` are tied to live data. One of them (`test_fnatic_cache`) is failing right now only because the data moved. Delete them; data-pinned assertions break every time data refreshes.
- Postgres (`db/`) is an optional copy nothing authoritative reads. Keep the seven tests that protect the main build. The model reads JSON by default and imports no db module on that path. Every db module imports without the driver. Passwords are redacted. With no URL set, the sync step does nothing and never fails the refresh. Cut the other 65 db tests.

## By file

| File | Tests | Time (s) | Keep | Cut |
|---|---|---|---|---|
| `test_predictor.py` | 78 | 93.6 | 28 | 50 |
| `test_db_pipeline.py` | 18 | 15.8 | 4 | 14 |
| `test_veto.py` | 25 | 8.8 | 5 | 20 |
| `test_db_backfill.py` | 13 | 6.8 | 0 | 13 (whole file) |
| `test_context_plane.py` | 6 | 5.7 | 3 | 3 |
| `test_data_gates.py` | 22 | 5.5 | 17 | 5 |
| `test_db_schema.py` | 25 | 4.4 | 3 | 22 |
| `test_build_db.py` | 4 | 2.3 | 1 | 3 |
| `test_backtest.py` | 24 | 1.8 | 14 | 10 |
| `test_page_smoke.py` | 4 | 1.1 | 4 | 0 |
| `test_notes.py` | 32 | 1.1 | 6 | 26 |
| `test_veto_cache.py` | 16 | 0.7 | 7 | 9 |
| `test_notes_api.py` | 8 | 0.6 | 2 | 6 |
| `test_map_provenance.py` | 10 | 0.3 | 4 | 6 |
| `test_notes_fetch.py` | 26 | 0.3 | 13 | 13 |
| `test_vrs_divergence.py` | 6 | 0.3 | 0 | 6 (whole file) |
| `test_form_windows.py` | 10 | 0.2 | 1 | 9 |
| `test_notes_summarize.py` | 17 | 0.2 | 7 | 10 |
| `test_refresh.py` | 22 | 0.1 | 15 | 7 |
| `test_viewer_veto.py` | 5 | 0.1 | 2 | 3 |
| `test_track_record.py` | 7 | 0.1 | 2 | 5 |
| `test_actions_reliability.py` | 8 | 0.0 | 5 | 3 |
| `test_lower_tier.py` | 18 | 0.0 | 8 | 10 |
| `test_lpfetch_cache.py` | 3 | 0.0 | 3 | 0 |
| `test_architecture.py` | 7 | 0.0 | 5 | 2 |
| `test_site_inputs.py` | 7 | 0.0 | 3 | 4 |
| `test_cross_source.py` | 29 | 0.0 | 5 | 24 |
| `test_stats_build.py` | 8 | 0.0 | 1 | 7 |
| `test_roster_overrides.py` | 14 | 0.0 | 7 | 7 |
| `test_elo_decay.py` | 8 | 0.0 | 1 | 7 |
| `test_tenure.py` | 7 | 0.0 | 1 | 6 |
| `test_roster_flags.py` | 16 | 0.0 | 3 | 13 |
| `test_db_backfill_live.py` | 2 | 0.0 | 0 | 2 (whole file) |
| `test_db_live.py` | 7 | 0.0 | 0 | 7 (whole file) |
| `test_db_parity.py` | 7 | 0.0 | 0 | 7 (whole file) |
| `test_events_participants.py` | 2 | 0.0 | 1 | 1 |
| `test_roster_freshness.py` | 9 | 0.0 | 8 | 1 |

Time is the test's own run; class setup (building the dataset once per class) is not included, which is why the files add up to less than the full run.

## Every test

### `tests/test_actions_reliability.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestRunSummary.test_a_green_run_says_so` | 2 | 0.00 | **cut** | summary text for a green run |
| `TestRunSummary.test_failed_steps_are_quoted_with_their_last_lines` | 3 | 0.00 | **cut** | formatting of the Actions summary page |
| `TestSoftSteps.test_a_failing_step_is_recorded_and_skipped` | 9 | 0.00 | keep | one optional step failing must not kill the whole refresh |
| `TestSoftSteps.test_errors_reach_refresh_status` | 5 | 0.01 | keep | status-file bookkeeping |
| `TestValidatorSurvivesRefusals.test_a_429_means_unverified_not_a_crash` | 7 | 0.00 | keep | Liquipedia 429s are routine; a crash turns the 30-min validator red |
| `TestValidatorSurvivesRefusals.test_a_live_page_behind_is_healable` | 5 | 0.01 | keep | healable vs hard split; overlaps the next test |
| `TestValidatorSurvivesRefusals.test_an_overdue_result_is_hard_and_forces_the_refresh` | 6 | 0.01 | keep | overdue results must go red |
| `TestValidatorSurvivesRefusals.test_unverified_pages_are_a_note` | 4 | 0.00 | **cut** | wording/category of a note |

### `tests/test_architecture.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestArchitectureDoc.test_change_log_has_entries` | 2 | 0.00 | **cut** | can never realistically fail |
| `TestArchitectureDoc.test_every_code_file_is_in_the_module_map` | 7 | 0.00 | keep | cheap; enforces the CLAUDE.md rule |
| `TestArchitectureDoc.test_every_code_folder_is_documented` | 5 | 0.00 | keep | doc hygiene; rarely fires |
| `TestArchitectureDoc.test_every_mapped_file_exists` | 6 | 0.01 | keep | cheap doc hygiene |
| `TestLayout.test_module_names_are_unique_across_folders` | 9 | 0.00 | keep | flat import namespace: a duplicate name silently imports the wrong module |
| `TestLayout.test_no_code_outside_the_code_folders` | 7 | 0.01 | keep | code in data/ breaks the import scheme |
| `TestLayout.test_pyright_sees_every_code_folder` | 3 | 0.00 | **cut** | editor config only |

### `tests/test_backtest.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestCollectorFinishedTypos.test_series_keeps_typo_map` | 4 | 0.01 | **cut** | overlaps the first typo test |
| `TestCollectorFinishedTypos.test_showmatch_section_skipped` | 6 | 0.00 | keep | showmatches must not be rated |
| `TestCollectorFinishedTypos.test_typo_flags_count_as_finished` | 5 | 0.00 | keep | real-cache parse quirk |
| `TestCollectorFinishedTypos.test_unplayed_maps_still_dropped` | 7 | 0.00 | keep | unplayed maps must not become results |
| `TestElo.test_expected` | 5 | 0.00 | keep | one-line formula |
| `TestElo.test_rating_map` | 4 | 0.00 | **cut** | trivial linear map |
| `TestElo.test_update_hand_computed` | 8 | 0.00 | keep | hand-checked Elo step: a wrong K or sign breaks every rating |
| `TestMetrics.test_accuracy_ties` | 3 | 0.00 | **cut** | tie convention |
| `TestMetrics.test_bootstrap_seeded` | 3 | 0.00 | **cut** | determinism of a seed |
| `TestMetrics.test_brier_logloss` | 6 | 0.00 | keep | metric every evaluation decision uses |
| `TestMetrics.test_ece` | 4 | 0.00 | **cut** | calibration metric arithmetic |
| `TestMetrics.test_wilson` | 3 | 0.00 | **cut** | textbook formula |
| `TestNewcomerElo.test_early_teams_start_at_init_late_teams_below` | 7 | 0.00 | keep | the newcomer start (just re-validated) |
| `TestNewcomerElo.test_map_pool_follows_play` | 5 | 0.00 | keep | active map pool rotates |
| `TestNewcomerElo.test_offset_zero_is_plain_elo` | 3 | 0.00 | **cut** | switch-off path nobody uses |
| `TestNewcomerElo.test_raw_map_rates_in_input` | 4 | 0.01 | **cut** | an input field exists |
| `TestNoLeakage.test_features_ignore_same_day_and_future` | 10 | 0.13 | keep | the leakage guarantee every number rests on |
| `TestNoLeakage.test_first_match_has_no_history` | 5 | 0.00 | keep | edge case of the same guarantee |
| `TestNoLeakage.test_flipping_future_results_changes_nothing` | 10 | 0.01 | keep | leakage scramble check |
| `TestNoLeakage.test_windows` | 6 | 0.00 | keep | 30/90-day window boundaries |
| `TestRealDataSmoke.test_dataset_well_formed` | 8 | 0.01 | keep | the real data builds into sane rows |
| `TestRealDataSmoke.test_pipeline_runs` | 8 | 1.38 | keep | end-to-end backtest smoke |
| `TestSplit.test_chronological_and_day_safe` | 4 | 0.00 | **cut** | evaluation-only split helper |
| `TestTemperature.test_recovers_known_temperature` | 3 | 0.25 | **cut** | fitting helper, temperature is fixed at 1 |

### `tests/test_build_db.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestBuildDb.test_counts_match_json` | 5 | 0.01 | keep | the published SQLite copy matches the JSON |
| `TestBuildDb.test_deterministic` | 3 | 2.26 | **cut** | 2.3 s to prove a side copy is byte-stable |
| `TestBuildDb.test_elo_is_point_in_time` | 4 | 0.01 | **cut** | re-checks Elo already covered by backtest tests |
| `TestBuildDb.test_every_column_documented` | 2 | 0.00 | **cut** | documentation of a side output |

### `tests/test_context_plane.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestV1Isolation.test_mutated_context_changes_no_model_number` | 9 | 2.43 | keep | the wall: B-tier data can't move a probability |
| `TestV1Isolation.test_the_harness_sees_a_leak` | 4 | 2.43 | **cut** | proves the harness once; 2.4 s every run |
| `TestV2ImportBoundary.test_a_planted_leak_is_caught` | 4 | 0.31 | **cut** | tests the checker, not the code |
| `TestV2ImportBoundary.test_repo_has_no_violations` | 9 | 0.33 | keep | the wall, statically |
| `TestV3Private.test_degraded_store_is_insufficient_everywhere` | 6 | 0.04 | keep | missing store degrades instead of crashing |
| `TestV3Private.test_private_is_unknown_and_insufficient` | 3 | 0.12 | **cut** | pinned to live data: breaks the day PRIVATE gets a Liquipedia page |

### `tests/test_cross_source.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestBuild.test_keep_filters_to_tracked_pairs` | 2 | 0.00 | **cut** | filter |
| `TestBuild.test_newest_snapshot_wins_and_first_seen_is_kept` | 3 | 0.00 | **cut** | bookkeeping |
| `TestBuild.test_one_record_per_series_with_null_unknowns` | 4 | 0.00 | **cut** | record shape |
| `TestBuild.test_pages_that_disagree_drop_the_series` | 4 | 0.00 | **cut** | conflict handling |
| `TestBuild.test_same_day_rematch_gets_its_own_id` | 4 | 0.00 | **cut** | id collision edge case |
| `TestBuild.test_unmapped_opponent_is_counted_not_guessed` | 3 | 0.00 | **cut** | counting detail |
| `TestBuild.test_write_load_roundtrip` | 3 | 0.00 | **cut** | JSON round trip |
| `TestCompare.test_buckets` | 4 | 0.00 | **cut** | report buckets |
| `TestCompare.test_event_running_at_snapshot_is_pending_not_missing` | 3 | 0.00 | **cut** | timing edge case |
| `TestCompare.test_identity_mismatch_same_day_same_result_other_opponent` | 4 | 0.00 | **cut** | mismatch detection |
| `TestCompare.test_outside_the_date_window_does_not_match` | 3 | 0.00 | **cut** | window edge |
| `TestCompare.test_second_only_split_by_lower_tier` | 2 | 0.00 | **cut** | report split |
| `TestFillCandidatesNeverMerged.test_nothing_reads_the_candidate_file` | 4 | 0.01 | **cut** | grep-style guard on one review file |
| `TestGate.test_existing_discrepancy_is_not_re_failed` | 5 | 0.00 | keep | no repeat-red on known issues |
| `TestGate.test_flipped_winner_fails` | 8 | 0.00 | keep | the corruption the gate exists for |
| `TestGate.test_missing_second_source_never_blocks` | 8 | 0.00 | keep | a Valve outage must not block publishing |
| `TestGate.test_new_identity_mismatch_fails` | 5 | 0.00 | keep | gate rule |
| `TestGate.test_no_baseline_reports_only` | 3 | 0.00 | **cut** | first-run edge case |
| `TestGate.test_unchanged_data_passes` | 7 | 0.00 | keep | the gate must not block a clean publish |
| `TestInferAliases.test_a_name_that_maps_to_another_team_is_never_remapped` | 4 | 0.00 | **cut** | no silent remap |
| `TestInferAliases.test_enough_independent_days_infer_the_name` | 3 | 0.00 | **cut** | alias inference |
| `TestInferAliases.test_inference_ignores_who_won` | 2 | 0.00 | **cut** | alias inference |
| `TestInferAliases.test_too_few_days_infer_nothing` | 3 | 0.00 | **cut** | alias inference |
| `TestNames.test_alias_for_unknown_team_is_ignored` | 2 | 0.00 | **cut** | edge case |
| `TestNames.test_ambiguous_key_is_dropped` | 4 | 0.00 | **cut** | ambiguous names not guessed |
| `TestNames.test_derived_index_drops_filler_words_and_uses_alias_codes` | 3 | 0.00 | **cut** | name-matching detail |
| `TestParse.test_parse_detail_reads_rows_and_header` | 4 | 0.00 | **cut** | parser detail of a cross-check source |
| `TestParse.test_prize_table_is_not_a_match_row` | 3 | 0.00 | **cut** | one parser quirk |
| `TestParse.test_slug_and_snapshot` | 2 | 0.00 | **cut** | string helper |

### `tests/test_data_gates.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestBundlePureFunctions.test_decode_veto` | 4 | 0.01 | **cut** | decoder detail |
| `TestBundlePureFunctions.test_expand_pred_contract` | 6 | 0.00 | keep | bundle -> page contract |
| `TestBundlePureFunctions.test_fixture_id_deterministic` | 6 | 0.00 | keep | page keys stable |
| `TestGatesBadInput.test_append_only_detection_and_idle_teams_stay_put` | 5 | 0.21 | keep | Elo-bound detail |
| `TestGatesBadInput.test_clean_passes` | 9 | 0.10 | keep | clean data publishes |
| `TestGatesBadInput.test_duplicate_ids_block` | 9 | 0.10 | keep | duplicates never ship |
| `TestGatesBadInput.test_flipped_published_results_block` | 9 | 0.11 | keep | flipped winners never ship |
| `TestGatesBadInput.test_git_output_is_decoded_as_utf8` | 4 | 0.00 | **cut** | one fixed bug (team names with accents) |
| `TestGatesBadInput.test_many_new_series_scale_the_allowance` | 6 | 0.11 | keep | no false red on catch-up days |
| `TestGatesBadInput.test_mass_drop_blocks` | 10 | 0.11 | keep | a parse break dropping half the matches never ships |
| `TestGatesBadInput.test_no_flag_does_not_silently_read_git` | 3 | 0.09 | **cut** | one fixed bug in argument parsing |
| `TestGatesBadInput.test_normal_update_passes_elo` | 7 | 0.10 | keep | no false red on a normal day |
| `TestGatesBadInput.test_old_git_without_baseline_is_an_error_not_a_pass` | 6 | 0.09 | keep | gate can't pass vacuously |
| `TestGatesBadInput.test_one_correction_is_tolerated` | 6 | 0.11 | keep | Liquipedia corrections don't block |
| `TestGatesBadInput.test_schema_violation_blocks` | 9 | 0.10 | keep | bad schema never ships |
| `TestGatesBadInput.test_spike_blocks` | 8 | 0.17 | keep | implausible jump blocked |
| `TestIdempotentBuild.test_rebuild_twice_byte_identical` | 8 | 3.90 | keep | deterministic rebuild (3.9 s) |
| `TestLoudParseFailure.test_gates_catch_parse_break` | 3 | 0.12 | **cut** | duplicate of test_mass_drop_blocks |
| `TestLoudParseFailure.test_truncated_page_yields_no_phantom_matches` | 8 | 0.00 | keep | broken page never invents results |
| `TestRosterWatch.test_difference_is_loud` | 7 | 0.01 | keep | roster changes reach the review issue |
| `TestRosterWatch.test_identical_is_clean` | 5 | 0.00 | keep | roster review: quiet when unchanged |
| `TestRosterWatch.test_no_candidate_is_an_error` | 4 | 0.00 | **cut** | edge case |

### `tests/test_db_backfill.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestArguments.test_bad_combinations_exit` | 2 | 0.00 | **cut** | CLI detail |
| `TestArguments.test_defaults` | 2 | 0.00 | **cut** | CLI defaults of a one-off loader |
| `TestArguments.test_tables_keep_run_order` | 2 | 0.00 | **cut** | CLI detail |
| `TestDryRunWithoutDatabase.test_real_run_without_database_fails` | 3 | 0.05 | **cut** | exit code |
| `TestDryRunWithoutDatabase.test_reports_json_counts_and_exits_0` | 3 | 0.10 | **cut** | dry-run output |
| `TestRowsAndCompare.test_compare_series_finds_every_kind` | 3 | 0.05 | **cut** | verification comparator |
| `TestRowsAndCompare.test_prediction_rows` | 2 | 0.00 | **cut** | row mapping |
| `TestWalkforwardSharedFolds.test_defaults_match_main` | 2 | 0.00 | **cut** | constant equality |
| `TestWalkforwardSharedFolds.test_oof_picks_reproduce_run` | 4 | 6.64 | **cut** | guards a past refactor; 6.6 s |
| `TestWindow.test_default_is_90_days_to_the_newest_main_series` | 2 | 0.00 | **cut** | CLI detail |
| `TestWindow.test_full_history_chunks_are_open_ended` | 2 | 0.00 | **cut** | chunking edge |
| `TestWindow.test_month_all_and_open_ends` | 2 | 0.00 | **cut** | CLI detail |
| `TestWindow.test_month_chunks` | 3 | 0.00 | **cut** | chunking arithmetic |

### `tests/test_db_backfill_live.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `LiveBackfill.test_backfill_twice_is_zero_diff` | 2 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) for a one-off loader (skipped unless FACEOFF_PG_TESTS=1) |
| `LiveBackfill.test_chunk_resume_after_a_forced_failure` | 2 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) for a one-off loader (skipped unless FACEOFF_PG_TESTS=1) |

### `tests/test_db_live.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestMigrateAndSync.test_changed_applied_migration_is_refused` | 3 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestMigrateAndSync.test_full_sync_twice_and_load_back` | 3 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestMigrateAndSync.test_migrate_again_is_a_no_op` | 3 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestMigrateAndSync.test_predictions_rule` | 3 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestMigrateAndSync.test_reconcile_updates_deletes_inserts` | 3 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestMigrateAndSync.test_row_counts_and_50_random_rows_spot_checked` | 3 | 0.00 | **cut** | opt-in live Postgres test (always skipped in CI) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestPlayerForm.test_views_and_player_form` | 2 | 0.00 | **cut** | opt-in live test of views nothing reads (skipped unless FACEOFF_PG_TESTS=1) |

### `tests/test_db_parity.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestEloParity.test_candidate_lower_weight_is_identical` | 3 | 0.00 | **cut** | opt-in live parity gate (always skipped); matters only if FACEOFF_DATA_SOURCE=postgres is ever used (skipped unless FACEOFF_PG_TESTS=1) |
| `TestEloParity.test_elo_state_is_identical` | 3 | 0.00 | **cut** | opt-in live parity gate (always skipped); matters only if FACEOFF_DATA_SOURCE=postgres is ever used (skipped unless FACEOFF_PG_TESTS=1) |
| `TestEloParity.test_every_eval_prediction_is_identical` | 3 | 0.00 | **cut** | opt-in live parity gate (always skipped); matters only if FACEOFF_DATA_SOURCE=postgres is ever used (skipped unless FACEOFF_PG_TESTS=1) |
| `TestEloParity.test_postgres_path_was_really_used` | 3 | 0.00 | **cut** | opt-in live parity gate (always skipped); matters only if FACEOFF_DATA_SOURCE=postgres is ever used (skipped unless FACEOFF_PG_TESTS=1) |
| `TestEloParity.test_tampered_row_falls_back_to_the_json` | 3 | 0.00 | **cut** | opt-in live parity gate (always skipped); matters only if FACEOFF_DATA_SOURCE=postgres is ever used (skipped unless FACEOFF_PG_TESTS=1) |
| `TestEloParity.test_walkforward_picks_are_identical` | 3 | 0.00 | **cut** | opt-in live parity gate (always skipped); matters only if FACEOFF_DATA_SOURCE=postgres is ever used (skipped unless FACEOFF_PG_TESTS=1) |
| `TestFirstDiff.test_detects_every_kind_of_difference` | 3 | 0.00 | **cut** | tests the comparator of a skipped gate |

### `tests/test_db_pipeline.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestCliWithBogusUrl.test_backfill_dry_run_exits_0_with_json_counts` | 2 | 3.50 | **cut** | one-off loader CLI (3.5 s) |
| `TestCliWithBogusUrl.test_pgsync_exits_0_with_a_warning` | 5 | 3.41 | keep | the sync step never fails the refresh (3.4 s) |
| `TestPgsyncLive.test_sync_twice_then_the_source_switch_reads_postgres` | 2 | 0.00 | **cut** | opt-in live (always skipped) (skipped unless FACEOFF_PG_TESTS=1) |
| `TestPgsyncOffline.test_daily_refresh_keeps_the_postgres_key` | 3 | 0.01 | **cut** | status-file bookkeeping |
| `TestPgsyncOffline.test_status_is_rewritten_only_on_change` | 3 | 0.01 | **cut** | commit churn of one key |
| `TestPgsyncOffline.test_unchanged_data_and_no_bundle_does_not_connect` | 3 | 0.03 | **cut** | connection economy |
| `TestPgsyncOffline.test_unset_url_changes_nothing` | 6 | 0.00 | keep | no secret -> the sync step is a no-op |
| `TestPickMapping.test_bo3_bo1_bo5_fields` | 3 | 0.00 | **cut** | Postgres row mapping |
| `TestPickMapping.test_live_rows_skip_and_count` | 2 | 0.00 | **cut** | Postgres row mapping |
| `TestPickMapping.test_model_version` | 2 | 0.00 | **cut** | version string |
| `TestPickMapping.test_results_follow_the_pick_orientation` | 3 | 0.00 | **cut** | Postgres row mapping |
| `TestSeriesIdProof.test_finished_event_matches_map_to_their_record` | 3 | 0.01 | **cut** | id mapping for the Postgres copy |
| `TestSeriesIdProof.test_no_computed_id_is_another_records_id` | 3 | 0.01 | **cut** | id mapping for the Postgres copy |
| `TestSourceSwitchOffline.test_default_path_imports_no_db_module` | 7 | 0.12 | keep | Vercel is stdlib-only: a db import breaks the build |
| `TestSourceSwitchOffline.test_default_path_is_the_json_path` | 8 | 0.13 | keep | the model reads the JSON by default |
| `TestSourceSwitchOffline.test_explicit_path_never_reads_postgres` | 3 | 0.08 | **cut** | overlaps the default-path test |
| `TestSourceSwitchOffline.test_postgres_mode_rejects_different_records` | 4 | 0.02 | **cut** | opt-in mode safety |
| `TestSourceSwitchOffline.test_postgres_mode_with_a_dead_database_falls_back` | 3 | 8.41 | **cut** | opt-in mode; 8.4 s waiting on a dead host |

### `tests/test_db_schema.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestConnection.test_bogus_url_is_unavailable_and_redacted` | 3 | 4.02 | **cut** | 4 s DNS wait; overlaps redact tests |
| `TestConnection.test_configured_from_environment_or_env_file` | 3 | 0.00 | **cut** | config lookup |
| `TestConnection.test_env_file_line_with_quotes` | 2 | 0.01 | **cut** | .env parsing detail |
| `TestConnection.test_redact` | 6 | 0.00 | keep | passwords out of logs |
| `TestConnection.test_redact_real_password_never_survives` | 7 | 0.00 | keep | the secret-in-public-logs guard |
| `TestConnection.test_redact_short_password_leaves_ordinary_words` | 2 | 0.00 | **cut** | redaction edge case |
| `TestConnection.test_redact_strips_credentials_from_any_url` | 4 | 0.00 | **cut** | overlaps the two above |
| `TestConnection.test_schema_selection` | 2 | 0.00 | **cut** | test-schema plumbing |
| `TestConnection.test_unpooled_host` | 2 | 0.00 | **cut** | Neon host detail |
| `TestConnection.test_unset_url_is_unavailable` | 4 | 0.00 | **cut** | no URL -> clean 'unavailable' |
| `TestImports.test_every_db_module_imports_without_the_driver` | 7 | 0.10 | keep | stdlib-only build must import cleanly |
| `TestImports.test_queries_reexports_the_errors` | 2 | 0.00 | **cut** | re-export detail |
| `TestMigrationsAndDictionary.test_checksum_ignores_crlf` | 2 | 0.00 | **cut** | Windows line endings in a checksum |
| `TestMigrationsAndDictionary.test_dictionary_lists_every_table_view_and_column` | 2 | 0.00 | **cut** | documentation |
| `TestMigrationsAndDictionary.test_schema_is_version_0001_first` | 2 | 0.00 | **cut** | migration ordering |
| `TestRowMapping.test_from_rows_accepts_dicts_dates_and_json_text` | 2 | 0.00 | **cut** | mapping detail |
| `TestRowMapping.test_real_files_round_trip_byte_identical` | 4 | 0.22 | **cut** | lossless copy into Postgres |
| `TestRowMapping.test_rows_follow_the_column_lists` | 2 | 0.04 | **cut** | mapping detail |
| `TestRowMapping.test_unrepresentable_values_raise` | 2 | 0.00 | **cut** | mapping detail |
| `TestRowMapping.test_unusual_key_order_and_missing_keys_round_trip` | 2 | 0.00 | **cut** | mapping detail |
| `TestScoreboard.test_duplicate_key` | 1 | 0.00 | **cut** | validator for data that does not exist |
| `TestScoreboard.test_parse_scoreboard_is_an_empty_stub` | 1 | 0.00 | **cut** | tests that a stub returns [] |
| `TestScoreboard.test_problems` | 1 | 0.00 | **cut** | validator for data that does not exist |
| `TestScoreboard.test_upsert_refuses_invalid_rows_before_connecting` | 1 | 0.00 | **cut** | validator for data that does not exist |
| `TestScoreboard.test_valid_rows` | 1 | 0.00 | **cut** | validator for data that does not exist (0 rows) |

### `tests/test_elo_decay.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `InactivityMath.test_grace_then_half_life` | 2 | 0.00 | **cut** | math of a switched-off candidate |
| `InactivityMath.test_idle_team_decays_at_prediction_time_and_on_return` | 2 | 0.00 | **cut** | switched-off candidate |
| `InactivityMath.test_off_is_the_shipped_elo` | 5 | 0.00 | keep | off really means off: shipped Elo unchanged |
| `KCandidates.test_k_scale` | 2 | 0.00 | **cut** | switched-off candidate |
| `KCandidates.test_return_k_boosts_only_the_returning_team` | 2 | 0.00 | **cut** | switched-off candidate |
| `VrsPointInTime.test_only_tables_published_before_the_day` | 4 | 0.00 | **cut** | point-in-time VRS lookup (reference data) |
| `VrsPointInTime.test_pool_ranks` | 2 | 0.00 | **cut** | helper |
| `VrsPointInTime.test_real_snapshots_respect_publication` | 3 | 0.00 | **cut** | live-data check of the same rule |

### `tests/test_events_participants.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `FormerParticipantsTest.test_former_participant_left_out` | 6 | 0.00 | keep | withdrawn teams must not show as participants |
| `TestEloTopTeams.test_active_teams_by_elo` | 4 | 0.00 | **cut** | team-pool helper |

### `tests/test_form_windows.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `EngineOptions.test_raw_mode_ignores_the_new_inputs` | 6 | 0.01 | keep | off options really leave the shipped engine alone |
| `EngineOptions.test_uncertainty_only_widens_the_band` | 3 | 0.01 | **cut** | switched-off option |
| `Guardrails.test_disagreement_flag` | 3 | 0.00 | **cut** | build-log warning |
| `Guardrails.test_flags_are_printed_for_scheduled_calls_only` | 2 | 0.00 | **cut** | build-log printing |
| `Guardrails.test_minimum_evidence_flag` | 3 | 0.00 | **cut** | build-log warning |
| `MongolzBigRegression.test_card_evidence_and_flag` | 2 | 0.18 | **cut** | one past match on live data |
| `Shrinkage.test_inactivity_is_explicit` | 3 | 0.00 | **cut** | display field |
| `Shrinkage.test_no_series_means_no_form` | 4 | 0.00 | **cut** | display evidence edge case |
| `Shrinkage.test_tiny_sample_has_almost_no_directional_effect_in_the_engine` | 3 | 0.01 | **cut** | tests a switched-off engine option |
| `Shrinkage.test_tiny_sample_shrinks_toward_the_rating` | 4 | 0.00 | **cut** | display evidence math |

### `tests/test_lower_tier.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestDisplay.test_labels` | 3 | 0.00 | **cut** | label strings |
| `TestDisplay.test_team_results_labelled_newest_first_before_cutoff` | 4 | 0.00 | **cut** | team-page list |
| `TestDisplay.test_template_labels_lower_rows_and_never_lists_them_as_events` | 4 | 0.00 | **cut** | template grep |
| `TestHistory.test_day_groups_put_s_a_first` | 3 | 0.00 | **cut** | ordering detail |
| `TestHistory.test_day_order_same_day_lower_is_not_seen` | 4 | 0.00 | **cut** | leakage rule of a switched-off path |
| `TestHistory.test_elo_only_nothing_else_moves` | 3 | 0.00 | **cut** | switched-off path |
| `TestHistory.test_linked_mode_needs_a_team_with_s_a_history` | 2 | 0.00 | **cut** | switched-off mode |
| `TestHistory.test_replay_matches_build_dataset` | 6 | 0.00 | keep | site and backtest share one history |
| `TestHistory.test_weight_scales_the_elo_step` | 3 | 0.00 | **cut** | switched-off path |
| `TestHistory.test_weight_zero_is_off` | 6 | 0.00 | keep | weight 0 really is off (context_wall pins it too) |
| `TestReadLower.test_malformed_records_skipped_and_missing_file_empty` | 7 | 0.00 | keep | a bad lower-tier file never breaks the build |
| `TestRefreshStep.test_bad_schema_keeps_the_old_file` | 7 | 0.00 | keep | bad rebuild never replaces good data |
| `TestRefreshStep.test_collapse_keeps_the_old_file` | 7 | 0.01 | keep | collapsed rebuild never replaces good data |
| `TestRefreshStep.test_gate_reports_never_blocks` | 5 | 0.00 | keep | gate stays advisory |
| `TestRefreshStep.test_only_lower_tiers_are_events` | 4 | 0.00 | **cut** | discovery filter |
| `TestRefreshStep.test_refresh_failure_is_a_warning` | 8 | 0.00 | keep | lower-tier outage never blocks the S/A data |
| `TestRefreshStep.test_refresh_warnings_are_printed_not_raised` | 4 | 0.00 | **cut** | overlaps the test above |
| `TestRefreshStep.test_valid_rebuild_is_written` | 5 | 0.01 | keep | happy path |

### `tests/test_lpfetch_cache.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `UnchangedPageTest.test_changed_content_is_written_with_a_new_stamp` | 6 | 0.01 | keep | changed pages are stored |
| `UnchangedPageTest.test_confirmed_page_is_not_fetched_twice_in_one_run` | 7 | 0.00 | keep | Liquipedia rate-limit politeness |
| `UnchangedPageTest.test_same_content_leaves_the_file_byte_identical` | 6 | 0.00 | keep | no cache churn in every commit |

### `tests/test_map_provenance.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `Coverage.test_counts_coverage_and_point_in_time` | 5 | 0.00 | keep | coverage math |
| `Coverage.test_window` | 3 | 0.00 | **cut** | window edge |
| `Isolation.test_reference_maps_move_nothing_in_the_model` | 8 | 0.04 | keep | B-tier maps never reach the model |
| `Isolation.test_the_model_never_imports_the_map_log` | 5 | 0.09 | keep | import guard; context_wall covers the pattern |
| `Isolation.test_the_reference_map_does_show_in_the_record` | 3 | 0.00 | **cut** | display side of the same fixture |
| `RealData.test_1w_team_trips_low_coverage` | 1 | 0.00 | **cut** | pinned to live data; breaks when 1w Team plays more |
| `RealData.test_b8_mirage_missing_maps_are_the_two_qualifiers` | 1 | 0.00 | **cut** | pinned to live data |
| `RealData.test_counted_equals_the_model_map_records` | 6 | 0.17 | keep | page numbers equal the model's |
| `RealData.test_fnatic_cache` | 1 | 0.00 | **cut** | pinned to live data: FAILING since the data moved ([4,4] != [3,3]) — currently failing |
| `RealData.test_vitality_is_complete` | 1 | 0.00 | **cut** | pinned to live data |

### `tests/test_notes.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `AliasTest.test_alias_resolves` | 3 | 0.00 | **cut** | alias lookup |
| `AssemblyTest.test_cap_rank_order_and_unique` | 3 | 0.00 | **cut** | ordering of notes |
| `AssemblyTest.test_note_schema` | 5 | 0.00 | keep | note shape the page reads |
| `DeterminismTest.test_frozen_bundle_twice` | 3 | 1.00 | **cut** | same, on the built bundle (1 s; skipped without a bundle) |
| `DeterminismTest.test_synthetic_twice` | 4 | 0.02 | **cut** | determinism |
| `ErrorContractTest.test_bad_date_same_team_bad_schema` | 3 | 0.00 | **cut** | error contract |
| `ErrorContractTest.test_batch_isolates_errors` | 4 | 0.00 | **cut** | one bad request doesn't sink a batch |
| `ErrorContractTest.test_case_insensitive_name` | 2 | 0.00 | **cut** | lookup detail |
| `ErrorContractTest.test_latest` | 2 | 0.00 | **cut** | helper |
| `ErrorContractTest.test_missing_fields` | 3 | 0.00 | **cut** | error contract |
| `ErrorContractTest.test_unknown_team_lists_close_matches` | 2 | 0.00 | **cut** | error message detail |
| `FactSchemaTest.test_malformed_fact_dropped_not_fatal` | 6 | 0.00 | keep | one bad fact doesn't break the build |
| `FactSchemaTest.test_merge_appends_and_is_idempotent` | 5 | 0.00 | keep | facts file doesn't duplicate |
| `FactSchemaTest.test_validation` | 5 | 0.00 | keep | bad web facts rejected |
| `ManifestTest.test_example_matches_the_schema` | 2 | 0.00 | **cut** | doc example |
| `ManifestTest.test_thresholds_stated_match_config` | 3 | 0.00 | **cut** | doc file in sync with code |
| `ManifestTest.test_versions_and_rules` | 3 | 0.00 | **cut** | doc file in sync with code |
| `RuleTest.test_cold_rest` | 2 | 0.00 | **cut** | one rule |
| `RuleTest.test_form_rules_and_expiry` | 4 | 0.00 | **cut** | fact expiry |
| `RuleTest.test_news_rules` | 4 | 0.00 | **cut** | news expiry |
| `RuleTest.test_no_series_no_schedule_note` | 2 | 0.00 | **cut** | one rule |
| `RuleTest.test_overrides_only_for_the_present` | 3 | 0.00 | **cut** | one rule |
| `RuleTest.test_past_match_day_clamps_the_cutoff` | 6 | 0.00 | keep | notes can't read results from after the match |
| `RuleTest.test_revenge` | 2 | 0.00 | **cut** | one rule |
| `RuleTest.test_same_day_match_keeps_latest_facts` | 3 | 0.00 | **cut** | one rule |
| `RuleTest.test_schedule_rules` | 3 | 0.00 | **cut** | one notes rule |
| `RuleTest.test_short_rest_threshold_and_same_event` | 2 | 0.00 | **cut** | threshold off-by-one of one rule |
| `RuleTest.test_tenure_rules` | 2 | 0.00 | **cut** | one rule |
| `SheetTest.test_limit` | 2 | 0.00 | **cut** | limit parameter |
| `SheetTest.test_matchup_sheet` | 4 | 0.00 | **cut** | fact sheet shape |
| `SheetTest.test_sheet_respects_cutoff` | 6 | 0.00 | keep | no future facts |
| `SheetTest.test_sheet_without_any_note` | 3 | 0.00 | **cut** | edge case |

### `tests/test_notes_api.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `AnswerTest.test_deterministic` | 4 | 0.00 | **cut** | determinism |
| `AnswerTest.test_errors_are_structured` | 4 | 0.00 | **cut** | error shape |
| `AnswerTest.test_historical_asof_is_its_own_answer` | 3 | 0.00 | **cut** | cache key detail |
| `AnswerTest.test_matchup_ok_and_cacheable` | 6 | 0.00 | keep | the live endpoint answers and is CDN-cacheable |
| `AnswerTest.test_stale_version` | 4 | 0.00 | **cut** | version pinning |
| `AnswerTest.test_team_and_alias` | 3 | 0.00 | **cut** | lookup detail |
| `AnswerTest.test_unavailable_without_snapshot` | 6 | 0.00 | keep | a missing snapshot is a clean error, not a 500 |
| `HttpTest.test_round_trip` | 4 | 0.57 | **cut** | real HTTP server round trip (0.6 s) |

### `tests/test_notes_fetch.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `Budget.test_bad_budget_value_exits_1` | 3 | 0.01 | **cut** | config typo |
| `Budget.test_budget_stops_calls_without_failing` | 9 | 0.02 | keep | monthly spend cap |
| `Budget.test_call_cap_defers_the_rest_soonest_first` | 5 | 0.01 | keep | per-run cap order |
| `Budget.test_spent_budget_makes_no_call_and_env_sets_the_limit` | 7 | 0.02 | keep | spend cap at zero |
| `CacheAndMerge.test_24h_ttl` | 6 | 0.03 | keep | no repeat paid calls |
| `CacheAndMerge.test_dry_run_with_the_recorded_fixtures_is_idempotent` | 3 | 0.03 | **cut** | dry-run detail |
| `CacheAndMerge.test_empty_answer_is_not_asked_again_within_the_ttl` | 4 | 0.01 | **cut** | overlaps the TTL test |
| `CacheAndMerge.test_rerun_of_the_same_observations_writes_nothing` | 4 | 0.02 | **cut** | idempotent merge |
| `FailurePolicy.test_half_failed_is_not_an_outage` | 2 | 0.01 | **cut** | threshold boundary |
| `FailurePolicy.test_missing_bundle_and_unknown_team` | 3 | 0.00 | **cut** | edge cases |
| `FailurePolicy.test_missing_key` | 6 | 0.01 | keep | no key -> clean skip |
| `FailurePolicy.test_more_than_half_failed_exits_non_zero` | 5 | 0.01 | keep | outage goes red |
| `FailurePolicy.test_per_team_isolation` | 5 | 0.01 | keep | one team failing doesn't sink the run |
| `FailurePolicy.test_unwritable_manifest_exits_2` | 2 | 0.01 | **cut** | exit code of a disk error |
| `OneCallPerTeam.test_cost_arithmetic_and_log` | 6 | 0.02 | keep | the budget is summed from this |
| `OneCallPerTeam.test_form_and_news_from_one_response` | 5 | 0.01 | keep | one paid call per team |
| `OneCallPerTeam.test_team_names_map_onto_the_bundle` | 3 | 0.00 | **cut** | name mapping |
| `OneCallPerTeam.test_three_day_scope` | 5 | 0.02 | keep | scope controls spend |
| `Parsing.test_incomplete_and_refusal` | 4 | 0.00 | **cut** | LLM refusal handling |
| `Parsing.test_schema_is_strict_everywhere` | 4 | 0.00 | **cut** | schema strictness |
| `Parsing.test_unsupported_optional_parameter_is_dropped_and_retried` | 3 | 0.00 | **cut** | one API quirk (35 lines) |
| `Rejections.test_news_outside_the_window_and_bad_dates` | 4 | 0.01 | **cut** | date filter |
| `Rejections.test_not_found_players_are_skipped` | 3 | 0.01 | **cut** | edge case |
| `Rejections.test_rejection_paths` | 6 | 0.01 | keep | bad LLM output rejected |
| `Secrets.test_http_error_detail_is_redacted` | 8 | 0.00 | keep | API key out of error text |
| `Secrets.test_redact` | 8 | 0.00 | keep | API key out of committed files |

### `tests/test_notes_summarize.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `CacheBudgetKeyTest.test_budget_stops_calls` | 9 | 0.00 | keep | monthly spend cap |
| `CacheBudgetKeyTest.test_key_never_logged` | 8 | 0.00 | keep | API key out of logs |
| `CacheBudgetKeyTest.test_no_key` | 5 | 0.15 | keep | no key -> clean skip |
| `CacheBudgetKeyTest.test_unchanged_input_is_not_rewritten` | 5 | 0.01 | keep | no repeat paid calls |
| `GroundingTest.test_favourite_must_be_named` | 3 | 0.00 | **cut** | style rule |
| `GroundingTest.test_grounded_number_allowed` | 4 | 0.00 | **cut** | no false rejections |
| `GroundingTest.test_grounded_summary_is_written` | 6 | 0.01 | keep | happy path of the grounding check |
| `GroundingTest.test_input_carries_counted_factors_only` | 5 | 0.00 | keep | the AI only sees counted factors |
| `GroundingTest.test_invented_number_rejected` | 9 | 0.01 | keep | an AI-invented number never gets published |
| `GroundingTest.test_keys_and_underdog_path_required` | 3 | 0.00 | **cut** | output shape |
| `GroundingTest.test_stored_with_keys_and_path` | 3 | 0.01 | **cut** | storage shape |
| `NamesWithDigitsTest.test_digits_inside_names_are_fine` | 4 | 0.00 | **cut** | '9z', '1win' don't trip the number check |
| `RecapRunTest.test_recap_written_once` | 4 | 0.01 | **cut** | no repeat paid calls |
| `RecapTest.test_banned_invented_short` | 4 | 0.00 | **cut** | recap grounding |
| `RecapTest.test_good_recap_passes` | 3 | 0.00 | **cut** | happy path |
| `RecapTest.test_input_flags_the_miss` | 3 | 0.00 | **cut** | recap input field |
| `TeamBriefTest.test_brief_from_the_bundle_before_the_match` | 3 | 0.00 | **cut** | brief shape |

### `tests/test_page_smoke.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `PageSmokeTest.test_good_page_passes` | 9 | 0.23 | keep | the shipping gate passes a good page |
| `PageSmokeTest.test_missing_and_tiny` | 7 | 0.20 | keep | empty page never ships |
| `PageSmokeTest.test_null_data_and_placeholder` | 8 | 0.45 | keep | page without data never ships |
| `PageSmokeTest.test_script_that_does_not_parse_fails` | 9 | 0.22 | keep | broken JS never ships |

### `tests/test_predictor.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestBO5.test_bo3_fields_unchanged` | 3 | 0.00 | **cut** | guards a past refactor |
| `TestBO5.test_bo5_sums_and_series_probability` | 7 | 0.01 | keep | BO5 coherence |
| `TestBO5.test_general_function_matches_bo3_formula` | 5 | 0.00 | keep | one formula for all formats |
| `TestBO5.test_three_one_is_modal_below_two_thirds` | 2 | 0.00 | **cut** | math curiosity |
| `TestBehaviourGuards.test_form30_small_sample_counts_less` | 4 | 0.01 | **cut** | shrinkage direction |
| `TestBehaviourGuards.test_form5_does_not_recount_30d_edge` | 5 | 0.01 | keep | no double counting of form |
| `TestBehaviourGuards.test_h2h_relative_to_strength` | 4 | 0.01 | **cut** | H2H direction |
| `TestBehaviourGuards.test_no_data_factors_are_not_conflict` | 3 | 0.01 | **cut** | conflict metric detail |
| `TestBehaviourGuards.test_rating_measurement_noise_counts` | 3 | 0.00 | **cut** | variance detail |
| `TestBehaviourGuards.test_scoreline_map_spread_is_shrunk` | 4 | 0.01 | **cut** | map spread detail |
| `TestBehaviourGuards.test_scoreline_maps_temperature_zero_all_even` | 2 | 0.00 | **cut** | unused setting |
| `TestBehaviourGuards.test_veto_capped` | 4 | 0.00 | **cut** | overlaps signal caps |
| `TestBehaviourGuards.test_veto_not_inflated` | 4 | 0.01 | **cut** | veto factor bound |
| `TestCLI.test_backtest_runs_and_formats` | 4 | 0.02 | **cut** | the CLI demo prints |
| `TestCoherence.test_iid_favourite_scoreline_is_2_0` | 4 | 0.00 | **cut** | math identity |
| `TestCoherence.test_probabilities_sum_to_one` | 9 | 0.02 | keep | core probability coherence |
| `TestCoherence.test_series_probs_sum_and_match_p_a` | 9 | 0.03 | keep | scorelines agree with the win chance |
| `TestCoherence.test_temperature_zero_gives_half` | 3 | 0.00 | **cut** | unused setting |
| `TestCoherence.test_total_logodds_and_temperature` | 5 | 0.00 | keep | plumbing |
| `TestEdgeCases.test_empty_input` | 7 | 0.00 | keep | no data still gives a valid answer |
| `TestEdgeCases.test_extreme_inputs_finite` | 8 | 0.01 | keep | no NaN/inf on the page |
| `TestEdgeCases.test_sigmoid_overflow_safe` | 5 | 0.00 | keep | numeric safety, overlaps extreme inputs |
| `TestEdgeCases.test_signal_caps_bound_each_factor` | 6 | 0.00 | keep | no single factor runs away |
| `TestEdgeCases.test_stakes_levels` | 2 | 0.00 | **cut** | tiny factor |
| `TestFactors.test_all_agree_no_split_and_below_old_97` | 2 | 0.01 | **cut** | pins a number against an old engine |
| `TestFactors.test_genuine_split_flagged` | 3 | 0.00 | **cut** | conflict flag |
| `TestFactors.test_marginal_matches_final_p` | 5 | 0.00 | keep | factor breakdown adds up |
| `TestFactors.test_marginals_sign_consistent` | 5 | 0.03 | keep | factor breakdown signs on the card |
| `TestFactors.test_missing_map_is_no_data` | 5 | 0.00 | keep | missing data isn't fabricated |
| `TestFactors.test_opp_rating_adjustment` | 4 | 0.01 | **cut** | form adjustment detail |
| `TestFactors.test_roster_continuity` | 3 | 0.01 | **cut** | penalty 0.9999 ~ 1 |
| `TestFactors.test_roster_in_logodds_and_not_double_counted` | 4 | 0.00 | **cut** | roster factor arithmetic |
| `TestFactors.test_spirit_backtest_no_longer_97` | 2 | 0.02 | **cut** | one past match |
| `TestFactors.test_uniform_cross_map_edge_no_veto_signal` | 4 | 0.00 | **cut** | veto factor detail |
| `TestFuzz.test_fuzz_2000` | 6 | 8.80 | keep | 8.8 s: garbage input never crashes; 300 cases would do |
| `TestMapDepthAndBaseCap.test_base_cap_default_is_signal_cap` | 2 | 0.00 | **cut** | constant equality |
| `TestMapDepthAndBaseCap.test_base_cap_raises_ceiling_monotonically` | 3 | 0.02 | **cut** | knob behaviour |
| `TestMapDepthAndBaseCap.test_map_depth_counts` | 3 | 0.00 | **cut** | weight-0 factor |
| `TestMapDepthAndBaseCap.test_map_depth_shown_not_counted` | 4 | 0.01 | **cut** | weight 0 really is 0 |
| `TestRandomizedMonotonicity.test_form30_random` | 3 | 16.57 | **cut** | 16.6 s: same property as test_monotone_in_form |
| `TestRandomizedMonotonicity.test_form5_random` | 3 | 19.43 | **cut** | 19.4 s: same property as test_monotone_in_form |
| `TestRandomizedMonotonicity.test_rating_random` | 4 | 47.34 | **cut** | 47 s: same property as test_monotone_in_rating_gap; keep only with ~10x fewer samples |
| `TestRandomizedMonotonicity.test_reviewer_repro_fractional_n` | 4 | 0.08 | **cut** | one reviewer counterexample |
| `TestRandomizedMonotonicity.test_reviewer_repro_opp_rating` | 4 | 0.07 | **cut** | one reviewer counterexample |
| `TestReviewerInputValidation.test_huge_counts_finite` | 3 | 0.03 | **cut** | covered by extreme inputs + fuzz |
| `TestReviewerInputValidation.test_map_pool_junk_falls_back` | 3 | 0.04 | **cut** | covered by fuzz |
| `TestReviewerInputValidation.test_market_price_validation` | 2 | 0.05 | **cut** | unused input |
| `TestReviewerInputValidation.test_roster_string_flags` | 2 | 0.04 | **cut** | input coercion detail |
| `TestSymmetryMonotonicity.test_monotone_in_form` | 7 | 0.29 | keep | better form never lowers the chance |
| `TestSymmetryMonotonicity.test_monotone_in_rating_gap` | 9 | 0.21 | keep | a stronger team never gets a lower chance |
| `TestSymmetryMonotonicity.test_swap_symmetry_backtest_approx` | 4 | 0.02 | **cut** | approximate version of the above |
| `TestSymmetryMonotonicity.test_swap_symmetry_strict` | 9 | 0.01 | keep | swapping teams mirrors the pick |
| `TestSymmetryMonotonicity.test_swap_symmetry_with_symmetric_maps` | 6 | 0.01 | keep | same with map data |
| `TestUncertainty.test_band_contains_p_and_is_asymmetric` | 7 | 0.04 | keep | the shown interval contains the shown number |
| `TestUncertainty.test_reliability_levels_reachable` | 3 | 0.01 | **cut** | all three labels can occur |
| `TestUncertainty.test_volatility_pulls_toward_half` | 4 | 0.03 | **cut** | volatility direction |
| `TestUncertainty.test_volatility_widens_band` | 3 | 0.02 | **cut** | volatility direction |
| `TestVetoFormats.test_bo1_six_bans_and_decider` | 6 | 0.03 | keep | BO1 veto format |
| `TestVetoFormats.test_bo3_unchanged_base_and_day4` | 2 | 0.04 | **cut** | pinned values from an old setting (map_shape 0.75) |
| `TestVetoFormats.test_bo5_map_probs_imply_p_a_and_display` | 5 | 0.04 | keep | BO5 coherence (overlaps) |
| `TestVetoFormats.test_bo5_picks_follow_map_edges` | 3 | 0.00 | **cut** | pick preference detail |
| `TestVetoFormats.test_bo5_shape_uses_map_shape` | 2 | 0.01 | **cut** | one config knob |
| `TestVetoFormats.test_bo5_two_bans_four_picks_and_decider` | 6 | 0.01 | keep | BO5 veto format |
| `TestVetoFormats.test_existing_schema_unchanged` | 7 | 0.01 | keep | output fields the bundle/page read |
| `TestVetoFormats.test_no_pick_of_a_map_the_team_never_plays` | 5 | 0.00 | keep | veto realism |
| `TestVetoFormats.test_pool_sizes` | 4 | 0.02 | **cut** | pool size handling |
| `TestVetoFormats.test_series_length_changes_the_odds_not_the_pick` | 4 | 0.04 | **cut** | format interaction |
| `TestVetoFormats.test_series_win_matches_scorelines` | 5 | 0.00 | keep | coherence (overlaps) |
| `TestVetoFormats.test_underdog_pick_can_make_2_1_modal` | 2 | 0.00 | **cut** | math curiosity |
| `TestVetoPool.test_config_pool_five_and_three` | 3 | 0.01 | **cut** | pool config detail |
| `TestVetoPool.test_display_percent_largest_remainder` | 6 | 0.00 | keep | percentages on the page sum to 100 |
| `TestVetoPool.test_five_map_pool` | 5 | 0.01 | keep | small pools work |
| `TestVetoPool.test_large_pool` | 3 | 0.01 | **cut** | pool detail |
| `TestVetoPool.test_map_win_chances_keep_veto_shape_when_series_weight_is_off` | 3 | 0.01 | **cut** | one config interaction |
| `TestVetoPool.test_permaban_honored` | 5 | 0.01 | keep | permaban respected |
| `TestVetoPool.test_reported_probability_sets_sum_to_100` | 4 | 0.01 | **cut** | overlaps display_percent |
| `TestVetoPool.test_series_probs_helper` | 3 | 0.00 | **cut** | helper; covered by coherence tests |
| `TestVetoPool.test_small_pool_raises` | 4 | 0.00 | **cut** | error path |

### `tests/test_refresh.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestMatchWindows.test_finished_matches_never_count` | 4 | 0.00 | **cut** | filter |
| `TestMatchWindows.test_live_titles_only_returns_tournaments_in_a_window` | 5 | 0.00 | keep | which pages get refreshed |
| `TestMatchWindows.test_match_with_a_date_but_no_time_counts_all_that_day` | 4 | 0.00 | **cut** | edge case |
| `TestMatchWindows.test_match_with_a_map_on_the_page_keeps_asking_longer` | 5 | 0.00 | keep | long matches still get their result |
| `TestMatchWindows.test_overdue_matches_lists_missing_results` | 6 | 0.00 | keep | overdue results surface |
| `TestMatchWindows.test_quiet_hours_do_not_ask` | 6 | 0.00 | keep | no requests when nothing is on |
| `TestMatchWindows.test_time_zone_offsets_are_respected` | 6 | 0.00 | keep | time zones are a real source of misses |
| `TestMatchWindows.test_window_opens_before_and_closes_after` | 7 | 0.00 | keep | results get fetched while a match runs |
| `TestOutageClock.test_check_status_ok_and_missing_file` | 4 | 0.00 | **cut** | edge case |
| `TestOutageClock.test_check_status_waits_before_failing` | 7 | 0.00 | keep | no red run (and email) every 10 minutes |
| `TestOutageClock.test_live_refresh_does_not_wait_between_tries` | 5 | 0.00 | keep | live run doesn't hold the queue |
| `TestOutageClock.test_outage_end_clears_the_clock` | 5 | 0.00 | keep | outage clock |
| `TestOutageClock.test_stale_since_is_kept_while_the_outage_lasts` | 6 | 0.00 | keep | outage clock |
| `TestRefreshReliability.test_a_fresh_refusal_heals_without_failing` | 6 | 0.01 | keep | transient refusal stays green |
| `TestRefreshReliability.test_a_refusal_that_lasts_fails` | 6 | 0.05 | keep | a real outage goes red |
| `TestRefreshReliability.test_daily_refresh_fetches_live_pages_first_and_alone` | 4 | 0.00 | **cut** | request ordering from one incident |
| `TestStaleServed.test_fresh_fetch_is_not_reported` | 4 | 0.02 | **cut** | inverse of the above |
| `TestStaleServed.test_stale_live_picks_only_live_pages` | 3 | 0.00 | **cut** | filter detail |
| `TestStaleServed.test_status_file_written_only_on_change` | 4 | 0.01 | **cut** | commit churn |
| `TestStaleServed.test_throttled_refresh_is_reported_not_hidden` | 8 | 0.00 | keep | stale data is never passed off as fresh |
| `TestValidate.test_live_page_behind_is_detected` | 6 | 0.00 | keep | validator sees a stale live page |
| `TestValidate.test_site_hash_is_read_from_the_page` | 5 | 0.00 | keep | validator reads the deployed version |

### `tests/test_roster_flags.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `DisplayOnly.test_bundle_field_is_optional` | 3 | 0.00 | **cut** | page tolerates a missing field |
| `DisplayOnly.test_engine_never_reads_flags` | 8 | 0.00 | keep | your hard rule: roster never enters the probability |
| `EventStandins.test_finished_series_needs_a_dated_lineup_before_its_day` | 4 | 0.00 | **cut** | stand-in flag timing |
| `EventStandins.test_no_duplicate_change_line_for_a_listed_standin` | 2 | 0.00 | **cut** | duplicate line on a card |
| `EventStandins.test_unplayed_series_uses_the_list` | 4 | 0.00 | **cut** | stand-in flag |
| `LineupChange.test_display_names` | 2 | 0.00 | **cut** | display strings |
| `LineupChange.test_expires_after_max_days` | 3 | 0.00 | **cut** | expiry detail |
| `LineupChange.test_expires_after_recent_series` | 3 | 0.00 | **cut** | expiry detail |
| `LineupChange.test_future_rows_cannot_change_a_day` | 6 | 0.00 | keep | scramble check (overlaps point_in_time) |
| `LineupChange.test_hand_entered_move_before_any_series` | 3 | 0.00 | **cut** | one override case |
| `LineupChange.test_point_in_time` | 6 | 0.00 | keep | flags don't read the future |
| `LineupChange.test_series_without_published_lineup_still_count` | 3 | 0.00 | **cut** | expiry detail |
| `LineupChange.test_single_new_player_below_threshold` | 2 | 0.00 | **cut** | threshold detail |
| `LineupChange.test_too_little_history_is_not_a_change` | 2 | 0.00 | **cut** | edge case |
| `Overrides.test_stand_in_override_point_in_time` | 4 | 0.00 | **cut** | override timing |
| `Thresholds.test_named_and_reused` | 2 | 0.00 | **cut** | code-style check (no magic numbers) |

### `tests/test_roster_freshness.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestFreshnessCheck.test_current_data_passes` | 7 | 0.00 | keep | no false red |
| `TestFreshnessCheck.test_out_of_scope_team_is_not_checked` | 3 | 0.00 | **cut** | scope edge case |
| `TestFreshnessCheck.test_site_roster_behind_fails` | 6 | 0.00 | keep | site roster behind detected |
| `TestFreshnessCheck.test_stale_lineup_card_fails` | 8 | 0.00 | keep | the MongolZ failure mode fires |
| `TestFreshnessCheck.test_team_with_no_liquipedia_page` | 5 | 0.00 | keep | PRIVATE case (overlaps SLA test) |
| `TestFreshnessCheck.test_unverified_page_fails_after_sla` | 7 | 0.00 | keep | SLA enforcement |
| `TestFreshnessCheck.test_upstream_move_not_ingested_fails` | 7 | 0.00 | keep | upstream move detected |
| `TestRosterStatePointInTime.test_five_on_follows_the_dates` | 6 | 0.00 | keep | roster state is point-in-time |
| `TestRosterStatePointInTime.test_together_counts_only_earlier_series_of_this_five` | 5 | 0.00 | keep | together count is point-in-time |

### `tests/test_roster_overrides.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `CheckScript.test_clean_file_and_structural_errors` | 3 | 0.00 | **cut** | checker edge cases |
| `CheckScript.test_committed_file_is_valid_list` | 8 | 0.00 | keep | the real overrides file parses: a bad hand edit fails here |
| `CheckScript.test_lists_misspelled_players_and_teams` | 5 | 0.00 | keep | typo checker works |
| `DateCutoff.test_applies_from_date_forward_only` | 7 | 0.00 | keep | your manual moves apply from their date |
| `DateCutoff.test_empty_overrides_change_nothing` | 5 | 0.00 | keep | no-op default |
| `DateCutoff.test_move_known_before_team_plays` | 4 | 0.00 | **cut** | edge case |
| `DateCutoff.test_override_wins_over_valve_only_for_that_team` | 5 | 0.00 | keep | scope of an override |
| `DateCutoff.test_parse_rejects_malformed` | 5 | 0.00 | keep | bad entries rejected |
| `DateCutoff.test_players_normalised_lowercase` | 3 | 0.00 | **cut** | normalisation |
| `DateCutoff.test_roster_change_vs_stand_in_flags` | 4 | 0.00 | **cut** | flag kind |
| `DateCutoff.test_until_ends_override` | 4 | 0.00 | **cut** | end date |
| `Leakage.test_canary_override_before_D_is_visible` | 3 | 0.00 | **cut** | inverse of the above |
| `Leakage.test_history_rows_before_D_unchanged_by_later_override` | 4 | 0.00 | **cut** | overlaps the leakage test |
| `Leakage.test_override_at_or_after_D_cannot_change_day_D` | 7 | 0.00 | keep | leakage rule |

### `tests/test_site_inputs.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestReportFreshnessCheck.test_a_missing_report_fails` | 4 | 0.00 | **cut** | edge case |
| `TestReportFreshnessCheck.test_a_report_behind_the_data_fails` | 6 | 0.01 | keep | stale reports go red |
| `TestReportFreshnessCheck.test_current_reports_pass` | 4 | 0.01 | **cut** | validator check E happy path |
| `TestSiteInputs.test_every_input_has_a_declared_refresher` | 7 | 0.00 | keep | no site input silently goes stale |
| `TestSiteInputs.test_new_report_steps_run_in_the_daily_refresh` | 3 | 0.00 | **cut** | covered by the test above |
| `TestSiteInputs.test_refresh_owners_are_called_by_the_refresh` | 7 | 0.00 | keep | the refresher really runs |
| `TestSiteInputs.test_the_build_is_followed_through_its_imports` | 4 | 0.00 | **cut** | meta-test of the scanner |

### `tests/test_stats_build.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `StatsBuildTest.test_deterministic` | 4 | 0.00 | **cut** | determinism |
| `StatsBuildTest.test_elo_rank_history_and_recent` | 3 | 0.00 | **cut** | display detail |
| `StatsBuildTest.test_elo_rank_leaves_out_idle_teams` | 4 | 0.00 | **cut** | ranking rule |
| `StatsBuildTest.test_eras_keep_a_one_series_stand_in` | 2 | 0.00 | **cut** | one display edge case |
| `StatsBuildTest.test_player_team_history` | 3 | 0.00 | **cut** | display detail |
| `StatsBuildTest.test_records_and_streaks` | 5 | 0.00 | keep | Stats page counts |
| `StatsBuildTest.test_side_helper_is_symmetric` | 2 | 0.00 | **cut** | helper symmetry |
| `StatsBuildTest.test_side_round_math` | 4 | 0.00 | **cut** | CT/T round arithmetic |

### `tests/test_tenure.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TenureTest.test_one_new_player_resets_four_of_ten_pairs` | 2 | 0.00 | **cut** | arithmetic of a rejected feature |
| `TenureTest.test_run_at_the_start_of_the_data_is_not_guessed` | 2 | 0.00 | **cut** | edge case |
| `TenureTest.test_same_day_row_not_read` | 4 | 0.00 | **cut** | point-in-time |
| `TenureTest.test_squad_spell_joined_after_day_is_ignored` | 3 | 0.00 | **cut** | edge case |
| `TenureTest.test_stale_lineup_is_unknown` | 3 | 0.00 | **cut** | edge case |
| `TenureTest.test_unknown_is_neutral` | 3 | 0.00 | **cut** | edge case |
| `TenureTest.test_unpublished_rows_are_invisible_in_a_backtest` | 5 | 0.00 | keep | point-in-time (feature failed validation; display only) |

### `tests/test_track_record.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestEloBaseline.test_grid_predictions_do_not_carry_it` | 2 | 0.02 | **cut** | field presence |
| `TestEloBaseline.test_match_call_carries_point_in_time_elo_expectation` | 6 | 0.03 | keep | the track record's baseline doesn't leak |
| `TestMatchIds.test_clashing_prefixes_get_full_slugs_others_untouched` | 6 | 0.00 | keep | two events never share a match id on the page |
| `TestMatchIds.test_identical_slugs_fall_back_to_start_date` | 4 | 0.00 | **cut** | same, edge case |
| `TestMatchIds.test_no_clash_no_change` | 3 | 0.00 | **cut** | inverse case |
| `TestTrackPayload.test_backtest_block_only_for_matching_fit_date` | 3 | 0.00 | **cut** | payload wiring |
| `TestTrackPayload.test_buckets_and_rule_come_from_walkforward` | 4 | 0.00 | **cut** | payload wiring |

### `tests/test_veto.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestExclusion.test_i2_exact_zero` | 6 | 0.08 | keep | a team never picks a map it excludes |
| `TestExclusion.test_mask_exhausted_lifts_and_warns` | 3 | 0.00 | **cut** | mask edge case |
| `TestExclusion.test_one_play_removes_the_mask` | 3 | 0.00 | **cut** | mask detail |
| `TestFormatAndConservation.test_default_format_matches_point_rules` | 4 | 0.00 | **cut** | format default |
| `TestFormatAndConservation.test_i1_i3_i5_enumeration` | 8 | 2.71 | keep | veto probabilities conserve over every format (2.7 s) |
| `TestFormatAndConservation.test_raise_on_nonconservation` | 3 | 0.03 | **cut** | tests the assertion |
| `TestI0NoEntityLiterals.test_predictor_veto_paths` | 2 | 0.27 | **cut** | code-style grep |
| `TestI0NoEntityLiterals.test_scanner_has_teeth` | 1 | 0.00 | **cut** | tests the grep |
| `TestI0NoEntityLiterals.test_veto_module` | 3 | 0.16 | **cut** | code-style grep (no team names in code) |
| `TestI13Nesting.test_nesting` | 3 | 2.78 | **cut** | refactor-equivalence proof (2.8 s) |
| `TestOct9Fixtures.test_r1_1win_dust2` | 2 | 0.00 | **cut** | one Oct-9 match |
| `TestOct9Fixtures.test_r2_parivision` | 2 | 0.02 | **cut** | one Oct-9 match |
| `TestOct9Fixtures.test_r3_furia_mouz_pick_better_than_uniform` | 2 | 0.00 | **cut** | one Oct-9 match |
| `TestOct9Fixtures.test_r3_lookahead_wasted_ban` | 2 | 0.00 | **cut** | one Oct-9 match |
| `TestPredictContract.test_i11_deterministic` | 6 | 0.43 | keep | determinism the veto cache relies on |
| `TestPredictContract.test_i12_keys_superset_and_point_mode` | 4 | 0.05 | **cut** | output keys |
| `TestPredictContract.test_i6_p_a_identical` | 6 | 0.70 | keep | dist mode doesn't change the shipped win chance |
| `TestPredictContract.test_i7_scorelines` | 4 | 0.50 | **cut** | dist mode scorelines |
| `TestPredictContract.test_i9_blend_inputs_do_not_move_the_veto` | 4 | 0.12 | **cut** | input separation |
| `TestPredictContract.test_large_pool_falls_back_to_point_with_warning` | 3 | 0.01 | **cut** | edge case |
| `TestPredictContract.test_veto_prefix_conditions_and_updates_starter` | 3 | 0.05 | **cut** | live-veto detail |
| `TestSymmetryAndPreferences.test_cold_start_warnings` | 3 | 0.04 | **cut** | warning text |
| `TestSymmetryAndPreferences.test_i10_swap_mirrors` | 6 | 0.54 | keep | swapping teams mirrors the veto |
| `TestSymmetryAndPreferences.test_i14_weak_both_cold_is_most_diffuse` | 2 | 0.29 | **cut** | holds by construction (says so) |
| `TestSymmetryAndPreferences.test_i8_preferences_do_not_depend_on_the_opponent` | 3 | 0.00 | **cut** | model property |

### `tests/test_veto_cache.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestFile.test_bad_files_are_ignored_not_fatal` | 7 | 0.02 | keep | a corrupt cache never breaks the build |
| `TestFile.test_disabled_reads_and_writes_nothing` | 3 | 0.01 | **cut** | switch |
| `TestFile.test_malformed_entry_is_a_miss` | 4 | 0.00 | **cut** | overlaps the above |
| `TestFile.test_prune_and_atomic` | 4 | 0.04 | **cut** | file maintenance |
| `TestFingerprint.test_changes_with_config_entries` | 8 | 0.05 | keep | a CONFIG change invalidates the cache |
| `TestFingerprint.test_changes_with_veto_source_and_formats` | 6 | 0.03 | keep | a code change invalidates the cache |
| `TestFingerprint.test_line_endings_do_not_matter` | 3 | 0.01 | **cut** | Windows/Linux line endings |
| `TestFingerprint.test_stable` | 4 | 0.01 | **cut** | stable fingerprint |
| `TestKeyCoverage.test_each_keyed_field_changes_the_key` | 7 | 0.00 | keep | cache key sensitivity |
| `TestKeyCoverage.test_engine_reads_only_keyed_fields` | 9 | 0.08 | keep | a stale cache hit would put a wrong veto on the site |
| `TestKeyCoverage.test_non_list_prefix_is_ignored_like_the_engine` | 2 | 0.02 | **cut** | edge case |
| `TestKeyCoverage.test_unkeyed_fields_change_neither_key_nor_output` | 4 | 0.16 | **cut** | inverse of the above |
| `TestKeyCoverage.test_unserialisable_input_is_never_cached` | 4 | 0.00 | **cut** | edge case |
| `TestRoundTrip.test_hit_encodes_exactly_like_a_recompute` | 8 | 0.12 | keep | a cache hit equals a recompute |
| `TestRoundTrip.test_quantiser_matches_vd_encode_for_all_thousandths` | 3 | 0.01 | **cut** | encoder exhaustive check |
| `TestRunVdist.test_cold_warm_and_disabled_agree` | 7 | 0.16 | keep | cache on/off give the same site |

### `tests/test_viewer_veto.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `TestVetoDist.test_cold_start_flags` | 2 | 0.03 | **cut** | flag field |
| `TestVetoDist.test_event_pool_overrides_only_when_usable` | 4 | 0.00 | **cut** | pool override |
| `TestVetoDist.test_permaban_suffix_is_not_part_of_the_map` | 4 | 0.01 | **cut** | one parsing quirk |
| `TestVetoDist.test_round_trip_and_conservation` | 5 | 0.03 | keep | page veto encoding |
| `TestVetoDist.test_small_pool_is_left_out_not_raised` | 5 | 0.00 | keep | small pool doesn't break the build |

### `tests/test_vrs_divergence.py`

| Test | Score | Time (s) | Verdict | Why |
|---|---|---|---|---|
| `Flags.test_matchup_favourite_far_below_on_vrs` | 3 | 0.00 | **cut** | advisory build warning |
| `Flags.test_no_table_published_yet` | 3 | 0.00 | **cut** | advisory: no data doesn't crash |
| `Flags.test_quiet_when_both_agree` | 3 | 0.00 | **cut** | advisory build warning |
| `Flags.test_rank_gap` | 2 | 0.00 | **cut** | advisory build warning |
| `Flags.test_stale_rating` | 2 | 0.00 | **cut** | advisory build warning |
| `MongolzBigRegression.test_trips_the_matchup_flag` | 2 | 0.27 | **cut** | one past match on live data |
