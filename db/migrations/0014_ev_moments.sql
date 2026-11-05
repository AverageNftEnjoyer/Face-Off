-- 0014: the per-play ratings' learning record (owner decision 2026-11-04; docs/research/ev-program-2026-11-04.md).
-- The live engine (engine/live_state.py record_moments) writes one row per side of a match's series market at a fixed
-- grid of moments, passes included: T-6 h, T-1 h, T-5 min; the first moment of each in-play situation; the first time
-- each dip rung is reached; and the moment an alert posts. Written in the engine's database cycle through its queue,
-- never per request. The row carries everything a later refit needs to rebuild the estimate (mid, baseline, close,
-- published call, focus, table_version); outcomes are NOT here: the refit, a separate later step, settles them by
-- match_key. Keeps all history (owner: no fade).
--
-- Growth: per match: about 6 moments x 2 sides, at most ~30 x 2; ~60 tracked BO3s a month gives ~750 rows a month
-- (~250 KB, ~3 MB a year). Never updated or deleted. Read by people and the later refit, never per request.
CREATE TABLE ev_moments (
    moment_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    match_key      text NOT NULL,
    moment         text NOT NULL,                        -- pre_6h, pre_1h, pre_5m, t1_5, t2_5, map2_10, alert_map2_a, ...
    observed_at    timestamptz NOT NULL,
    side           text NOT NULL CHECK (side IN ('a', 'b')),
    focus          text CHECK (focus IN ('a', 'b')),     -- the team the table's row was oriented to
    sit            text NOT NULL,                        -- pre, after_m1, dog_won_m1, map2, decider, decider_dip, map1_dip, market
    rung           double precision,                     -- dip rung reached, when the situation has one
    bo             smallint,
    dog            boolean,                              -- the focus team was the pre-match underdog
    mid            double precision,
    bid            double precision,
    ask            double precision,                     -- before the fee
    fee_rate       double precision,
    spread         double precision,
    ask_depth_usd  double precision,
    baseline       double precision,                     -- the focus team's price the dip is measured from
    pre_close      double precision,                     -- this side's last price before the start
    model_prob     double precision,                     -- this side's published chance and range, when there is a call
    model_lo       double precision,
    model_hi       double precision,
    table_version  text NOT NULL,
    estimate       double precision,                     -- null: no estimate at this moment
    low            double precision,
    high           double precision,
    limit_central  double precision,                     -- limit_now before the cap at the ask, before the fee
    limit_strict   double precision,
    limit_hold     double precision,                     -- live_ev.limit: does any price hold up? never shown
    rating         text NOT NULL CHECK (rating IN ('red', 'amber', 'green')),
    quality        boolean NOT NULL,                     -- the price passed the alerts' spread, depth and staleness test
    posted         boolean NOT NULL,                     -- an alert had posted for this match, side and situation
    written_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (match_key, moment, side)
);
CREATE INDEX ev_moments_at ON ev_moments (observed_at);
