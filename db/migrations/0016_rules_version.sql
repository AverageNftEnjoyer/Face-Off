-- 0016: the rating rules version on every logged moment and alert (owner decision 2026-11-10, the rules learning loop;
-- docs/live-edge/plays-record.md). rules_version = engine/live_ev.rules_version(table): the table's table_version plus
-- a hash of every threshold that decides a rating or a post (z, min / max ask, fee rate, the +points bar, max spread,
-- min depth), e.g. '2026-11-04.1+3f9a0c2e'. The plays record and the refit (ledger/ev_refit.py) split by it.
--
-- Nullable, no default: rows written before this migration keep NULL (their table_version still says which table;
-- the thresholds then were the code's constants). The engine writes the column only once it exists
-- (queries._has_column), so this migration can land before or after the engine redeploy. Applied by the daily
-- refresh's existing migrate step (owner login); no new step.
-- Growth: one short text per row of tables that already grow per moment / per alert (~10 bytes a row).

ALTER TABLE ev_moments ADD COLUMN IF NOT EXISTS rules_version text;
ALTER TABLE edge_alerts ADD COLUMN IF NOT EXISTS rules_version text;
