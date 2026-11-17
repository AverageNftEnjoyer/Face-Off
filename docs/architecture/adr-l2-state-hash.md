# ADR-L2: The state hash and the state-purity audit

Status: accepted, 2026-10-22 (Stage 1, Prediction Ledger & Live Scoring).
Contract: `docs/architecture/prediction-ledger.md`.

## Context

The Non-Repetition Principle says a prediction is a pure function of system
state at prediction time:
- if two teams meet ten times, each meeting is priced from the state that
  exists then;
- the system must show which inputs changed between meetings;
- no pairwise cache may sit anywhere in the prediction path.

Checking this needs three things: a definition of "state", a hash of it, and
rules for when "same probability" is a defect.

The prediction path today has no pairwise cache:
- `viewer/build_viewer.py` `predict()` calls `predictor.predict_match` once
  per match, on an input built by `backtest.History.features` for that day;
- the caches on the path are keyed by date (`backtest` pool and rate caches),
  by veto state inside one call (`veto.VetoOrchestrator.memo`), or by content
  (`viewer/veto_cache.py`, the veto-relevant input fields);
- none of these caches is keyed by the pair of teams.

## Decision

**The snapshot.** `state_snapshot` holds three things.

1. `engine_input`: the exact dict `predict_match` read for the published call,
   as a JSON copy, captured in `build_viewer.predict(keep=...)`. It holds
   everything the probability depends on:
   - both teams' ratings and form (30-day, last-5, opponent strength,
     volatility);
   - map records (Elo-adjusted and raw counts), the map pool and veto
     evidence;
   - head-to-head, permabans, stakes;
   - roster flags (stand-in, missing IGL).

   Given this input and the model (`model_version`), the probability is
   determined. The ledger proves this at record time, and the verify pass
   proves it again.
2. `teams.{a,b}`: what the engine does not read, recorded beside it:
   - the VRS standing from the newest snapshot published before the state
     day (`model/vrs_ref.py`);
   - the active five, from the Context API's `roster_together`.
3. `context.{a,b}`: the context features exactly as the Context API returns
   them, as of the state day:
   - `coverage(team, 90)`;
   - `roster_together(team)`;
   - `team_context_profile(team)`.

   These are recorded, never read by the model (ADR-001).

Plus `state_day`, the day the state is as of: `min(match day, site day)`.

**The hashes.**
- `state_hash` is sha256 of the canonical JSON of the whole snapshot.
- `input_hash` is sha256 of the canonical `engine_input` alone.
- `model_key` is the sha256 of `model/predictor.py` + `model/veto.py`, plus
  the sha256 of `predictor.CONFIG`.
- `model_version` also carries the git HEAD for reference. It is not part of
  the key, because every data commit moves HEAD.

**Audit classes** (`ledger/ledger_audit.py`):
- The auditor walks every pairing with more than one entry: re-publishes and
  later meetings, in publish order.
- It compares probabilities at full precision for one team of the pairing.
  When both entries list the teams in the same order, it compares the stored
  `prob_a` itself.

| state_hash | engine input | probability | class | flag |
|---|---|---|---|---|
| same | same | same | identical_state | no (legitimate) |
| same | same | differs, other model | model_changed | no |
| same | same | differs, same model | nondeterministic | **yes, defect** |
| differs | differs | differs | healthy | no |
| differs | differs | same | ignored_state | **yes, defect** |
| differs | same | same | outside_model | **yes**, standing disposition by part |
| differs | same | differs, same model | nondeterministic | **yes, defect** |

**Standing dispositions** (written here, applied by the auditor). An
`outside_model` flag means the state moved only outside the engine input, so
the probability rightly stayed put:
- **context:** the wall (ADR-001). Context may never move a probability, so
  "same" is the required outcome.
- **vrs:** VRS is a reference signal only, never a model input.
- **five:** the active five changed without a stand-in or missing-IGL flag.
  Squad changes enter the model only through those flags; tenure failed its
  held-out test (`insights/tenure.py`).
- **state_day:** the state's day moved, but nothing the engine reads changed.

An `outside_model` flag on a part not listed here gets no standing
disposition. Neither does any `ignored_state` or `nondeterministic` flag.
Each of those needs a written disposition in `data/ledger_dispositions.json`:

```
{"<flag id>": {"disposition": "...", "by": "...", "date": "YYYY-MM-DD"}}
```

`data/ledger_audit.json` lists the flags still undispositioned.

## Consequences

**A pairwise cache is caught twice:**
- At record time, the cached probability does not follow from the new engine
  input, so the recorder refuses the entry and names it.
- Had it been recorded, the audit would flag it as `ignored_state`.

`tests/test_prediction_ledger.py` L3 shows both.

**Context changes trigger new entries.** A change in context features (a
B-tier result, the store's refresh date) is a state change, so the call is
re-recorded and the old entry superseded. The audit then explains the step
as `outside_model` / context. This is the price of recording the context
"exactly as read".

**Bit-identical changes are flagged.** Two calls with different engine inputs
whose probabilities are bit-identical are flagged even if the difference is
immaterial (for example, a map record on a map outside the pool). Each such
flag needs a written disposition, which is the point.
