#!/usr/bin/env python3
"""
header_trust.py -- no request header the visitor controls decides anything
(docs/security/01-nextjs-header.md, 16-reset-poisoning.md).

Every request header is written by the client, so a header can carry the
caller's key and nothing else. CVE-2025-29927 (Next.js) let one header,
x-middleware-subrequest, skip every middleware check; X-Forwarded-Host in a
built link is how reset links get poisoned. This check fails the build when
code that would open either door appears:

  1. no Next.js and no middleware: no next.config.*, no middleware.{js,ts,...},
     no package.json depending on "next";
  2. functions in api/ read only the headers in ALLOWED_HEADERS, by literal
     name (headers.get("X") / headers["X"]); a computed name, or walking the
     headers (items(), keys(), iteration), fails, as does a CGI-style
     environ "HTTP_*" read;
  3. Access-Control-Allow-Origin is a literal or a module constant, never an
     expression (an echoed Origin lets any website call the API);
  4. no function builds a URL from the request: self.headers, client_address
     and HTTP_* are the only ways in, and 2 covers them. The site's own address
     comes from VERCEL_URL / FACEOFF_SITE_ORIGIN (environment, not the request);
  5. every served endpoint in api/ that is not in PUBLIC_ENDPOINTS is gated: it
     calls _beta.check and answers `no-store` (docs/security/04-price-from-browser.md).
     A gated endpoint never takes an "is_beta" / plan / user parameter: who the
     caller is comes only from the key. A new public endpoint goes in
     PUBLIC_ENDPOINTS with its reason;
  6. server-side fetches (docs/security/14-ssrf.md): code opens a URL only through
     collectors/netsafe.py (https to a fixed host list, no file/ftp/data/http,
     no redirect to another host), except the modules in FETCH_ALLOWED, whose
     hosts are written in the code; a new raw urlopen / http.client /
     socket.create_connection / build_opener elsewhere fails;
  7. no framing (docs/security/18-clickjacking.md): vercel.json has an
     unconditional "/(.*)" header rule with X-Frame-Options DENY, a
     Content-Security-Policy holding frame-ancestors 'none', and
     X-Content-Type-Options nosniff, and no other rule sets those keys weaker.

A new allowed header (e.g. x-vercel-forwarded-for for a per-IP limit, set by
Vercel and not by the client) goes in ALLOWED_HEADERS with its reason.

USAGE (repo root):  python checks/header_trust.py
Runs in the Vercel build, ci.yml and the pre-push hook. Stdlib only.
"""
import ast
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

ALLOWED_HEADERS = {
    "authorization",    # the beta key (api/_beta.py); later a signed session
}
PUBLIC_ENDPOINTS = {
    "notes_api.py",     # matchup notes: the same public data the page publishes
}
FETCH_ALLOWED = {
    "collectors/netsafe.py",        # the helper itself
    "collectors/lpfetch.py",        # liquipedia.net API, fixed URL
    "edge/polymarket.py",           # Polymarket's gamma / clob APIs, fixed URLs
    "checks/validate_freshness.py", # the site's own URL and Liquipedia, fixed
    "api/notes_api.py",             # its own deployment's host (VERCEL_URL), 12-hex version only
}
RAW_FETCH = re.compile(r"\burlopen\(|\bhttp\.client\b|\bcreate_connection\(|\bbuild_opener\(")
HEADER_METHODS = {"get"}                  # headers.get("Name"[, default]) only
SKIP_DIRS = {".git", "node_modules", "data", "public", "out", "__pycache__", ".venv", "venv", ".claude"}
FRAMEWORK = re.compile(r"^(next\.config\.[cm]?[jt]s|middleware\.(?:[cm]?[jt]sx?))$", re.I)


def framework_files(root):
    """Paths that would bring in Next.js or edge middleware."""
    bad = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            p = os.path.relpath(os.path.join(d, f), root).replace("\\", "/")
            if FRAMEWORK.match(f):
                bad.append(f"{p}: Next.js / middleware file")
            elif f == "package.json":
                try:
                    pkg = json.load(open(os.path.join(d, f), encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                if "next" in deps:
                    bad.append(f"{p}: depends on next")
    return bad


def _is_headers(node):
    """`headers` or `<anything>.headers`."""
    return (isinstance(node, ast.Name) and node.id == "headers") or \
           (isinstance(node, ast.Attribute) and node.attr == "headers")


def _literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def api_violations(path):
    """Header reads and CORS values in one api/ file that break the rule."""
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src, path)
    rel = os.path.relpath(path, paths.ROOT).replace("\\", "/")
    out = []
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if _is_headers(node):
            up = parents.get(node)
            if isinstance(up, ast.Subscript) and up.value is node:            # headers["X"]
                name = _literal(up.slice)
                if name is None or name.lower() not in ALLOWED_HEADERS:
                    out.append(f"{rel}:{line}: reads header {name or '<computed>'!r}")
            elif isinstance(up, ast.Attribute) and up.value is node:          # headers.<method>
                call = parents.get(up)
                if up.attr not in HEADER_METHODS or not isinstance(call, ast.Call):
                    out.append(f"{rel}:{line}: walks the request headers (.{up.attr})")
                else:
                    name = _literal(call.args[0]) if call.args else None
                    if name is None or name.lower() not in ALLOWED_HEADERS:
                        out.append(f"{rel}:{line}: reads header {name or '<computed>'!r}")
            elif isinstance(up, (ast.For, ast.comprehension)) and up.iter is node:
                out.append(f"{rel}:{line}: iterates the request headers")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.upper().startswith("HTTP_") and len(node.value) > 5:
            out.append(f"{rel}:{line}: reads CGI header {node.value!r}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "send_header" and len(node.args) >= 2 \
                and (_literal(node.args[0]) or "").lower() == "access-control-allow-origin":
            v = node.args[1]
            if not (isinstance(v, ast.Constant) or isinstance(v, ast.Name)):
                out.append(f"{rel}:{line}: Access-Control-Allow-Origin is computed, not fixed")
    return out


def fetch_violations(root):
    """Code outside FETCH_ALLOWED that opens a URL without collectors/netsafe.py."""
    out = []
    for d in paths.CODE_DIRS:
        top = os.path.join(root, d)
        for dirpath, dirs, files in os.walk(top):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for f in files:
                if not f.endswith(".py"):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, f), root).replace("\\", "/")
                if rel in FETCH_ALLOWED or rel == "checks/header_trust.py":   # this file names them
                    continue
                for n, line in enumerate(open(os.path.join(dirpath, f), encoding="utf-8"), 1):
                    if RAW_FETCH.search(line.split("#", 1)[0]):
                        out.append(f"{rel}:{n}: opens a URL without collectors/netsafe.py (docs/security/14)")
    return out


def _frame_ok(key, value):
    """Is this (header, value) the anti-framing / nosniff setting rule 7 needs? None: not one of its keys."""
    k, v = key.lower(), " ".join(str(value).lower().split())
    if k == "x-frame-options":
        return v == "deny"
    if k == "content-security-policy":
        return any(d.strip() == "frame-ancestors 'none'" for d in v.split(";"))
    if k == "x-content-type-options":
        return v == "nosniff"
    return None


def frame_violations(root):
    """vercel.json must refuse framing on every response (rule 7, docs/security/18)."""
    try:
        cfg = json.load(open(os.path.join(root, "vercel.json"), encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"vercel.json: cannot read ({e.__class__.__name__}); the anti-framing headers are unchecked"]
    need = {"x-frame-options": "X-Frame-Options: DENY",
            "content-security-policy": "Content-Security-Policy with frame-ancestors 'none'",
            "x-content-type-options": "X-Content-Type-Options: nosniff"}
    have, out = set(), []
    for rule in cfg.get("headers") or []:
        catch_all = rule.get("source") == "/(.*)" and not rule.get("has") and not rule.get("missing")
        for h in rule.get("headers") or []:
            ok = _frame_ok(h.get("key", ""), h.get("value", ""))
            if ok is None:
                continue
            if not ok:   # a later or narrower rule would override the safe value
                out.append(f"vercel.json: {rule.get('source')!r} sets {h.get('key')}: {h.get('value')!r} "
                           f"(must stay {need[h['key'].lower()]}; docs/security/18)")
            elif catch_all:
                have.add(h["key"].lower())
    for k in need:
        if k not in have:
            out.append(f"vercel.json: no unconditional \"/(.*)\" header rule with {need[k]} (docs/security/18)")
    return out


def violations(root=None):
    root = root or paths.ROOT
    out = framework_files(root) + fetch_violations(root) + frame_violations(root)
    api = os.path.join(root, "api")
    for f in sorted(os.listdir(api)) if os.path.isdir(api) else []:
        if f.endswith(".py"):
            out += api_violations(os.path.join(api, f))
            if not f.startswith("_") and f not in PUBLIC_ENDPOINTS:
                out += gate_violations(os.path.join(api, f))
    return out


def gate_violations(path):
    """A served, non-public endpoint must call _beta.check and answer no-store."""
    tree = ast.parse(open(path, encoding="utf-8").read(), path)
    rel = os.path.relpath(path, paths.ROOT).replace("\\", "/")
    calls = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "check"
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "_beta" for n in ast.walk(tree))
    no_store = any(isinstance(n, ast.Constant) and isinstance(n.value, str) and "no-store" in n.value
                   for n in ast.walk(tree))
    out = []
    if not calls:
        out.append(f"{rel}: gated endpoint does not call _beta.check (or add it to PUBLIC_ENDPOINTS with a reason)")
    if not no_store:
        out.append(f"{rel}: gated endpoint does not send Cache-Control no-store")
    return out


def main():
    bad = violations()
    if bad:
        print("header_trust: what the server trusts and fetches (docs/security/01, 04, 14)")
        for b in bad:
            print("  " + b)
        print(f"  allowed headers: {sorted(ALLOWED_HEADERS)}; add one there only with its reason")
        return 1
    print(f"header_trust: OK (api/ reads only {sorted(ALLOWED_HEADERS)}; no Next.js or middleware)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
