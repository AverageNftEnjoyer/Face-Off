# ADR-003: Context API versioning and unknown as a contract

Status: accepted, 2026-10-21.

## Versioning

`context_contract.API_VERSION` is `major.minor`, and v1 is `"1.0"`.

| Change | Version |
|---|---|
| Add a field, a function, an optional argument or a flag value | minor (1.0 → 1.1) |
| Remove or rename a field, or change a field's meaning, unit or point-in-time rule | major (→ 2.0) |

A major change keeps the old version available until every sanctioned
consumer has moved to the new one.

`context_contract.STORE_SCHEMA` (the canonical record) is versioned separately.
`context_store.load()` refuses a file whose schema it does not know. A consumer
then sees a degraded API, never misread data.

Any change to either version starts with an ADR in this folder.

## Unknown is a result

Some questions have no answer in the data. The clearest case is PRIVATE, 1win
Private Club's undisclosed team: it has no Liquipedia team page and no squad
history. For questions like that the API returns `status: "unknown"`, and the
counts are `None`. They are never `0`.

- `0` means "we know they have played nothing together".
- `None` means "we cannot know".

A consumer that turns `None` into `0` is wrong under this contract.

`team_context_profile().dq_flags` carries the reasons. Those in
`INSUFFICIENT_DATA_FLAGS` (`roster_unknown`, `no_history`,
`context_unavailable`) are insufficient-data evidence for the gate.
`context_contract.insufficient_data(profile)` returns them.

## Point-in-time

Every function takes `as_of`, a day that defaults to today. The answer is the
one that would have been given for a match on that day:
- results count when they are dated before `as_of`;
- squad moves count when they are dated on or before `as_of`, the same rule
  `roster_state` uses.

Liquipedia participant lists are pre-match facts about an event, under the
cutoff rule in `evaluation/leakage_check.py`.

## Frozen v1 additions

These were added relative to the directive's sketch, when the contract was
frozen:
- `by_environment` includes `unknown`;
- `roster_together` returns `five` and, when the status is unknown, `reason`;
- `coverage` takes `window` in days, default 90;
- a lineup may list 6 players when the event page registered a sixth.
