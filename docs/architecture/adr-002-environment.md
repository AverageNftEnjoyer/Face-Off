# ADR-002: Environment taxonomy (lan / online / unknown), no inference

Status: accepted, 2026-10-21.

## Decision

Every context record has `environment` ∈ {`lan`, `online`, `unknown`}. The
value is read from the `|type=` field of the Liquipedia tournament infobox:

| infobox `type` | environment |
|---|---|
| `Offline` | `lan` |
| `Online` | `online` |
| anything else: `Online/Offline`, `Hybrid`, blank, or no cached page | `unknown` |

The field is read from the record's own event page first. If that page has no
`type`, ingestion reads the nearest ancestor page that has one: a stage page
such as `Cup/Stage 1` usually carries no infobox type, and its event page
`Cup` does. A hybrid ancestor gives `unknown`; a stage of a hybrid event is
never resolved to either side. The page the value came from is stored as
`lineage.env_page`.

## Never inferred

The environment is never guessed from:
- the event name ("LAN", "Online", "Finals");
- the prize pool or the tier;
- the location;
- the teams' regions;
- what a team "usually" plays.

`unknown` is a value that consumers must handle; it is never a default that
gets filled in.

## Measured (2026-10-21)

- 8,318 records: online 6,714, lan 1,493, unknown 111. That is 98.7%
  resolved.
- 7,828 values came from the record's own page and 666 from an ancestor page.
- All 111 unknowns come from three hybrid events: Odyssey Cup 2025 Brazil,
  Odyssey Cup 2026 Brazil, and T-esports Championship Season 4.
- Rated event pages are resolved the same way. The store's `envs` holds every
  page of both planes, so `map_depth` can split rated maps by environment.
