#!/usr/bin/env python3
"""
page_smoke.py -- refuse to ship a broken page. Run on the built page right
after viewer/build_viewer.py, in every place a page is built: the Vercel
build (vercel.json buildCommand), the refresh workflow's site-build check,
ci.yml and the pre-push hook. A non-zero exit fails that build, so Vercel
keeps serving the last good deployment instead of a blank or broken site.

Checks:
  * the page exists and is a plausible size, and stays under MAX_BYTES: data that
    grows with the number of teams or pairs is served as files, never inlined
    (CLAUDE.md, "Build for scale");
  * every build placeholder was filled (no /*__X__*/ left, no <!--#include
    line of the page source left) and the data
    constants the page cannot start without are not null (DATA, FIXTURES,
    RESULTS, META), and the page's bundle version is set;
  * every <script> body ends where the build meant it to: the page is walked
    the way a browser's tokenizer splits it, and no body holds "<!--",
    "<script" or "</script" (one would hide the real end tag or close the
    script early; build_viewer.js_json escapes "<" in all inlined data);
  * every IMG value is an image file the build wrote (img/<hash>.<ext>) and
    every team / event slug is [a-z0-9-]+; the Market tab's index (DATA.mkt)
    names an approved engine origin and holds identity only (match keys,
    market kinds, Polymarket event slugs), never a price or a token;
  * the page script parses: `node --check` on the inline script. This is
    the check that catches a typo or a duplicate declaration, which would
    otherwise ship a blank page. When it fails, each source part in
    viewer/web/js/ is checked alone, so the message names the file. Node is present on Vercel and GitHub's
    runners; where it is missing the check is skipped with a warning, and
    in CI / on Vercel a missing node is itself a failure;
  * every event participant counts as a team on the page: the page's own
    isTeamSlot runs on the built data (a name-only placeholder rule once
    hid the real team PRIVATE and its matches);
  * the page loads nothing from another site, and its Content-Security-Policy
    matches it (docs/security/07-polyfill-io.md): the CSP <meta> is present,
    its script hashes equal every inline script, every <script src> is the
    site's own, no <link> or <iframe> points elsewhere, and every host the
    policy allows is in ALLOWED_ORIGINS (a new third party is approved there,
    with a Privacy Policy update);
  * links built from data are safe (docs/security/19-open-redirect.md): every
    `vod` / `source_url` / `stream` in the inlined data and the lazy notes/ctx/pairs/h2h/vd/rt/plays/sim/major
    files is https on an allowed host, and no string there is a javascript: URL.

USAGE (repo root):  python checks/page_smoke.py public/index.html
Stdlib only.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

MIN_BYTES = 1_000_000          # the real page is ~4 MB; anything tiny is a failed build
MAX_BYTES = 6_000_000          # payload ceiling: over it, something unbounded was inlined (it was 14.4 MB once)
REQUIRED = ("DATA", "FIXTURES", "RESULTS", "META")
# every other site the page may talk to; add one only with a Privacy Policy update (CLAUDE.md)
ALLOWED_ORIGINS = (
    "https://discord.com", "https://discordapp.com", "https://ptb.discord.com",
    "https://canary.discord.com",                                    # the visitor's own alert webhook
    "http://127.0.0.1:*", "http://localhost:*",                      # local builds only (?notesapi=)
    "https://live.faceoffcs.com",    # the live engine (engine/, the Market tab's prices; Privacy Policy Section 2)
)
_LOCAL_ORIGIN = re.compile(r"http://(?:127\.0\.0\.1|localhost):\d{2,5}")
_MKT_KEY = re.compile(r"[0-9a-f]{16}")
_MKT_KIND = re.compile(r"series|map[1-9]")


def check(path):
    """-> list of problems (empty = ship it)."""
    if not os.path.exists(path):
        return [f"{path} does not exist"]
    with open(path, encoding="utf-8") as f:
        html = f.read()
    errs = []
    if len(html.encode("utf-8")) < MIN_BYTES:
        errs.append(f"page is only {len(html) // 1024} KB")
    elif len(html.encode("utf-8")) > MAX_BYTES:
        errs.append(f"page is {len(html.encode('utf-8')) // 1024} KB, over the {MAX_BYTES // 1024} KB ceiling: "
                    "serve the data that grew as files fetched on demand, never inline it (CLAUDE.md, Build for scale)")
    left = sorted(set(re.findall(r"/\*__([A-Z]+)__\*/", html)))
    if left:
        errs.append(f"unfilled build placeholders: {left}")
    if "<!--#include" in html:
        errs.append("an <!--#include ...--> line of the page source is left in the page "
                    "(build_viewer.read_template puts every part in place)")
    for name in REQUIRED:
        m = re.search(rf"const {name} = (.)", html)
        if not m:
            errs.append(f"const {name} is missing")
        elif m.group(1) == "n" and re.search(rf"const {name} = null\b", html):
            errs.append(f"const {name} is null (the build did not inline it)")
    if not re.search(r"const PAGE_BUNDLE_VERSION = \d+;", html):
        errs.append("PAGE_BUNDLE_VERSION is missing")
    scripts, script_errs = inline_scripts(html)
    errs += script_errs
    if not scripts:
        errs.append("no inline script")
        return errs
    errs += third_party(html, scripts)
    errs += data_links(html, os.path.dirname(os.path.abspath(path)))
    errs += asset_names(html)
    node = shutil.which("node")
    if not node:
        msg = "node not found: the page script was not syntax-checked"
        if os.environ.get("CI") or os.environ.get("VERCEL"):
            errs.append(msg)
        else:
            print(f"page_smoke: WARNING {msg}", file=sys.stderr)
        return errs
    with tempfile.TemporaryDirectory() as tmp:
        for i, js in enumerate(scripts):
            p = os.path.join(tmp, f"s{i}.js")
            with open(p, "w", encoding="utf-8") as f:
                f.write(js)
            r = subprocess.run([node, "--check", p], capture_output=True, text=True)
            if r.returncode:
                detail = (r.stderr or r.stdout).strip().replace(tmp, "<page>")
                errs.append(f"page script {i} does not parse:\n{detail[:1500]}")
                errs += part_errors(node)
        if not errs:
            errs += team_slots(html, node, tmp)
    return errs


JS_PARTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "viewer", "web", "js")


def part_errors(node):
    """When the page script does not parse: the source parts (viewer/web/js/; each holds whole
    top-level statements, so each parses alone) that fail on their own, so the message names a file."""
    errs = []
    for fn in sorted(os.listdir(JS_PARTS)) if os.path.isdir(JS_PARTS) else ():
        r = subprocess.run([node, "--check", os.path.join(JS_PARTS, fn)], capture_output=True, text=True)
        if r.returncode:
            errs.append(f"source part viewer/web/js/{fn} does not parse:\n{(r.stderr or r.stdout).strip()[:800]}")
    return errs


# The HTML tokenizer's view of <script>: a body ends at the first
# "</script" followed by a space, "/" or ">", unless an earlier "<!--" (then "<script") inside it has
# put the parser in its escaped states, where that end tag is skipped and the rest of the page is
# swallowed. So a body must hold none of the three; build_viewer.js_json escapes "<" in all data.
_SCRIPT_TAG = re.compile(r"<!--|<(/?)script(?=[\s/>])", re.I)
_SCRIPT_END = re.compile(r"</script(?=[\s/>])", re.I)
_SCRIPT_BAD = ("<!--", "<script", "</script")


def inline_scripts(html):
    """-> (bodies of the page's plain <script> tags, the way a browser splits them; problems).
    Walks the page tag by tag (HTML comments outside scripts skipped), never a non-greedy regex:
    a value that closes a script early leaves a stray </script> behind, and one that opens an
    escape is caught inside the body it sits in."""
    bodies, errs, pos, n = [], [], 0, 0
    while True:
        m = _SCRIPT_TAG.search(html, pos)
        if not m:
            break
        if m.group() == "<!--":
            end = html.find("-->", m.end())
            if end < 0:
                errs.append(f"an HTML comment at offset {m.start()} never closes")
                break
            pos = end + 3
            continue
        if m.group(1):
            errs.append(f"a stray </script> at offset {m.start()}, outside any script: an inlined value "
                        "closed a script early")
            pos = m.end()
            continue
        gt = html.find(">", m.end())
        close = _SCRIPT_END.search(html, gt + 1) if gt >= 0 else None
        if not close:
            errs.append(f"the <script> at offset {m.start()} never closes")
            break
        body = html[gt + 1:close.start()]
        low = body.lower()
        for bad in _SCRIPT_BAD:
            at = low.find(bad)
            if at >= 0:
                errs.append(f"page script {n} holds {bad!r} at offset {gt + 1 + at}: the browser's script parser "
                            "would not end it where the build did (build_viewer.js_json)")
        if html[m.start():gt + 1] == "<script>":            # the inline scripts the CSP hashes
            bodies.append(body)
        n += 1
        pos = html.find(">", close.end())
        if pos < 0:
            errs.append(f"the </script> at offset {close.start()} never closes")
            break
        pos += 1
    return bodies, errs


# Names the page puts into URLs and selectors: every image is an ImageWriter file (img/<hash>.<ext>)
# and every team / event slug is plain lower-case words, so neither can carry markup or a path.
_IMG_URL = re.compile(r"img/[0-9a-f]+\.(png|jpe?g|webp|gif|svg)")
_IMG_NOT_URL = {"evar": (int, float), "evcolor": str, "maptint": str}    # sub-maps of IMG that hold no image URLs
_IMG_BY_EVENT = ("events", "evar", "evart", "evgen", "evcolor")   # sub-maps keyed by event slug
_COLOR = re.compile(r"#[0-9a-f]{6}")
_SLUG = re.compile(r"[a-z0-9-]+")


def asset_names(html):
    """-> problems with the page's IMG map and its team / event slugs (skipped when not inlined)."""
    errs = []

    def const(name):
        m = re.search(rf"^const {name} = (.*);$", html, re.M)
        try:
            return json.loads(m.group(1)) if m else None
        except ValueError:
            return None

    img = const("IMG")
    if isinstance(img, dict):
        for sub, vals in img.items():
            if not isinstance(vals, dict):
                errs.append(f"IMG.{sub} is not a map")
                continue
            for k, v in vals.items():
                if sub in _IMG_BY_EVENT and not _SLUG.fullmatch(k):
                    errs.append(f"IMG.{sub} key {k[:60]!r} is not an event slug ([a-z0-9-]+)")
                if sub in ("evcolor", "maptint"):
                    ok = isinstance(v, str) and _COLOR.fullmatch(v)
                elif sub in _IMG_NOT_URL:
                    ok = isinstance(v, _IMG_NOT_URL[sub]) and not isinstance(v, bool)
                else:
                    ok = isinstance(v, str) and _IMG_URL.fullmatch(v)
                if not ok:
                    errs.append(f"IMG.{sub}[{k[:60]!r}] = {str(v)[:80]!r} is not an image file name (img/<hash>.<ext>)"
                                if sub not in _IMG_NOT_URL else f"IMG.{sub}[{k[:60]!r}] = {str(v)[:80]!r} is malformed")
    data = const("DATA")
    if isinstance(data, dict) and isinstance(data.get("mkt"), dict):
        # the Market tab's index (market_index.market_index): its engine origin is approved, and it holds
        # identity only (a match key and market kinds per page match), never a price or a token
        mk = data["mkt"]
        if mk.get("o") and mk["o"] not in ALLOWED_ORIGINS and not _LOCAL_ORIGIN.fullmatch(str(mk["o"])):
            errs.append(f"DATA.mkt.o {str(mk['o'])[:80]!r} is not an approved origin (ALLOWED_ORIGINS)")
        for mid, ent in (mk.get("m") or {}).items():
            if not (isinstance(ent, dict) and set(ent) <= {"k", "ev", "n"} and _MKT_KEY.fullmatch(str(ent.get("k")))
                    and (not ent.get("ev") or _SLUG.fullmatch(str(ent["ev"])))
                    and all(_MKT_KIND.fullmatch(str(x)) for x in ent.get("n") or [])):
                errs.append(f"DATA.mkt.m[{str(mid)[:40]!r}] is malformed (identity only: k, ev, n)")
    if isinstance(data, dict):
        teams = data.get("teams") if isinstance(data.get("teams"), dict) else {}
        slugs = [("team", n, t.get("slug") if isinstance(t, dict) else None) for n, t in teams.items()]
        slugs += [("event", e.get("name"), e.get("slug")) for e in data.get("events") or [] if isinstance(e, dict)]
        for kind, name, slug in slugs:
            if not (isinstance(slug, str) and _SLUG.fullmatch(slug)):
                errs.append(f"{kind} {str(name)[:60]!r} has slug {str(slug)[:80]!r}, not [a-z0-9-]+")
    return errs[:20] + ([f"... and {len(errs) - 20} more bad names"] if len(errs) > 20 else [])


def third_party(html, scripts):
    """The CSP matches the page, and nothing loads from another site (docs/security/07)."""
    errs = []
    m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', html[:4000])
    if not m:
        return ["no Content-Security-Policy <meta> in the page head (build_viewer.csp_meta)"]
    policy = m.group(1)
    want = {"sha256-" + base64.b64encode(hashlib.sha256(js.encode("utf-8")).digest()).decode("ascii")
            for js in scripts}
    have = set(re.findall(r"'(sha256-[A-Za-z0-9+/=]+)'", policy))
    if want != have:
        errs.append(f"the CSP's script hashes do not match the page's {len(scripts)} inline scripts "
                    "(an inline script was added or edited after the policy was written)")
    for host in re.findall(r"(https?://[^\s;']+)", policy):
        if host not in ALLOWED_ORIGINS:
            errs.append(f"the CSP allows {host}, which is not in ALLOWED_ORIGINS")
    head = html[:html.find("<script>") if "<script>" in html else 6000]
    for src in re.findall(r'<script[^>]*\ssrc="([^"]+)"', html):
        if re.match(r"(https?:)?//", src):
            errs.append(f"a script is loaded from another site: {src}")
    for href in re.findall(r'<link[^>]*\shref="([^"]+)"', head):
        if re.match(r"(https?:)?//", href):
            errs.append(f"a <link> points at another site: {href}")
    if re.search(r"<iframe\b", html, re.I):
        errs.append("the page contains an <iframe>")
    return errs


# Links built from scraped or AI-written data (docs/security/19-open-redirect.md): a `vod` must be https on
# events.VOD_HOSTS, a `source_url` https on a notes source site (notes_facts.SOURCE_HOSTS or a subdomain),
# and no string in the page's data or its lazy JSON files may hold a javascript:/vbscript: URL.
_DATA_CONSTS = ("DATA", "IMG", "FIXTURES", "RESULTS", "META", "NOTES")
_LAZY_DIRS = ("notes", "ctx", "pairs", "h2h", "vd", "rt", "plays", "sim", "major")


def _link_hosts():
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import paths  # noqa: F401  (puts every code folder on sys.path)
    import events
    import notes_facts
    return events.VOD_HOSTS, tuple(sorted({h for hs in notes_facts.SOURCE_HOSTS.values() for h in hs}))


def _bad_link(key, val, vod_hosts, src_hosts):
    from urllib.parse import urlsplit
    if val is None:
        return False
    if not isinstance(val, str):
        return True
    try:
        p = urlsplit(val)
        host, port = (p.hostname or ""), p.port
    except ValueError:
        return True
    if p.scheme != "https" or port is not None or p.username is not None or p.netloc.lower() != host:
        return True
    if key == "vod":
        return host not in vod_hosts
    return not any(host == h or host.endswith("." + h) for h in src_hosts)


def data_links(html, out_dir):
    """-> problems with links in the page's data and its lazy notes/ctx/pairs/h2h/vd/rt/plays/sim/major files."""
    vod_hosts, src_hosts = _link_hosts()
    errs, seen = [], set()
    # the page's own allowlist (template EXT_HOSTS) must match the build's, or the two would drift
    for kind, want in (("vod", set(vod_hosts)), ("src", set(src_hosts))):
        m = re.search(rf"^const EXT_HOSTS = \{{.*?\n\s*{kind}: \[([^\]]*)\]", html, re.M | re.S)
        if m and set(re.findall(r'"([^"]+)"', m.group(1))) != want:
            errs.append(f"the page's EXT_HOSTS.{kind} differs from the build's list ({'events.VOD_HOSTS' if kind == 'vod' else 'notes_facts.SOURCE_HOSTS'})")

    def walk(o, where):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("vod", "source_url") and _bad_link(k, v, vod_hosts, src_hosts):
                    seen.add(f"{where}: {k} {str(v)[:80]!r} is not https on an allowed host")
                # stream channels (events.stream_url, the Major files): a list of URLs on the VOD hosts
                if k == "stream":
                    for u in (v if isinstance(v, list) else [v]):
                        if _bad_link("vod", u, vod_hosts, src_hosts):
                            seen.add(f"{where}: stream {str(u)[:80]!r} is not https on an allowed host")
                walk(v, where)
        elif isinstance(o, list):
            for v in o:
                walk(v, where)
        elif isinstance(o, str):
            flat = "".join(c for c in o if c > " ").lower()
            if "javascript:" in flat or "vbscript:" in flat:
                seen.add(f"{where}: a javascript:/vbscript: URL {o[:80]!r}")

    for name, blob in re.findall(rf"^const ({'|'.join(_DATA_CONSTS)}) = (.*);$", html, re.M):
        try:
            walk(json.loads(blob), name)
        except ValueError:
            if re.search(r"(java|vb)script\s*:", blob, re.I):
                seen.add(f"{name}: contains javascript:")
    for d in _LAZY_DIRS:
        for root, _, files in os.walk(os.path.join(out_dir, d)):
            for fn in files:
                if fn.endswith(".json"):
                    p = os.path.join(root, fn)
                    try:
                        with open(p, encoding="utf-8") as f:
                            walk(json.load(f), os.path.relpath(p, out_dir).replace(os.sep, "/"))
                    except (OSError, ValueError) as e:
                        seen.add(f"{os.path.relpath(p, out_dir)}: unreadable ({e})")
    errs += sorted(seen)[:20]
    if len(seen) > 20:
        errs.append(f"... and {len(seen) - 20} more bad links")
    return errs


def team_slots(html, node, tmp):
    """Every event participant must count as a team on the page. Runs the page's own
    isTeamSlot (and REAL_TEAMS) on the built DATA: a name-only rule once read the team
    PRIVATE as an empty bracket slot, which hid it and its matches (1win Private Club #2).
    Pages without events (synthetic test pages) are skipped."""
    m = re.search(r"\bconst DATA = (\{.*\});$", html, re.M)
    if not m or '"events":' not in m.group(1):
        return []
    defs = re.findall(r"^const (?:REAL_TEAMS|isTeamSlot) = .*?;(?=\s*(?:</script>|$))", html, re.M)
    if not any(d.startswith("const isTeamSlot") for d in defs):
        return ["isTeamSlot not found: the team-slot check could not run"]
    p = os.path.join(tmp, "slots.js")
    with open(p, "w", encoding="utf-8") as f:
        f.write(f"const DATA = {m.group(1)};\nconst T = DATA.teams || {{}};\nconst EV = DATA.events || [];\n" + "\n".join(defs)
                + "\nconst bad = [];\nfor (const e of EV) for (const x of e.participants || []) if (!isTeamSlot(x.team)) bad.push(`${e.name}: ${x.team}`);"
                + "\nconsole.log(JSON.stringify(bad));\n")
    r = subprocess.run([node, p], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        return [f"team-slot check failed to run: {(r.stderr or r.stdout).strip()[:500]}"]
    bad = json.loads(r.stdout or "[]")
    return [f"event participants the page treats as empty slots (hidden): {', '.join(bad[:10])}"] if bad else []


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0] if argv else os.path.join("public", "index.html")
    errs = check(path)
    if errs:
        print(f"page_smoke: FAIL {path}", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"page_smoke: OK {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
