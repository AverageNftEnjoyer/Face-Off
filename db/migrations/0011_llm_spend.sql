-- 0011: what each AI call cost, one insert-only row per call (docs/security/08-sms-pumping.md,
-- 11-race-condition.md). The monthly budgets of collectors/notes_fetch.py and
-- collectors/notes_summarize.py were summed from two JSONL logs published through datasync; when
-- two workflows ran at once, the run that lost the publish dropped its log line, so the month's
-- spend was undercounted and the cap could be passed without being seen. A row per call is
-- inserted as soon as the call returns, so no run can lose another's spend.
--
-- Growth: one row per OpenAI call, ~50 a day (~18k a year, ~2 MB); never updated or deleted.
-- Read: one SUM per run over the current month (index below), never the whole table.
CREATE TABLE llm_spend (
    spend_id      bigserial PRIMARY KEY,
    scope         text NOT NULL CHECK (scope IN ('notes_fetch', 'notes_summarize')),
    mode          text NOT NULL,                       -- 'live' (a dry run never spends, never writes)
    run_at        timestamptz NOT NULL,                -- the run's start: its calendar month is the budget's
    model         text NOT NULL,
    input_tokens  integer NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens integer NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    tool_calls    integer NOT NULL DEFAULT 0 CHECK (tool_calls >= 0),
    usd           numeric(12, 6) NOT NULL CHECK (usd >= 0),
    workflow_run  text,                                -- GITHUB_RUN_ID when run by a workflow
    recorded_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX llm_spend_month ON llm_spend (scope, mode, run_at);
