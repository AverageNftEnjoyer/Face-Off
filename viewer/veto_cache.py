"""veto_cache.py -- re-export of the veto distribution cache, for one release.

The cache (VetoCache, fingerprint, input_key) was merged with the veto distribution
runner into viewer/veto_dist.py on 2026-11-16; import that module in new code.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

from veto_dist import (  # noqa: E402,F401
    CACHE_VERSION, KEY_FIELDS, _B32, _PRED_FUNCS, VetoCache, _canon, _pack_one, _q, _sha1, _unpack_one,
    fingerprint, input_key,
)
