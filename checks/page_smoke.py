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
  * every build placeholder was filled (no /*__X__*/ left) and the data
    constants the page cannot start without are not null (DATA, FIXTURES,
    RESULTS, META), and the page's bundle version is set;
  * the page script parses: `node --check` on the inline script. This is
    the check that catches a typo or a duplicate declaration, which would
    otherwise ship a blank page. Node is present on Vercel and GitHub's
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
    `vod` / `source_url` in the inlined data and the lazy notes/ctx/pairs/sim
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
)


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
    for name in REQUIRED:
        m = re.search(rf"const {name} = (.)", html)
        if not m:
            errs.append(f"const {name} is missing")
        elif m.group(1) == "n" and re.search(rf"const {name} = null\b", html):
            errs.append(f"const {name} is null (the build did not inline it)")
    if not re.search(r"const PAGE_BUNDLE_VERSION = \d+;", html):
        errs.append("PAGE_BUNDLE_VERSION is missing")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    if not scripts:
        errs.append("no inline script")
        return errs
    errs += third_party(html, scripts)
    errs += data_links(html, os.path.dirname(os.path.abspath(path)))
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
        if not errs:
            errs += team_slots(html, node, tmp)
    return errs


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
_LAZY_DIRS = ("notes", "ctx", "pairs", "sim")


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
    """-> problems with links in the page's data and its lazy notes/ctx/pairs/sim files."""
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
