#!/usr/bin/env python3
"""
_beta.py -- the beta gate every +EV endpoint checks (Live Edge plan, Sub-prompt A;
docs/live-edge/a-beta-gating.md). The leading underscore keeps Vercel from serving this
file as an endpoint of its own.

WHO IS BETA: whoever holds a beta key the owner issued. The site has no accounts. The
server never stores a key, only its SHA-256 (a key is 32 random bytes, so a plain hash
cannot be guessed back); the allowlist is the environment variable FACEOFF_BETA_KEYS on
the host (Vercel; later the live engine), owner-managed:

    FACEOFF_BETA_KEYS="alice:<64 hex>,bob:<64 hex>"    label:sha256 entries, comma or newline separated

A request proves membership with `Authorization: Bearer <key>`, never a query string
(that would land in access logs). The check reads no database (the plan bans a Neon query
per request) and compares the hash against every entry in constant time. No allowlist,
or an empty one, admits nobody.

    allowlist(env=None)       -> ({hash: label}, [malformed entries])
    check(headers, env=None)  -> the key holder's label, or None
    new_key(label)            -> (key, entry): a fresh key to hand over once, and its allowlist entry

USAGE (repo root):
    python api/_beta.py new LABEL    mint a key: prints the key (give it to the tester, once)
                                     and the entry to add to FACEOFF_BETA_KEYS on the host
    python api/_beta.py list         the labels in this shell's FACEOFF_BETA_KEYS
Revoke: remove the entry from FACEOFF_BETA_KEYS and redeploy. Stdlib only.
"""
import hashlib
import hmac
import os
import re
import secrets
import sys

ENV = "FACEOFF_BETA_KEYS"
LABEL = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
KEY = re.compile(r"^[A-Za-z0-9_-]{43}$")   # secrets.token_urlsafe(32)
_DUMMY = "x" * 43                         # hashed in place of a malformed key (same work)


def _digest(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def allowlist(env=None):
    """({sha256 hex: label}, [malformed entries]) from FACEOFF_BETA_KEYS."""
    raw = (os.environ if env is None else env).get(ENV, "") or ""
    good, bad = {}, []
    for part in re.split(r"[,\n]", raw):
        part = part.strip()
        if not part:
            continue
        label, _, h = part.partition(":")
        if LABEL.match(label) and HASH.match(h):
            good[h] = label
        else:
            bad.append(part[:12] + "...")
    return good, bad


def _bearer(headers):
    v = headers.get("Authorization") or headers.get("authorization") or ""
    scheme, _, key = v.strip().partition(" ")
    return key.strip() if scheme.lower() == "bearer" else ""


def check(headers, env=None):
    """The label of the beta key in the request's Authorization header, or None. Every
    rejection does the same work: a missing or malformed key is replaced by a same-length
    dummy, hashed and compared like a real one, and every entry is compared (no early exit),
    so the time taken tells neither "malformed" from "unknown" nor a near match."""
    key = _bearer(headers)
    entries, _ = allowlist(env)
    shaped = bool(KEY.match(key))
    h = _digest(key if shaped else _DUMMY)
    found = None
    for stored, label in entries.items():
        if hmac.compare_digest(h, stored):
            found = label
    return found if shaped else None


def _tos_version():
    """The Terms version the site shows (TOS_VERSION in the page source, build_viewer.read_template),
    or '?' when not found (on Vercel the page source is not deployed with the functions; minting
    runs locally). The import is here, not at the top: the gate itself stays stdlib-light."""
    try:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)
        import paths  # noqa: F401  (puts every code folder on sys.path)
        from build_viewer import read_template
        m = re.search(r'TOS_VERSION = "([^"]+)"', read_template())
        return m.group(1) if m else "?"
    except (ImportError, OSError, SystemExit):
        return "?"


def new_key(label):
    """(key, allowlist entry) for a new beta tester."""
    if not LABEL.match(label):
        raise ValueError("label: 1-40 letters, digits, '_', '.', '-'")
    key = secrets.token_urlsafe(32)
    return key, f"{label}:{_digest(key)}"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "new":
        key, entry = new_key(argv[1])
        print(f"beta key for {argv[1]} (give it to them once; it is not stored anywhere):\n  {key}")
        print(f"add this entry to {ENV} on the host, then redeploy:\n  {entry}")
        print("before sending the key, get the tester's written confirmation that they are 18 or over "
              f"and accept the Terms version {_tos_version()} (TOS_VERSION in the page source), and "
              "keep it with the label: the site's Agree bar is stored in their browser only, so it is "
              "not a record (docs/security/04-price-from-browser.md)")
        return 0
    if argv == ["list"]:
        entries, bad = allowlist()
        print(f"{len(entries)} beta key(s): {', '.join(sorted(entries.values())) or 'none'}")
        for b in bad:
            print(f"malformed entry skipped: {b}")
        return 0
    print(__doc__.split("USAGE (repo root):")[1].strip())
    return 2


if __name__ == "__main__":
    sys.exit(main())
