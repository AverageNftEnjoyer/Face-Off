#!/usr/bin/env python3
"""
datastore.py -- data/ lives in Postgres (Neon): which files, how they are stored, and
reading one file on demand.

Neon's table data_files (migration 0004) is the record for every data file; the files
under data/ are a working copy. db/datasync.py pulls the working copy before a run and
pushes back what changed; nothing under data/ is committed to git except the images
(data/raw/media/) and SOURCES.md.

What is managed (MANAGED): every file under data/ except the images, the local Valve page
cache (data/raw/valve/, re-fetched from GitHub), SOURCES.md, and the local-only outputs
.gitignore lists (candidates, research reports). The research reports kept for later live
under archive/ in the table (docs/database/data-archive.md).

Storage: the body gzip-compressed (deterministic: mtime 0), sha256 and size of the raw
bytes. Paths are posix and relative to data/.

On demand (lazy): with FACEOFF_DATA_STORE=neon a reader that misses a file (the page
cache, read one title at a time) asks fetch() for it before giving up, so a build pulls
only the cached pages it reads. Unset (tests, local runs on a pulled copy) = files only.
"""
import fnmatch
import gzip
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

STATE_FILE = os.path.join(paths.DATA, ".datasync.json")   # what the last pull / push saw (local only)
ARCHIVE = "archive/"                                       # research reports kept in the table only
# not managed: images (git), the local Valve cache, docs, local-only outputs (.gitignore)
EXCLUDE = (
    "raw/media/*", "raw/valve/*", "SOURCES.md", ".datasync.json", "*.tmp",
    "*.candidate.json", "roster_diff.md", "backtest_report.md",
    "ban_patterns_report.json", "cross_source_report.json", "fit_report.json",
    "lineup_eval_report.json", "lower_tier_report.json", "map_depth_report.json",
    "mismatch_report.json", "newcomer_report*.json", "roster_rating_report.json",
    "veto_fit_report.json", "veto_phase*_report.json", "form_*_report.json",
    "form_diagnosis_report.json",
)
# what a site build reads (vercel.json): everything but the page cache (read on demand) and the archive
BUILD_SKIP = ("raw/pages/", ARCHIVE)


def lazy():
    """True when readers may fetch a missing file from the database (FACEOFF_DATA_STORE=neon)."""
    return (os.environ.get("FACEOFF_DATA_STORE") or "").strip().lower() == "neon"


def rel(path):
    """Absolute path under data/ -> posix path relative to data/."""
    return os.path.relpath(os.path.abspath(path), paths.DATA).replace(os.sep, "/")


def local(relpath):
    """Posix path relative to data/ -> absolute local path. A path from the database is checked
    first: no empty, '.', '..', drive ('C:') or backslash part, and the result stays inside data/
    (docs/security/15-path-traversal.md); anything else raises ValueError."""
    parts = relpath.split("/")
    if not relpath or any(p in ("", ".", "..") or ":" in p or "\\" in p for p in parts):
        raise ValueError(f"data path {relpath[:80]!r} is not a plain path inside data/")
    out = os.path.join(paths.DATA, *parts)
    root = os.path.abspath(paths.DATA)
    if os.path.commonpath([os.path.abspath(out), root]) != root:
        raise ValueError(f"data path {relpath[:80]!r} leaves data/")
    return out


def managed(relpath):
    """True for a data file that lives in the database."""
    if relpath.startswith(ARCHIVE):
        return True
    return not any(fnmatch.fnmatchcase(relpath, p) for p in EXCLUDE)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


TEXT_EXT = (".json", ".jsonl", ".txt", ".md", ".csv")


def norm(relpath, data):
    """The bytes as stored: a text file with LF line endings. Python writes CRLF on Windows, so a
    local rebuild would otherwise differ from the Linux runners' copy of the same content."""
    return data.replace(b"\r\n", b"\n") if relpath.endswith(TEXT_EXT) else data


def pack(data):
    """Raw bytes -> gzip bytes (deterministic: no name, mtime 0)."""
    return gzip.compress(data, compresslevel=9, mtime=0)


def unpack(body, want_sha=None):
    """gzip bytes -> raw bytes, checked against `want_sha` when given."""
    data = gzip.decompress(body)
    if want_sha and sha256(data) != want_sha:
        raise ValueError(f"data file body does not match its sha256 {want_sha[:12]}")
    return data


def scan():
    """{relpath: sha256} of every managed file in the working copy (archive excluded: it
    is never kept locally)."""
    out = {}
    for root, dirs, files in os.walk(paths.DATA):
        dirs[:] = [d for d in dirs if managed(rel(os.path.join(root, d)) + "/x")]
        for fn in files:
            r = rel(os.path.join(root, fn))
            if managed(r):
                with open(os.path.join(root, fn), "rb") as f:
                    out[r] = sha256(norm(r, f.read()))
    return out


def write_local(relpath, data):
    """Write `data` to the working copy atomically."""
    dst = local(relpath)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)


_CONN = [None]
_OFF = [False]   # the database failed once this process: stop asking


def fetch(relpath):
    """The file's bytes from the database, written to the working copy; None when lazy
    reads are off, the file is not in the database, or the database is unreachable (the
    caller then behaves as on a cache miss)."""
    if not lazy() or _OFF[0] or not managed(relpath):
        return None
    import pgconn
    import queries
    try:
        if _CONN[0] is None:
            _CONN[0] = pgconn.connect()
        got = queries.data_get([relpath], conn=_CONN[0])
        _CONN[0].commit()
    except pgconn.DBError as e:
        print(f"::warning::datastore: {relpath} not fetched ({e}); continuing without it", file=sys.stderr)
        _OFF[0] = True
        return None
    if relpath not in got:
        return None
    sha, body = got[relpath]
    data = unpack(body, sha)
    write_local(relpath, data)
    note_state({relpath: sha})
    return data


def fetch_all(prefix):
    """Every file under `prefix` the working copy lacks or has a different version of, from
    the database (lazy reads only; a no-op otherwise). Returns the number downloaded."""
    if not lazy() or _OFF[0]:
        return 0
    import pgconn
    import queries
    try:
        if _CONN[0] is None:
            _CONN[0] = pgconn.connect()
        idx = queries.data_index(prefix, conn=_CONN[0])
        have = {}
        for p in idx:
            fp = local(p)
            if os.path.exists(fp):
                with open(fp, "rb") as f:
                    have[p] = sha256(f.read())
        todo = sorted(p for p, v in idx.items() if have.get(p) != v[0])
        got = {}
        for i in range(0, len(todo), 200):
            got.update(queries.data_get(todo[i:i + 200], conn=_CONN[0]))
        _CONN[0].commit()
    except pgconn.DBError as e:
        print(f"::warning::datastore: {prefix} not fetched ({e}); continuing with this copy", file=sys.stderr)
        _OFF[0] = True
        return 0
    for p, (h, body) in got.items():
        write_local(p, unpack(body, h))
    note_state({p: h for p, (h, _) in got.items()})
    return len(got)


def remote(relpath):
    """The file's bytes as the database holds them now (the last published version: the
    baseline a check compares the working copy with), or None when it is not there.
    Raises pgconn.DBError when the database is unreachable."""
    import queries
    got = queries.data_get([relpath])
    if relpath not in got:
        return None
    sha, body = got[relpath]
    return unpack(body, sha)


def _entries():
    """{relpath: (sha256, synced-at ISO)} from the sync state ({} when never synced)."""
    import json
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            raw = json.load(f).get("files", {})
    except (OSError, ValueError):
        return {}
    return {p: (v[0], v[1]) if isinstance(v, list) else (v, "") for p, v in raw.items()}


def load_state():
    """{relpath: sha256} the working copy was last synced at ({} when never)."""
    return {p: v[0] for p, v in _entries().items()}


def synced_at(prefix):
    """When the newest file under `prefix` (or that exact path) was last published, as the
    sync state records it (pull: the database's updated_at; push: the push time), or None.
    No database access: the hourly freshness check reads it from a cached working copy."""
    from datetime import datetime
    ts = [v[1] for p, v in _entries().items()
          if v[1] and (not prefix or p == prefix or p.startswith(prefix.rstrip("/") + "/"))]
    return datetime.fromisoformat(max(ts)) if ts else None


def save_state(entries):
    """Write {relpath: (sha256, ISO time)}."""
    import json
    body = {"files": {p: [h, at] for p, (h, at) in sorted(entries.items())}}
    write_local(rel(STATE_FILE), json.dumps(body, indent=0).encode("utf-8"))


def now_iso():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def note_state(update, at=None):
    """Merge {relpath: sha256 (None = forget)} into the sync state, stamped `at`
    ({relpath: ISO} or one ISO for all; default now)."""
    st = _entries()
    stamp = now_iso() if at is None else at
    for k, v in update.items():
        if v is None:
            st.pop(k, None)
        else:
            st[k] = (v, stamp.get(k, now_iso()) if isinstance(stamp, dict) else stamp)
    save_state(st)
