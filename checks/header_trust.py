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
  3. Access-Control-Allow-Origin is a string literal, or a module constant
     assigned once at top level from a literal or os.environ.get(NAME, literal),
     never an expression (an echoed Origin lets any website call the API); a
     gated endpoint never answers "*"; no file sends
     Access-Control-Allow-Credentials; send_header names are literals;
  4. no function builds a URL from the request: self.headers, client_address
     and HTTP_* are the only ways in, and 2 covers them. The site's own address
     comes from VERCEL_URL / FACEOFF_SITE_ORIGIN (environment, not the request);
  5. every served endpoint in api/ that is not in PUBLIC_ENDPOINTS is gated: it
     calls _beta.check and answers `no-store` (docs/security/04-price-from-browser.md).
     A gated endpoint never takes an "is_beta" / plan / user parameter: who the
     caller is comes only from the key. A new public endpoint goes in
     PUBLIC_ENDPOINTS with its reason. In api/, no string literal is compared
     (==, !=, in, compare_digest) with anything whose name has a key, token,
     secret, password or Authorization segment (sort_key and author do not),
     and no literal looks like a hard-coded token: a key is checked only
     against the hashes in FACEOFF_BETA_KEYS;
  6. server-side fetches (docs/security/14-ssrf.md): code opens a URL only through
     collectors/netsafe.py (https to a fixed host list, no file/ftp/data/http,
     no redirect to another host, every body capped), except the modules in
     FETCH_ALLOWED, whose hosts are written in the code; a raw urlopen /
     urllib.request.Request / http.client / socket.create_connection /
     build_opener / opener or handler, a reach into netsafe's private opener,
     or curl / wget run through subprocess / os.system, elsewhere fails
     (comments and docstrings are prose and are not matched). netsafe.open
     caps every body: callers rely on its DEFAULT_MAX_BYTES (16 MB) or pass
     their own max_bytes, never None or 0 (netsafe would quietly fall back to
     the default; the ban keeps every cap explicit where it is written);
  7. no framing (docs/security/18-clickjacking.md): vercel.json has an
     unconditional "/(.*)" header rule with X-Frame-Options DENY, a
     Content-Security-Policy holding frame-ancestors 'none', and
     X-Content-Type-Options nosniff, and no other rule sets those keys weaker;
  8. api/ holds only API_FILES and _*.py helpers, at the top level: a stray
     api/auth.ts, api/debug.py or api/x/y.py would be a new served endpoint;
  9. images cannot run script: vercel.json has an unconditional "/img/(.*)"
     rule, after every "/(.*)" rule that sets one, whose Content-Security-Policy
     holds `default-src 'none'`, `sandbox` and `frame-ancestors 'none'` and no
     script-src, so an SVG opened directly is inert;
 10. the live engine (engine/, docs/live-edge/d-engine.md) is a public server
     outside api/ and keeps the same rules: rules 2, 3 and 5's literal checks
     run on every engine/*.py (headers by literal name from ALLOWED_HEADERS |
     ENGINE_HEADERS only, a fixed Access-Control-Allow-Origin, no credentials,
     literal send_header names, no hard-coded secret), and the engine sends
     X-Frame-Options DENY, a CSP with frame-ancestors 'none' and nosniff on its
     responses (its own copy of rule 7: vercel.json does not cover it). Its
     data is public (owner decision 2026-11-02), so it is not gated, with one
     exception: /v1/oddslog (the props odds log's aggregate summary, private to
     beta testers) checks _beta.check and answers no-store; only
     api/oddslog_api.py calls it (no CORS header lets a browser send
     Authorization to the engine).

A new allowed header (e.g. x-vercel-forwarded-for for a per-IP limit, set by
Vercel and not by the client) goes in ALLOWED_HEADERS with its reason.

USAGE (repo root):  python checks/header_trust.py
Runs in the Vercel build, ci.yml and the pre-push hook. Stdlib only.
"""
import ast
import io
import json
import os
import re
import sys
import tokenize

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

ALLOWED_HEADERS = {
    "authorization",    # the beta key (api/_beta.py); later a signed session
}
ENGINE_HEADERS = {
    "x-faceoff-client-ip",  # engine/live_http.py, FACEOFF_PROXY=caddy, loopback peers only: picks a rate-limit
                            # bucket, nothing else; written by our own Caddy (engine/deploy/Caddyfile header_up),
                            # which replaces any client value; the global cap holds whatever it says
}
ENGINE_DIR = "engine"
PUBLIC_ENDPOINTS = {
    "notes_api.py",     # matchup notes: the same public data the page publishes
}
API_FILES = {                       # rule 8: everything api/ may hold, besides _*.py helpers
    "_beta.py",                     # the beta-key gate (a helper: Vercel serves no _*.py)
    "edge_api.py",                  # GET /api/edge_api, gated
    "notes_api.py",                 # GET /api/notes_api, public
    "oddslog_api.py",               # GET /api/oddslog_api, gated (relays the engine's /v1/oddslog)
    "requirements.txt",             # keeps the root requirements out of the functions
}
API_HELPER = re.compile(r"^_[a-z0-9_]+\.py$")
FETCH_ALLOWED = {
    "collectors/netsafe.py",        # the helper itself
    "checks/validate_freshness.py", # the site's own URL and Liquipedia, fixed (a check, never deployed)
}
RAW_FETCH = re.compile(r"\burlopen\b|\burllib\.request\.Request\b|\bhttp\.client\b|\bfrom\s+http\s+import\b"
                       r"|\bcreate_connection\b|\bbuild_opener\b|\bOpenerDirector\b|\bHTTPS?(?:Handler|Connection)\b"
                       r"|\bnetsafe\._")
CORS_CREDENTIALS = "access-control-allow-credentials"   # rule 3: never sent (no cookie or key rides a cross-site call)
# rule 5 works on whole name segments (snake_case and camelCase split), so author / sort_key /
# auth_scheme are not secrets; "key" counts alone or after a secret qualifier (api_key, betaKey)
SECRET_SEGMENT = re.compile(r"tokens?|secrets?|passw\w*|passphrase|authorization|apikeys?|bearer")
KEY_QUALIFIER = {"api", "beta", "access", "private", "secret", "auth", "session", "signing", "master", "bearer"}
WORD_SPLIT = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
SHELL_FETCH = re.compile(r"(?:^|[\s/\\\"'])(?:curl|wget)(?:\.exe)?(?:$|[\s\"'])", re.I)
SHELL_HINT = re.compile(r"curl|wget", re.I)   # cheap pre-filter: only such files are parsed for SHELL_FETCH
SHELL_CALLS = {"subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
               "subprocess.Popen", "os.system", "os.popen", "os.execvp", "os.spawnlp"}
TOKEN_LIKE = re.compile(r"^[A-Za-z0-9_+/=.~-]{20,}$")   # one unbroken run of 20+ key characters ...
TOKEN_MIX = (re.compile(r"[0-9]"), re.compile(r"[A-Za-z]"))   # ... holding both digits and letters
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


def _module_constants(tree):
    """{name: value} for names bound exactly once in the module, at its top level, to a string
    literal or os.environ.get("NAME", literal) (value: the literal / the default)."""
    bound = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            bound[n.id] = bound.get(n.id, 0) + 1
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            for name in n.names:
                bound[name] = bound.get(name, 0) + 2      # rebound from a function: never a constant
    out = {}
    for st in tree.body:
        if not (isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name)):
            continue
        name, v = st.targets[0].id, st.value
        if bound.get(name) != 1:
            continue
        if _literal(v) is not None:
            out[name] = v.value
        elif isinstance(v, ast.Call) and ast.unparse(v.func) == "os.environ.get" and len(v.args) == 2 \
                and not v.keywords and all(_literal(a) is not None for a in v.args):
            out[name] = v.args[1].value
    return out


def _mentions_secret(node):
    """Does this expression name something like a key, token, secret, password or Authorization?"""
    for n in ast.walk(node):
        word = n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else _literal(n)
        segs = [s.lower() for s in WORD_SPLIT.findall(word or "")]
        if any(SECRET_SEGMENT.fullmatch(s) for s in segs) or segs in (["key"], ["keys"]) \
                or any(s in ("key", "keys") and i and segs[i - 1] in KEY_QUALIFIER for i, s in enumerate(segs)):
            return True
    return False


def _str_literals(node):
    """The non-empty string literals of a literal or a literal tuple / list / set."""
    items = node.elts if isinstance(node, (ast.Tuple, ast.List, ast.Set)) else [node]
    return [x for x in map(_literal, items) if x]


def secret_violations(tree, rel):
    """Rule 5: no hard-coded secret in api/ code: a literal compared with a key-like value, or a
    literal that looks like a token."""
    out = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for i, op in enumerate(node.ops):
                a, b = sides[i], sides[i + 1]
                if isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot, ast.In, ast.NotIn)) and (
                        (_str_literals(b) and _mentions_secret(a)) or (_str_literals(a) and _mentions_secret(b))):
                    out.append(f"{rel}:{line}: compares a key-like value with a string literal "
                               "(a key is checked only against the hashes in FACEOFF_BETA_KEYS)")
        elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)) \
                and (getattr(node.func, "attr", None) or getattr(node.func, "id", None)) == "compare_digest" \
                and any(_literal(a) for a in node.args):
            out.append(f"{rel}:{line}: compare_digest against a string literal (a hard-coded secret)")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and TOKEN_LIKE.match(node.value) \
                and all(rx.search(node.value) for rx in TOKEN_MIX):
            out.append(f"{rel}:{line}: a {len(node.value)}-character literal that looks like a token or key")
    return out


def api_violations(path, gated=False, allowed=None):
    """Header reads, CORS values and hard-coded secrets in one api/ (or engine/) file that break the rules."""
    allowed = ALLOWED_HEADERS if allowed is None else allowed
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src, path)
    rel = os.path.relpath(path, paths.ROOT).replace("\\", "/")
    out = secret_violations(tree, rel)
    consts = _module_constants(tree)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if _is_headers(node):
            up = parents.get(node)
            if isinstance(up, ast.Subscript) and up.value is node:            # headers["X"]
                name = _literal(up.slice)
                if name is None or name.lower() not in allowed:
                    out.append(f"{rel}:{line}: reads header {name or '<computed>'!r}")
            elif isinstance(up, ast.Attribute) and up.value is node:          # headers.<method>
                call = parents.get(up)
                if up.attr not in HEADER_METHODS or not isinstance(call, ast.Call):
                    out.append(f"{rel}:{line}: walks the request headers (.{up.attr})")
                else:
                    name = _literal(call.args[0]) if call.args else None
                    if name is None or name.lower() not in allowed:
                        out.append(f"{rel}:{line}: reads header {name or '<computed>'!r}")
            elif isinstance(up, (ast.For, ast.comprehension)) and up.iter is node:
                out.append(f"{rel}:{line}: iterates the request headers")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.upper().startswith("HTTP_") and len(node.value) > 5:
            out.append(f"{rel}:{line}: reads CGI header {node.value!r}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.strip().lower() == CORS_CREDENTIALS:
            out.append(f"{rel}:{line}: sends Access-Control-Allow-Credentials (cross-site calls carry no credentials)")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "send_header":
            name = _literal(node.args[0]) if node.args else None
            if name is None:
                out.append(f"{rel}:{line}: send_header with a computed header name (write it as a literal)")
            elif name.lower() == "access-control-allow-origin":
                v = node.args[1] if len(node.args) >= 2 else None
                val = _literal(v) if isinstance(v, ast.Constant) else consts.get(v.id) if isinstance(v, ast.Name) else None
                if val is None:
                    out.append(f"{rel}:{line}: Access-Control-Allow-Origin is computed, not fixed (a string "
                               "literal, or a module constant set once from a literal / os.environ.get(NAME, literal))")
                elif gated and val.strip() == "*":
                    out.append(f"{rel}:{line}: gated endpoint answers Access-Control-Allow-Origin \"*\" "
                               "(only the site's own origin may call it)")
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
                src = open(os.path.join(dirpath, f), encoding="utf-8").read()
                fetch, shell, net = RAW_FETCH.search(src), SHELL_HINT.search(src), "netsafe" in src
                if not (fetch or shell or net):     # most files: nothing to parse
                    continue
                tree = ast.parse(src, rel)
                if fetch:
                    for n, line in enumerate(_code_lines(src, tree), 1):
                        if RAW_FETCH.search(line):
                            out.append(f"{rel}:{n}: opens a URL without collectors/netsafe.py (docs/security/14)")
                if shell:
                    out += _shell_fetch_violations(tree, rel)
                if net:
                    out += _cap_violations(tree, rel)
    out += _default_cap_violations(root)
    return out


def _code_lines(src, tree):
    """The source lines with comments and docstrings blanked (prose may name urlopen; code may not).
    Other string literals stay: getattr(urllib.request, "urlopen") is still a raw fetch."""
    lines = re.split(r"\r\n|\r|\n", src)   # the line breaks ast counts (splitlines also splits on \f, \x1c ...)
    chars = lambda r, c: len(lines[r - 1].encode("utf-8")[:c].decode("utf-8", "ignore"))   # ast: byte columns
    spans = []                                  # ((row, col), (end row, end col)) in characters, rows from 1
    for n in ast.walk(tree):
        body = getattr(n, "body", None)
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body \
                and isinstance(body[0], ast.Expr) and _literal(body[0].value) is not None:
            d = body[0].value
            spans.append(((d.lineno, chars(d.lineno, d.col_offset)), (d.end_lineno, chars(d.end_lineno, d.end_col_offset))))
    try:
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            if t.type == tokenize.COMMENT:
                spans.append((t.start, t.end))
    except (tokenize.TokenError, SyntaxError):
        pass
    for (r0, c0), (r1, c1) in spans:
        for r in range(r0, r1 + 1):
            s = lines[r - 1]
            a = c0 if r == r0 else 0
            b = c1 if r == r1 else len(s)
            lines[r - 1] = s[:a] + " " * (b - a) + s[b:]
    return lines


def _shell_fetch_violations(tree, rel):
    """A subprocess / os.system call that runs curl or wget fetches past netsafe as surely as urlopen."""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and ast.unparse(n.func) in SHELL_CALLS \
                and any(SHELL_FETCH.search(s) for a in n.args for x in ast.walk(a) if (s := _literal(x))):
            out.append(f"{rel}:{n.lineno}: runs curl / wget (fetch through collectors/netsafe.py; docs/security/14)")
    return out


def _cap_violations(tree, rel):
    """A netsafe.open call never passes max_bytes=None / 0: netsafe would quietly fall back to
    DEFAULT_MAX_BYTES, so the ban keeps every cap written where it applies."""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "open" \
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "netsafe":
            for k in n.keywords:
                if k.arg == "max_bytes" and isinstance(k.value, ast.Constant) and not k.value.value:
                    out.append(f"{rel}:{n.lineno}: netsafe.open(max_bytes={k.value.value!r}): leave it out for "
                               "DEFAULT_MAX_BYTES or pass a smaller cap (docs/security/14)")
    return out


def _int_expr(node):
    """The value of an int literal or a product of them (16 * 1024 * 1024), else None."""
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        a, b = _int_expr(node.left), _int_expr(node.right)
        return a * b if a is not None and b is not None else None
    return None


def _default_cap_violations(root):
    """netsafe.open's own default caps every body: max_bytes defaults to DEFAULT_MAX_BYTES, a positive int."""
    rel = "collectors/netsafe.py"
    try:
        tree = ast.parse(open(os.path.join(root, rel), encoding="utf-8").read(), rel)
    except (OSError, SyntaxError):
        return [f"{rel}: cannot read; fetch caps are unchecked"]
    cap = next((_int_expr(st.value) for st in tree.body if isinstance(st, ast.Assign)
                and [ast.unparse(t) for t in st.targets] == ["DEFAULT_MAX_BYTES"]), None)
    fn = next((st for st in tree.body if isinstance(st, ast.FunctionDef) and st.name == "open"), None)
    args = fn.args if fn else None
    default = None
    if args:
        pos = [a.arg for a in args.args]
        defaults = dict(zip(pos[len(pos) - len(args.defaults):], args.defaults))
        defaults.update((a.arg, d) for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None)
        default = ast.unparse(defaults["max_bytes"]) if "max_bytes" in defaults else None
    if not (isinstance(cap, int) and cap > 0) or default != "DEFAULT_MAX_BYTES":
        return [f"{rel}: open() must default max_bytes to DEFAULT_MAX_BYTES, a positive int "
                "(no response is read uncapped; docs/security/14)"]
    return []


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


def _vercel(root):
    """(vercel.json as a dict, None) or (None, the reason it cannot be read)."""
    try:
        return json.load(open(os.path.join(root, "vercel.json"), encoding="utf-8")), None
    except (OSError, ValueError) as e:
        return None, e.__class__.__name__


def _csp(value):
    """A Content-Security-Policy as its normalised directives ("default-src 'none'", "sandbox", ...)."""
    return {" ".join(d.lower().split()) for d in str(value).split(";")} - {""}


IMG_CSP_NEEDS = {"default-src 'none'", "sandbox",
                 "frame-ancestors 'none'"}   # Vercel may let this header replace the site-wide CSP


def image_violations(root):
    """Rule 9: the unconditional "/img/(.*)" rule, after every catch-all CSP, sandboxes images
    (default-src 'none', sandbox, frame-ancestors 'none', no script-src)."""
    cfg, err = _vercel(root)
    if cfg is None:
        return [f"vercel.json: cannot read ({err}); the image headers are unchecked"]
    rules = cfg.get("headers") or []
    sets_csp = [i for i, r in enumerate(rules)
                if any(h.get("key", "").lower() == "content-security-policy" for h in r.get("headers") or [])]
    for i in sets_csp:
        r = rules[i]
        if r.get("source") == "/img/(.*)" and not r.get("has") and not r.get("missing") \
                and all(j < i for j in sets_csp if rules[j].get("source") == "/(.*)"):
            csp = set().union(*(_csp(h.get("value", "")) for h in r["headers"]
                                if h.get("key", "").lower() == "content-security-policy"))
            if IMG_CSP_NEEDS <= csp and not any(d.startswith("script-src") for d in csp):
                return []
    return ["vercel.json: \"/img/(.*)\" needs Content-Security-Policy with default-src 'none' and sandbox "
            "(an SVG opened directly would run script as the site); also frame-ancestors 'none', no script-src, "
            "unconditional and after the \"/(.*)\" rule"]


def layout_violations(root):
    """Rule 8: api/ holds API_FILES and top-level _*.py helpers only (any other file would be served)."""
    api, out = os.path.join(root, "api"), []
    for d, dirs, files in os.walk(api):
        pyc = os.path.basename(d) == "__pycache__"
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), api).replace("\\", "/")
            if pyc and f.endswith(".pyc"):
                continue
            if rel not in API_FILES and not API_HELPER.match(rel):
                out.append(f"api/{rel}: not an allowed api/ file (API_FILES or a top-level _*.py helper; "
                           "a new endpoint is added there with its gate)")
    return out


def frame_violations(root):
    """vercel.json must refuse framing on every response (rule 7, docs/security/18)."""
    cfg, err = _vercel(root)
    if cfg is None:
        return [f"vercel.json: cannot read ({err}); the anti-framing headers are unchecked"]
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


def engine_violations(root):
    """Rule 10: engine/ reads, CORS values and secrets as api/, and its responses refuse framing."""
    d = os.path.join(root, ENGINE_DIR)
    if not os.path.isdir(d):
        return []
    out, sent = [], {}
    for f in sorted(os.listdir(d)):
        if not f.endswith(".py"):
            continue
        path = os.path.join(d, f)
        out += api_violations(path, allowed=ALLOWED_HEADERS | ENGINE_HEADERS)
        for n in ast.walk(ast.parse(open(path, encoding="utf-8").read(), path)):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "send_header" \
                    and len(n.args) >= 2 and _literal(n.args[0]) and _literal(n.args[1]) is not None:
                sent.setdefault(_literal(n.args[0]).lower(), set()).add(_literal(n.args[1]))
    if sent:
        for key, what in (("x-frame-options", "X-Frame-Options: DENY"),
                          ("content-security-policy", "Content-Security-Policy with frame-ancestors 'none'"),
                          ("x-content-type-options", "X-Content-Type-Options: nosniff")):
            vals = sent.get(key, set())
            if not vals or not all(_frame_ok(key, v) for v in vals):
                out.append(f"{ENGINE_DIR}/: responses must send {what} (rule 10; docs/security/18)")
    return out


def violations(root=None):
    root = root or paths.ROOT
    out = framework_files(root) + fetch_violations(root) + frame_violations(root) + image_violations(root)
    out += layout_violations(root) + engine_violations(root)
    api = os.path.join(root, "api")
    for f in sorted(os.listdir(api)) if os.path.isdir(api) else []:
        if f.endswith(".py"):
            gated = not f.startswith("_") and f not in PUBLIC_ENDPOINTS
            out += api_violations(os.path.join(api, f), gated)
            if gated:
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
        print("header_trust: what the server trusts, serves and fetches (docs/security/01, 04, 14, 18)")
        for b in bad:
            print("  " + b)
        print(f"  allowed headers: {sorted(ALLOWED_HEADERS)}; add one there only with its reason")
        return 1
    print(f"header_trust: OK (api/ reads only {sorted(ALLOWED_HEADERS)}, engine/ also {sorted(ENGINE_HEADERS)}; "
          "no Next.js or middleware)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
