#!/usr/bin/env python3
"""
context_contract.py -- the frozen contracts of the context plane (Phase 0).

The context plane holds B-tier and lower series (the Postgres context store,
context/context_store.py, built from data/matches_lower.json). THE WALL: context data may decide
whether a pick is published and what context is shown; it never moves a
rating, a probability or a pick's direction. docs/architecture/ has the
design and ADR-001..003; checks/context_wall.py enforces the wall.

Changing anything here needs an ADR and a version decision (ADR-003):
  STORE_SCHEMA      the canonical record (5.1); a new required field or a
                    changed meaning is a new schema
  API_VERSION       the Context API (5.2): additive changes bump the minor,
                    a removed or changed field bumps the major
"""

STORE_SCHEMA = 1
API_VERSION = "1.0"

# Tiers the context plane holds: B-tier events and the qualifiers / gap series of
# S/A events. A record of any other tier is never ingested and is purged from the store.
TIERS = ("S", "A", "B")

# 5.1 canonical record
ENVIRONMENTS = ("lan", "online", "unknown")
LINEUP_SOURCES = ("match", "roster_asof", "missing")
RECORD_FIELDS = ("match_id", "date", "event", "event_page", "tier", "kind", "environment",
                 "teams", "winner", "best_of", "maps", "lineups", "lineage")
LINEAGE_FIELDS = ("source_page", "retrieved_at", "env_page", "rev")

# Liquipedia's tournament infobox |type= -> environment (ADR-002). Anything
# else (Online/Offline, Hybrid, blank, no page) is "unknown": never inferred.
INFOBOX_TYPE = {"offline": "lan", "online": "online"}

# 5.2: profile dq_flags that are insufficient-data evidence for the gate
# (ADR-003: unknown is a result, not zero)
INSUFFICIENT_DATA_FLAGS = ("roster_unknown", "no_history", "context_unavailable")

# Phase 3 rollout: one flag per consumer, all off (shadow mode: ingestion and
# the API run, nothing reads them). Turn one on only under its own ship gate.
CONSUMERS = {"gate": False, "presentation": True, "notes": False,   # presentation: context_export (site data files)
             "ledger": True}   # ledger: the prediction ledger records context features beside each call (never an input)

# modules OUTSIDE context/ allowed to import context_api (checks/context_wall.py,
# V2). Empty in shadow mode: a consumer is added here in the change that wires
# it, behind its CONSUMERS flag.
SANCTIONED_CONSUMERS = frozenset({"context_freshness",   # checks/context_freshness.py (docs/architecture/context-site-contract.md)
                                  "ledger_record"})      # ledger/ledger_record.py (docs/architecture/prediction-ledger.md)
# modules outside context/ allowed to import context_store: only the wall
# check (V1 swaps the store for a mutated copy). Inside context/ the API and
# ingestion read it; everything else goes through context_api.
STORE_READERS = frozenset({"context_wall"})
# folders whose modules may not import anything from the context plane
RATED_DIRS = ("model", "evaluation")


def enabled(consumer):
    """Is a Phase 3 consumer switched on? FACEOFF_CONTEXT_<NAME>=1 turns one on
    for a local trial without editing CONSUMERS."""
    import os
    v = os.environ.get("FACEOFF_CONTEXT_" + consumer.upper())
    return (v == "1") if v is not None else CONSUMERS.get(consumer, False)


def insufficient_data(profile):
    """The insufficient-data reasons in a team_context_profile() (empty when none)."""
    return [f for f in (profile or {}).get("dq_flags", []) if f in INSUFFICIENT_DATA_FLAGS]


def check_record(r):
    """Problems with one canonical record ([] when it meets 5.1)."""
    bad = [f"missing {f}" for f in RECORD_FIELDS if f not in r]
    if bad:
        return bad
    if r["environment"] not in ENVIRONMENTS:
        bad.append(f"environment {r['environment']!r}")
    if len(r["teams"]) != 2 or r["teams"][0] == r["teams"][1]:
        bad.append("teams")
    for t in r["teams"]:
        lu = r["lineups"].get(t)
        if not lu or lu.get("source") not in LINEUP_SOURCES:
            bad.append(f"lineup source for {t}")
        elif (lu["source"] == "missing") != (not lu.get("players")):
            bad.append(f"lineup players for {t}")
    lin = r["lineage"]
    bad += [f"lineage {f}" for f in LINEAGE_FIELDS if f not in lin]
    if not lin.get("source_page"):
        bad.append("lineage source_page")
    return bad
