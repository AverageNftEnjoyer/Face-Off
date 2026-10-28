-- 0012: a prediction leaves `open` once (docs/security/11-race-condition.md).
-- The contract (ledger_contract.TRANSITIONS) allows one transition out of open, to scored,
-- superseded or void, and all three are final. Two writers deciding the same transition at the same
-- time (a laptop run during a refresh) could each append a score or status line: the chain stays
-- valid, but materialize then fails ("cannot go scored -> scored") on every read, and the append-only
-- triggers forbid deleting the extra line. This index makes the second line impossible: its insert
-- fails and its transaction rolls back. Checked before adding: no prediction had two such lines.
-- checks/ledger_verify.py asserts the index exists and is valid.
CREATE UNIQUE INDEX prediction_ledger_one_transition ON prediction_ledger (prediction_id)
    WHERE kind IN ('score', 'status');
