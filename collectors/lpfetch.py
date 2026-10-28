"""Polite, cached fetcher for the Liquipedia Counter-Strike MediaWiki API.

Terms followed (https://liquipedia.net/api-terms-of-use):
  * descriptive User-Agent, gzip accepted
  * <= 1 request per 2 seconds for action=query (we use 2.5 s)
  * action=parse is NOT used (it has a 30 s limit); we read raw wikitext
    via action=query&prop=revisions instead.
  * every response is cached under data/raw/pages/ and never re-fetched.
Stdlib only.
"""
import hashlib
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse

API = "https://liquipedia.net/counterstrike/api.php"
HOSTS = {"liquipedia.net"}   # netsafe: https to this host only, no redirect off it
UA = ("Faceoff-CS2-insights/0.2 (non-commercial fan analytics; "
      "https://github.com/AverageNftEnjoyer/Face-Off; python-urllib; low volume, cached)")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
import netsafe  # noqa: E402
CACHE = os.path.join(paths.RAW, "pages")
# Response caps (docs/security/14): one response is at most 50 pages' wikitext (the largest cached
# today is ~0.9 MB of JSON); it grows with the pages in one batch, not with the cache. MAX_BYTES
# caps the body on the wire, MAX_INFLATED the gzip body once decompressed (a gzip bomb is refused).
MAX_BYTES = 16 * 1024 * 1024
MAX_INFLATED = 32 * 1024 * 1024
# title -> the cache file holding its newest text, plus the small tables the whole-cache scans
# make (collect_liquipedia.scan_tables), written with the cache (write_index, before
# db/datasync.py pushes it): a site build reads it instead of every cached page (FACEOFF_DATA_STORE=neon)
INDEX_FILE = os.path.join(paths.RAW, "pages_index.json")
MIN_GAP = 2.5
_last = [0.0]
# Daily refresh (pipeline/daily_refresh.py): pages named here are re-fetched
# ONCE per run even if cached; everything else is still served from the cache.
# A cached response fetched before RUN_STARTED counts as stale for them.
FRESH_TITLES = set()
# Tournaments the site never tracks: national-team events (their rosters are not club lineups, so no
# call can be made and every team in them would be a team without a lineup). Discovery skips these
# and every reader of the title lists drops them, so one stray line in a list cannot bring one back.
EXCLUDED_EVENTS = ("Esports Nations Cup",)


def excluded(title):
    """True for a page of a tournament in EXCLUDED_EVENTS (the event page and everything under it)."""
    return any(title == r or title.startswith(r + "/") for r in EXCLUDED_EVENTS)
FRESH_ALL = False          # set True to refresh every request made this run (prefix listings)
RUN_STARTED = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
NETWORK_REQUESTS = [0]     # requests actually sent this process (cache hits excluded)
HTTP_RETRIES = [0]         # 429 / 5xx answers seen this process (each one was waited out)
# Liquipedia limits requests per IP address, and GitHub's shared runners can be
# refused (HTTP 429) on their first request. Retry after these pauses (seconds,
# or longer if the server's Retry-After asks for it); if it still refuses, use the
# cached copy and stay on the cache for the rest of the run.
RETRY_BACKOFF = [30, 90, 180]
MAX_RETRY_AFTER = 300
_THROTTLED = [False]
# Requests where a refresh was wanted but the cached copy was served instead
# (throttled, or Liquipedia unreachable). The caller decides what that means: a
# live tournament page in this list is stale and must be retried or reported,
# never passed off as fresh (pipeline/daily_refresh.py).
STALE_SERVED = []
# Titles Liquipedia answered for this process (fresh content or confirmed unchanged).
# An unchanged page keeps its old "fetched" stamp on disk, so this is the only record
# that it was checked: pipeline/daily_refresh.py writes it to data/roster_status.json
# for the team pages (checks/roster_freshness.py reads it).
VERIFIED = set()


def _key(params):
    s = urllib.parse.urlencode(sorted(params.items()))
    h = s if API.endswith("/counterstrike/api.php") else API + "?" + s
    return hashlib.sha1(h.encode()).hexdigest()[:16], s


_CONFIRMED = set()   # cache keys re-fetched this run whose content did not change


def query(params, offline=False, refresh=False):
    params = dict(params)
    params.setdefault("format", "json")
    assert params.get("action") != "parse", "parse is rate limited to 1/30s; not used"
    os.makedirs(CACHE, exist_ok=True)
    k, qs = _key(params)
    path = os.path.join(CACHE, k + ".json")
    cached = {}
    if not os.path.exists(path):
        _from_store(path)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
        stale = (refresh or FRESH_ALL) and cached.get("fetched", "") < RUN_STARTED and k not in _CONFIRMED
        if offline or not stale:
            return cached["response"]
    if offline:
        return None
    have_cache = os.path.exists(path)
    if _THROTTLED[0] and have_cache:
        STALE_SERVED.append(params.get("titles") or qs)
        return cached["response"]      # Liquipedia asked us to back off this run: don't push it
    headers = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    raw = None
    for attempt, backoff in enumerate(RETRY_BACKOFF + [None]):
        wait = MIN_GAP - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            with netsafe.open(API + "?" + qs, HOSTS, headers=headers, timeout=60, max_bytes=MAX_BYTES) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = netsafe.gunzip(raw, MAX_INFLATED)
            break
        except urllib.error.HTTPError as e:
            # 429 Too Many Requests / temporary server errors: wait as long as the
            # server asks (Retry-After), else back off, then try again
            _last[0] = time.time()
            if e.code in (429, 500, 502, 503, 504):
                HTTP_RETRIES[0] += 1
            if e.code not in (429, 500, 502, 503, 504) or backoff is None:
                if have_cache and e.code in (429, 500, 502, 503, 504):
                    _THROTTLED[0] = True
                    print(f"lpfetch: Liquipedia answered {e.code} after {attempt + 1} tries; "
                          f"using the cached copy and the cache for the rest of this run", file=sys.stderr)
                    STALE_SERVED.append(params.get("titles") or qs)
                    return cached["response"]
                raise
            try:
                pause = min(MAX_RETRY_AFTER, max(backoff, int(e.headers.get("Retry-After", "0"))))
            except ValueError:
                pause = backoff
            pause = round(pause * random.uniform(0.85, 1.25))   # jitter: retries do not land in lockstep
            print(f"lpfetch: Liquipedia answered {e.code}; waiting {pause}s before retry {attempt + 1}", file=sys.stderr)
            time.sleep(pause)
        except urllib.error.URLError:
            _last[0] = time.time()
            if backoff is None:
                if have_cache:
                    STALE_SERVED.append(params.get("titles") or qs)
                    return cached["response"]
                raise
            time.sleep(backoff)
    _last[0] = time.time()
    assert raw is not None
    resp = json.loads(raw.decode("utf-8"))
    NETWORK_REQUESTS[0] += 1
    if params.get("titles"):
        VERIFIED.update(params["titles"].split("|"))
    if have_cache and cached.get("response") == resp:
        # Same content as the cached copy: leave the file alone. Rewriting it
        # for a new "fetched" stamp made every refresh run commit ~60 files
        # that differed by that one line. _CONFIRMED stops a second query of
        # this key in the same run from fetching it again.
        _CONFIRMED.add(k)
        return resp
    rec = {"url": API + "?" + qs,
           "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "response": resp}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    if _PAGE_INDEX is not None:
        _index_add(_PAGE_INDEX, rec)
    return resp


_PAGE_INDEX = None
_MISSING = {}              # title -> fetch time of a response saying the page does not exist


def _from_store(path):
    """A cache file this working copy lacks, from the database (db/datastore.py) when on
    demand reads are on (FACEOFF_DATA_STORE=neon: a site build pulls no page cache)."""
    import datastore
    if datastore.lazy():
        datastore.fetch(datastore.rel(path))


def cached_pages():
    """{requested or resolved title: (fetched, wikitext)} across EVERY cached
    revisions response, newest fetch wins. Lets offline reads find a page no
    matter which batch it was fetched in (adding titles to a list changes the
    batch, and so the cache key, of the last batch)."""
    global _PAGE_INDEX
    if _PAGE_INDEX is None:
        import datastore
        if datastore.lazy() and os.path.exists(INDEX_FILE):
            _PAGE_INDEX = _LazyPages(INDEX_FILE)   # a build: read pages one by one, on first use
            return _PAGE_INDEX
        if datastore.lazy():   # no title index: fetch the whole cache this copy lacks
            datastore.fetch_all(datastore.rel(CACHE) + "/")
        _PAGE_INDEX = _full_index()[0]
    return _PAGE_INDEX


def _full_index():
    """(idx, src): cached_pages() over every cache file, and title -> the file it came from."""
    idx, src = {}, {}
    _MISSING.clear()
    if os.path.isdir(CACHE):
        for fn in sorted(os.listdir(CACHE)):
            with open(os.path.join(CACHE, fn), encoding="utf-8") as f:
                rec = json.load(f)
            _index_add(idx, rec, src, fn)
    return idx, src


_SCAN_READY = [False]


def index_table(key):
    """A site build (on-demand reads): one of the tables INDEX_FILE carries ("aliases",
    "icons", "redirects": collect_liquipedia.scan_tables), freshly read, so the build opens no
    cached page to make it. None outside a build, or when the index has no tables (written
    before they were added): the caller then scans the cache."""
    import datastore
    if not datastore.lazy() or not os.path.exists(INDEX_FILE):
        return None
    with open(INDEX_FILE, encoding="utf-8") as f:
        return json.load(f).get("tables", {}).get(key)


def scan_ready():
    """Before a scan of the whole cache (os.listdir(CACHE)) in a site build whose index has no
    tables (index_table): fetch the files such scans read, listed in an older INDEX_FILE's
    "scan", else the whole cache. A no-op outside on-demand reads."""
    import datastore
    if _SCAN_READY[0] or not datastore.lazy():
        return
    _SCAN_READY[0] = True
    if not os.path.exists(INDEX_FILE):
        datastore.fetch_all(datastore.rel(CACHE) + "/")
        return
    with open(INDEX_FILE, encoding="utf-8") as f:
        files = json.load(f).get("scan", [])
    for fn in files:
        path = os.path.join(CACHE, fn)
        if not os.path.exists(path):
            _from_store(path)


def write_index():
    """Write INDEX_FILE from the whole cache: {"titles": {title: [fetched, file]}, "missing":
    {title: fetched}, "tables": the whole-cache scans' results (collect_liquipedia.scan_tables)};
    rewritten only when it changes. Returns True when it was written.

    Size: titles and missing grow per cached page (~880 pages: ~30 KB gzip); the tables per
    team code and redirect (~1,000 codes: ~110 KB raw), not with the page text."""
    import collect_liquipedia as C
    idx, src = _full_index()
    doc = {"titles": {t: [idx[t][0], src[t]] for t in sorted(idx)}, "missing": dict(sorted(_MISSING.items())),
           "tables": C.scan_tables()}
    body = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    try:
        with open(INDEX_FILE, "rb") as f:
            if f.read() == body:
                return False
    except OSError:
        pass
    with open(INDEX_FILE, "wb") as f:
        f.write(body)
    return True


class _LazyPages(dict):
    """cached_pages() for a site build: the titles from INDEX_FILE; a page's text is read
    from its cache file (fetched from the database when this copy lacks it) on first use."""

    def __init__(self, path):
        super().__init__()
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        self._src = doc["titles"]
        _MISSING.clear()
        _MISSING.update(doc.get("missing", {}))

    def __contains__(self, t):
        return t in self._src

    def __getitem__(self, t):
        if not dict.__contains__(self, t):
            path = os.path.join(CACHE, self._src[t][1])   # KeyError for a title not in the cache
            if not os.path.exists(path):
                _from_store(path)
            with open(path, encoding="utf-8") as f:
                one = {}
                _index_add(one, json.load(f))
            dict.__setitem__(self, t, one[t])
        return dict.__getitem__(self, t)

    def get(self, t, default=None):
        return self[t] if t in self._src else default

    def __iter__(self):
        return iter(self._src)

    def __len__(self):
        return len(self._src)

    def keys(self):
        return self._src.keys()


def _index_add(idx, rec, src=None, fn=None):
    q = rec.get("response", {}).get("query", {})
    pages = {p.get("title"): p for p in q.get("pages", {}).values()}
    alias = {r["from"]: r["to"] for r in q.get("normalized", []) + q.get("redirects", [])}
    for title, p in pages.items():
        revs = p.get("revisions")
        names = [title] + [k for k, v in alias.items() if v == title]
        names += [k for k, v in alias.items() if v in names]
        if "missing" in p:
            for n in names:
                _MISSING[n] = max(_MISSING.get(n, ""), rec.get("fetched", ""))
            continue
        if not revs:
            continue
        text = revs[0]["slots"]["main"]["*"]
        for n in names:
            if n not in idx or idx[n][0] < rec.get("fetched", ""):
                idx[n] = (rec.get("fetched", ""), text)
                if src is not None:
                    src[n] = fn


def wikitext(titles, offline=False, strict=True):
    """Return {title: wikitext or None} for up to 50 titles (one request).
    offline=True never touches the network. On an offline miss of the exact
    batch, pages are looked up individually in the whole cache; a title that is
    nowhere in the cache raises (strict) or comes back None (strict=False).

    Online, a batch whose pages are ALL already cached (in any earlier batch)
    and not marked fresh is served from the cache too, so re-batching a title
    list (discovery fetches 20 per request, the collectors 8) never re-fetches
    a page. Titles a cached response reported as missing (teams without a
    Liquipedia page) count as cached and come back None."""
    refresh = any(t in FRESH_TITLES for t in titles)
    if not offline and not refresh and not FRESH_ALL:
        idx = cached_pages()
        if all(t in idx or t in _MISSING for t in titles):
            return {t: (idx[t][1] if t in idx else None) for t in titles}
    resp = query({"action": "query", "prop": "revisions", "rvprop": "content",
                  "rvslots": "main", "redirects": "1", "titles": "|".join(titles)},
                 offline=offline, refresh=refresh)
    if resp is None:
        idx = cached_pages()
        missing = [t for t in titles if t not in idx and t not in _MISSING]
        if missing and strict:
            raise RuntimeError("offline cache miss for titles: %r" % (missing,))
        return {t: (idx[t][1] if t in idx else None) for t in titles}
    out = {}
    q = resp.get("query", {})
    redirect = {r["from"]: r["to"] for r in q.get("redirects", [])}
    norm = {r["from"]: r["to"] for r in q.get("normalized", [])}
    pages = {p["title"]: p for p in q.get("pages", {}).values()}
    for t in titles:
        tt = norm.get(t, t)
        tt = redirect.get(tt, tt)
        p = pages.get(tt)
        if not p or "missing" in p or not p.get("revisions"):
            # missing page, or content left out because the response hit the
            # API's size limit (the caller can ask for that page on its own)
            out[t] = None
        else:
            out[t] = p["revisions"][0]["slots"]["main"]["*"]
    return out


def prefix(pfx, limit=500, refresh=False):
    resp = query({"action": "query", "list": "allpages", "apprefix": pfx,
                  "apnamespace": "0", "aplimit": str(limit)}, refresh=refresh)
    return [p["title"] for p in resp.get("query", {}).get("allpages", [])]
