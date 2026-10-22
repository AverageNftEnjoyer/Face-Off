#!/usr/bin/env python3
"""
champion.py -- the champion's configuration (Stage 3, ADR-L6,
docs/architecture/adr-l6-champion-challenger.md): which predictor config the
publish path runs, and the variant registry that names every config ever
admitted. The engine's code is untouched: a variant is a named delta over
predictor.CONFIG, its identity the hash of its full effective config.

Two data files (written by ledger/ledger_cc.py: the admission CLI and the
promotion controller, never by hand edits of code):
  data/cc_registry.json  {"schema": 1, "variants": [variant, ...], "banned": [config_hash, ...]}
      variant  {variant_id, description, delta, config (the full effective
               config, kept forever), config_hash, status, role, admitted_at,
               activated_at, decided_at, decision, history: [{at, status, role, why}]}
      status   queued | active | promoted | rejected | retired  (role
               challenger | incumbent-shadow while active; champion while promoted)
  data/cc_champion.json  {"schema": 1, "in_force": n, "versions": [{version,
               variant_id, config_hash, at, decision}], "rollback": text}
Champion version 0 is the repo's production default (predictor.CONFIG as the
code defines it), built in: it needs no file. Rollback of a promotion = set
"in_force" back to the previous version (one config change).

A legal delta changes only knobs predictor.CONFIG already has, keeping each
one's type (a dict knob keeps its keys); "map_pool" is not one (predictor.MAPS
aliases the list object). The feature builder's constants (model/backtest.py)
are code and change the engine input, so they are never a delta: a challenger
reads the champion's input snapshot unchanged.

in_force() degrades, loudly, never to a crash: a missing pointer is version 0;
a corrupt pointer or registry, or a pointer naming a variant the registry does
not hold with that hash, publishes the production default with an ::error:: line.
"""
import copy
import hashlib
import json
import os
import sys
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import predictor  # noqa: E402

REGISTRY_PATH = os.path.join(paths.DATA, "cc_registry.json")
CHAMPION_PATH = os.path.join(paths.DATA, "cc_champion.json")
NOT_KNOBS = ("map_pool",)
PRODUCTION = "production"
ROLLBACK = ("Rollback: set \"in_force\" in data/cc_champion.json to the previous version (one config change); "
            "the next build publishes under that version's config. Version 0 is the production default.")

# the code's own config, before anything in this process applied a champion
DEFAULT = copy.deepcopy(predictor.CONFIG)


def config_hash(cfg):
    """The full sha256 of a config; its first 16 characters are model_version's config
    part (ledger_contract.model_version: the same canonical form, kept here so the
    site build does not import the ledger)."""
    text = json.dumps(cfg, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _same_type(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)
    if isinstance(a, (int, float)):
        return isinstance(b, (int, float))
    return type(a) is type(b)


def delta_problems(delta, base=None):
    """Why `delta` is not a legal variant over `base` (default: the production config)."""
    base = DEFAULT if base is None else base
    if not isinstance(delta, dict):
        return ["the delta is not an object"]
    bad = []
    for k, v in sorted(delta.items()):
        if k in NOT_KNOBS or k not in base:
            bad.append(f"{k!r} is not a predictor.CONFIG knob a variant may change")
        elif not _same_type(base[k], v):
            bad.append(f"{k!r}: {type(v).__name__} for a {type(base[k]).__name__} knob")
        elif isinstance(v, dict) and (set(v) != set(base[k]) or any(not _same_type(base[k][x], v[x]) for x in v)):
            bad.append(f"{k!r}: a dict knob keeps its keys and their types")
        elif isinstance(v, list):
            bad.append(f"{k!r}: list knobs are not variant knobs")
    return bad


def effective(delta, base=None):
    """The full config a delta gives over `base` (default: the production config)."""
    cfg = copy.deepcopy(DEFAULT if base is None else base)
    cfg.update(copy.deepcopy(delta))
    return cfg


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_registry(path=REGISTRY_PATH):
    """The registry document; raises on a missing or malformed file."""
    doc = _load(path)
    if not isinstance(doc.get("variants"), list) or not isinstance(doc.get("banned"), list):
        raise ValueError("no variants / banned lists")
    for v in doc["variants"]:
        if config_hash(v["config"]) != v["config_hash"]:
            raise ValueError(f"variant {v['variant_id']}: config_hash does not match its config")
    return doc


def load_pointer(path=CHAMPION_PATH):
    """The champion pointer document; raises on a missing or malformed file."""
    doc = _load(path)
    if not isinstance(doc.get("versions"), list) or not isinstance(doc.get("in_force"), int):
        raise ValueError("no versions list / in_force integer")
    return doc


def variant(reg, vid):
    return next((v for v in (reg or {}).get("variants", []) if v["variant_id"] == vid), None)


def production():
    """Champion version 0: the repo's production default."""
    return {"version": 0, "variant_id": PRODUCTION, "config": copy.deepcopy(DEFAULT),
            "config_hash": config_hash(DEFAULT)}


def resolve(pointer, reg):
    """The champion a pointer document names -> {version, variant_id, config, config_hash};
    raises when the pointer or the registry cannot back it."""
    if pointer is None or pointer["in_force"] == 0:
        return production()
    ver = next((x for x in pointer["versions"] if x["version"] == pointer["in_force"]), None)
    if ver is None:
        raise KeyError(f"champion version {pointer['in_force']} is not in the pointer's versions")
    v = variant(reg, ver["variant_id"])
    if v is None or v["config_hash"] != ver["config_hash"]:
        raise KeyError(f"champion version {ver['version']} names {ver['variant_id']} "
                       f"({ver['config_hash'][:12]}), which the registry does not hold with that config")
    return {"version": ver["version"], "variant_id": v["variant_id"], "config": copy.deepcopy(v["config"]),
            "config_hash": v["config_hash"]}


def in_force(reg_path=REGISTRY_PATH, pointer_path=CHAMPION_PATH, log=print):
    """The champion the publish path runs. No pointer file: version 0. A broken
    pointer or registry: version 0 with a loud line."""
    if not os.path.exists(pointer_path):
        return production()
    try:
        pointer = load_pointer(pointer_path)
        return resolve(pointer, load_registry(reg_path) if pointer["in_force"] else None)
    except Exception as e:   # noqa: BLE001 -- a broken artifact degrades to the production default
        log(f"::error::champion: {os.path.basename(pointer_path)} / {os.path.basename(reg_path)} unusable ({e}); "
            "publishing under the production default config (champion version 0)")
        return production()


def apply(champ):
    """Run predictor.CONFIG as `champ`'s config for the rest of this process (in
    place: the dict and its list objects stay the same objects). -> champ."""
    for k, v in champ["config"].items():
        if predictor.CONFIG.get(k) != v:
            predictor.CONFIG[k] = copy.deepcopy(v)
    return champ


def apply_in_force(log=print):
    """The publish path's one call: the champion in force, applied."""
    return apply(in_force(log=log))


@contextmanager
def using(cfg):
    """predictor.CONFIG temporarily set to `cfg` (a full config), restored after."""
    saved = {k: predictor.CONFIG[k] for k in cfg if predictor.CONFIG.get(k) != cfg[k]}
    try:
        for k in saved:
            predictor.CONFIG[k] = copy.deepcopy(cfg[k])
        yield
    finally:
        predictor.CONFIG.update(saved)
