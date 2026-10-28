# 01. Next.js header (middleware bypass and trusting client-set request headers)

**Verdict:** Not exposed (but must stay that way). Face-Off is not Next.js, has no middleware
of any kind, and no server code reads a client-settable header to decide anything except the
`Authorization` bearer key, which is the right header for that job.
**Severity if exploited:** High. Today the only gated thing is the beta endpoint, which
returns an empty list. Once Live Edge data, accounts or paid plans sit behind a gate, a
header-trust bypass would hand them out to anyone.

## In plain English

Many sites put a "bouncer" in front of their pages: a small piece of code (Next.js calls it
*middleware*) that checks "is this person logged in / allowed?" before the real page runs. In
March 2025 it came out that Next.js's bouncer could be told, with one made-up line in the
request (`x-middleware-subrequest: ...`), "I'm one of you, skip me". The bouncer then let the
request straight through. Anything behind it was open: admin pages, paid content, user data.

The wider lesson: **anything in a request's headers can be typed by the visitor.** Headers
like `X-Forwarded-For` ("my IP is..."), `X-Forwarded-Host` ("I came to site...") or
`X-Original-URL` ("I really asked for page...") look official, but unless your host overwrites
them, an attacker writes whatever they want there. Code that says "if the IP is ours, allow
it" or "build the reset-password link from the Host header" can be fooled.

For Face-Off: there is no bouncer to bypass, and the one door with a lock (`/api/edge_api`,
the beta endpoint) checks a secret key on every request inside the function itself. Sending
the bypass header, or fake IP/host headers, gets the same "beta testers only" refusal as
anyone else. Verified on the live site.

## How the attack works

**CVE-2025-29927 (Next.js, CVSS 9.1).** Next.js sends internal sub-requests with an
`x-middleware-subrequest` header so middleware does not run recursively forever. The server
trusted that header even when it came from the outside: if its value listed the middleware's
name (`middleware`, `src/middleware`, `pages/_middleware`) enough times (5 in v13.2+, the
recursion limit), Next.js skipped the middleware and served the route directly. Any app that
did authorization only in middleware (redirect-to-login, admin checks, CSP or geo-blocking)
was bypassed with one header, no credentials:

```
GET /admin HTTP/1.1
x-middleware-subrequest: middleware:middleware:middleware:middleware:middleware
```

Affected 11.1.4 to 15.2.2; fixed in 12.3.5, 13.5.9, 14.2.25, 15.2.3. Self-hosted
`next start` / standalone deployments were exploitable; Vercel and Netlify hosted apps were
protected at the platform edge. EPSS is above 99%: it was widely scanned for and exploited
within days. Found by Rachid Allam (zhero) and Yasser Allam (inzo_).

**The broader class: trusting client-set headers.**
- `X-Forwarded-For` / `X-Real-IP`: IP allowlists ("admin only from our office"), rate
  limits, audit logs. Spoofable unless the edge overwrites them. (Vercel does: see below.)
- `Host` / `X-Forwarded-Host`: password-reset poisoning (the reset link points at the
  attacker's domain), web-cache poisoning, routing to internal virtual hosts, SSRF when
  server code fetches `https://{Host}/...` (PortSwigger "Host header attacks").
- `X-Original-URL` / `X-Rewrite-URL`: some frameworks (Symfony, IIS/URL Rewrite) route on
  them, so a front-end ACL that blocks `/admin` is bypassed by requesting `/` with
  `X-Original-URL: /admin` (PortSwigger access-control labs).
- `Origin` / `Referer` as authentication: CORS only stops *browsers* reading a response;
  `curl` sends any `Origin` it likes. CORS is never an access control on its own.
- Framework-internal headers in general (`x-middleware-*`, `x-nextjs-*`, `x-invoke-*`,
  `x-vercel-*` set by a client): if code branches on them, assume a client can set them
  unless the platform strips them.

## Does it apply to Face-Off?

### 1. Not Next.js, no middleware, no edge routing

- No `package.json`, `next.config.*`, `middleware.(js|ts)`, `_middleware.*` or any
  `.js/.ts/.mjs` file is tracked in git, now or in history
  (`git ls-files` and `git log --all -- 'middleware*' package.json 'next.config*' '*.ts'`
  both return nothing).
- `vercel.json:3` sets `"framework": null`; the build is a Python script
  (`vercel.json:5`, `scripts/vercel-build.sh:2`) that writes static files to `public/`
  (`vercel.json:6`). `vercel.json` has only `headers` (cache rules) and `functions`; no
  `rewrites`, `redirects`, `routes` or `has`/`missing` conditions that route on a header.
- The only server code is two Python functions in `api/` (`notes_api.py`, `edge_api.py`) plus
  the non-served helper `api/_beta.py`. Vercel's Routing Middleware for non-Next projects
  requires a root `middleware.js/ts`, which does not exist.

### 2. Every place the server reads a request header

A repo-wide grep for `headers.get`, `self.headers`, `X-Forwarded`, `X-Real-IP`,
`X-Original`, `X-Rewrite`, `X-Middleware`, `X-Vercel`, `HTTP_HOST`, `client_address`
(Python, HTML, JSON, shell, YAML; `data/` excluded) finds exactly these:

| Where | Header | Decision | Verdict |
|---|---|---|---|
| `api/edge_api.py:61` -> `api/_beta.py:63` | `Authorization` | Beta gate: `Bearer <key>`, key must match `^[A-Za-z0-9_-]{43}$` (`_beta.py:39,73`), SHA-256 compared with `hmac.compare_digest` against every entry of env `FACEOFF_BETA_KEYS`, no early exit (`_beta.py:75-80`); empty or missing allowlist admits nobody (`_beta.py:73`). | Safe. This is the one header that is *meant* to carry a client credential; the secret is what's checked, not the header's presence. |
| `collectors/lpfetch.py:111,129`, `collectors/notes_fetch.py:306` | `Content-Encoding`, `Retry-After` | *Response* headers from Liquipedia etc. on outgoing requests. `Retry-After` is clamped by `MAX_RETRY_AFTER`. | Not request-header trust; safe. |

Nothing else. In particular:
- **No IP-based logic anywhere.** No allowlist, rate limit or log keyed on `X-Forwarded-For`.
- **`notes_api.py` reads no headers at all**: it decides only from the query string
  (`notes_api.py:179` `urlparse(self.path).query`), validated by `_param` (length cap 80),
  `_VER` and `_DAY` regexes (`notes_api.py:102-159`).
- **No Host-header use.** The one place the server builds a URL to itself,
  `notes_api.py:76-80` (`_load_remote`), takes the host from Vercel's environment variables
  `VERCEL_URL` / `VERCEL_PROJECT_PRODUCTION_URL`, *not* from the request's `Host` or
  `X-Forwarded-Host`, and the path is fixed (`/notes/inputs-{version}.json`, `version` already
  checked against `^[0-9a-f]{12}$`). This is exactly the pattern that avoids Host-header SSRF
  and cache poisoning. Good.
- **No routing on `X-Original-URL` / `X-Rewrite-URL`**: Python's `BaseHTTPRequestHandler`
  uses the request line only, and neither handler looks at those headers.

### 3. CORS / Origin

- `edge_api.py:27,42-43`: `Access-Control-Allow-Origin` is a **fixed** value
  (`FACEOFF_SITE_ORIGIN`, default `https://faceoffcs.com`), never a reflection of the
  request's `Origin`; `Vary: Origin, Authorization`; `Cache-Control: private, no-store` and
  `Vercel-CDN-Cache-Control: no-store` (`edge_api.py:49-50`). No
  `Access-Control-Allow-Credentials` (the key is a header, not a cookie). CORS here only
  limits which *browser* pages may read the answer; the real lock is the key, so a forged
  `Origin` from curl gains nothing. Correct design.
- `notes_api.py:171,186`: `Access-Control-Allow-Origin: *` on public, unauthenticated notes
  data. Fine: the data is public and nothing is credentialed.
- Minor observation: the live site's page is served at `https://www.faceoffcs.com`, while the
  edge function's allowed origin is the apex `https://faceoffcs.com`. The beta page calls
  `/api/edge_api` same-origin (`viewer/template.html:6020`), so CORS is not involved and this
  does not break or weaken anything. Worth knowing if the API is ever called cross-origin.

### 4. The browser side

The page decides nothing security-relevant from headers. The beta page only *sends*
`Authorization: Bearer <key>` (`viewer/template.html:6020`) and treats the server's 401 as
final (`template.html:6023-6025`); "nothing beta is in this page's data"
(`template.html:6011-6013`). The one URL override, `?notesapi=`, is a query parameter
restricted to `http://127.0.0.1` / `localhost` (`template.html:7312-7315`).

### 5. Live checks (15 requests, 2026-10-28 00:07-00:09 UTC)

Apex `https://faceoffcs.com` answered every request (`HEAD /`, `GET /api/edge_api`,
`GET /robots.txt`, with curl's and with a Chrome User-Agent) with the Vercel Security
Checkpoint:

```
HTTP/1.1 403 Forbidden
Server: Vercel
X-Vercel-Mitigated: challenge
<title>Vercel Security Checkpoint</title>
```

So the apex currently challenges non-browser clients (Attack Challenge Mode, a firewall rule
or bot protection; possibly triggered by other research agents running at the same time; I
could not tell which from outside). The remaining checks went to `https://www.faceoffcs.com`
(DNS: CNAME to `*.vercel-dns-017.com`, Vercel IPs), which serves normally.

**No key** - `curl -D - https://www.faceoffcs.com/api/edge_api`
```
HTTP/1.1 401 Unauthorized
Access-Control-Allow-Origin: https://faceoffcs.com
Cache-Control: private, no-store
Vary: Origin, Authorization
Www-Authenticate: Bearer realm="faceoff-beta"
{"ok":false,"error":{"code":"BETA_ONLY","message":"This endpoint is for beta testers only."}}
```

**CVE-2025-29927 bypass header** - same request plus
`x-middleware-subrequest: middleware:middleware:middleware:middleware:middleware`:
identical `401 Unauthorized` and `BETA_ONLY` body.

**Forged proxy headers + bogus well-formed key** - plus `X-Forwarded-For: 127.0.0.1`,
`X-Real-IP: 127.0.0.1`, `X-Original-URL: /api/edge_api`, `X-Rewrite-URL: /`,
`X-Forwarded-Host: localhost`, `Authorization: Bearer AAAA...A` (43 chars): identical `401`.

**Preflight from a foreign origin** - `OPTIONS /api/edge_api` with
`Origin: https://evil.example`:
```
HTTP/1.1 204 No Content
Access-Control-Allow-Origin: https://faceoffcs.com     <- fixed, not reflected
Access-Control-Allow-Headers: Authorization
```

**Notes API, foreign origin, no params** - `400 Bad Request`, `Access-Control-Allow-Origin: *`,
structured `BAD_REQUEST` error (public data, as designed).

**Host poisoning** - `HEAD /` with `X-Forwarded-Host: evil.example`, `X-Host: evil.example`:
`200 OK`, `X-Vercel-Cache: HIT`, no `Location` header and no `evil` anywhere in the headers.

**Framework fingerprints** - `HEAD https://www.faceoffcs.com/`:
```
HTTP/1.1 200 OK
Server: Vercel
Strict-Transport-Security: max-age=63072000
X-Vercel-Cache: HIT
X-Vercel-Id: iad1::...
Access-Control-Allow-Origin: *
```
No `X-Powered-By`, no `x-nextjs-*`, no `x-middleware-*`, no `Set-Cookie`.
`GET /_next/static/chunks/main.js` -> `404`; a made-up path -> `404`,
`X-Vercel-Error: NOT_FOUND`, plain text. The only fingerprint is "hosted on Vercel", which is
public anyway (DNS) and harmless.

Side notes for other items, not this one: the page sends no `Content-Security-Policy`,
`X-Frame-Options`/`frame-ancestors` or `Referrer-Policy`; and the edge function's `OPTIONS`
reply carried `Cache-Control: public, max-age=0, must-revalidate` (the `vercel.json:17`
rule's value, though its pattern excludes `api/`); I could not establish why. Both are
harmless for this item.

### What is safe and why

- Nothing to bypass: no middleware layer exists; each function checks for itself.
- The gate checks a secret, not a header's presence or a client-set "trust me" value.
- On Vercel, `X-Forwarded-For` / `X-Real-IP` / `x-vercel-forwarded-for` are overwritten by
  the platform ("do not forward external IPs ... to prevent IP spoofing"), so if IP logic is
  ever added, those values are trustworthy *on Vercel*.
- Host-derived URLs come from env vars, not request headers.

### What is not (yet) covered

- Nothing stops a future change from adding a `middleware.ts`, a Next.js app, or a check like
  `if headers.get("X-Forwarded-For") == ...`. There is no guardrail today; safety rests on
  nobody writing that code.

## Fix plan

Nothing to fix today. Guardrails to keep it so:

1. **Write the rule down where future changes will see it.** In `ARCHITECTURE.md`, under
   `### api/: serverless functions (Vercel)`, add one paragraph: "Request headers: a function
   decides access only from `Authorization` (or, later, a signed session cookie). Never from
   `Origin`, `Referer`, `Host`, `X-Forwarded-*`, `X-Original-URL`, `X-Rewrite-URL`,
   `x-middleware-*` or any `x-vercel-*` header. URLs to ourselves come from `VERCEL_URL`,
   not `Host`. Client IP, when needed, comes from `x-vercel-forwarded-for` only." Add the
   same line to `CLAUDE.md` Conventions so agents follow it.
   *Verify:* `python -m unittest tests.test_architecture` still passes.

2. **A header-trust check in `checks/`**, run in CI next to `page_smoke.py`
   (`.github/workflows/ci.yml:63`) and in `scripts/vercel-build.sh`: a stdlib script, e.g.
   `checks/header_trust.py`, that fails if
   - any tracked file is `middleware.(js|ts|mjs)`, `next.config.*`, or a `package.json`
     depending on `next` (forces a deliberate review, and a pinned patched version, before
     Next.js ever arrives); or
   - any file under `api/` reads a header other than an allowlist (`Authorization`,
     `Accept`, `Content-Type`, `Content-Length`, `x-vercel-forwarded-for`), matched on
     `headers.get(`, `headers[`, `self.headers` and the names above; or
   - `Access-Control-Allow-Origin` is set from a request value (a reflected origin).
   Starts with the two-line `paths` bootstrap, lists itself in ARCHITECTURE.md's module map,
   plus a change-log line. *Verify:* run it on the clean tree (passes), then on a scratch copy
   with `headers.get("X-Forwarded-For")` added to `api/edge_api.py` (fails), then delete the
   scratch copy.

3. **Check the apex challenge in the Vercel dashboard** (Firewall tab for the project):
   confirm whether Attack Challenge Mode or a custom rule is on for `faceoffcs.com`, and that
   it is intended. Real browsers pass the checkpoint, so visitors are fine; but any
   non-browser client of the API on the apex (a future bot, webhook or the live engine) will
   get 403. Also decide which host is canonical (`www` serves the page today) and set
   `FACEOFF_SITE_ORIGIN` to match, so the CORS value is correct the day the API is called
   cross-origin. *Verify:* `curl -sSI https://faceoffcs.com/` shows either the intended
   redirect to `www` or `200`, and `curl -sS -D - -o /dev/null -X OPTIONS
   https://www.faceoffcs.com/api/edge_api` shows the chosen origin.

## Future risk

- **Adopting Next.js (or any framework with middleware).** Pin a patched version
  (>= 15.2.3 / 14.2.25 / 13.5.9 / 12.3.5, or whatever is current), never put the only auth
  check in middleware: re-check the session in every route handler / server action that
  returns protected data (Next.js's own guidance after the CVE). Keep hosting on Vercel, which
  strips `x-middleware-subrequest`; a self-hosted `next start` would not.
- **Accounts and paid tier.** Auth must come from a server-verified credential (signed,
  `HttpOnly; Secure; SameSite` session cookie or bearer token) checked in each function.
  Password-reset and email-verification links must be built from a fixed configured origin
  (like `notes_api.py` already does with `VERCEL_URL`), never from `Host` /
  `X-Forwarded-Host`, or reset links can be poisoned to point at an attacker. Payment webhooks
  (Stripe etc.) are authenticated by verifying their signature header with the provider's
  secret (constant-time compare), never by source IP or a "from Stripe" header.
- **Chatbot ($5/mo cap).** Per-visitor rate limits keyed by IP must use
  `x-vercel-forwarded-for` (Vercel-set; `x-forwarded-for` can be replaced if another proxy is
  ever put in front). If Cloudflare or another proxy is added in front of Vercel, IP headers
  change meaning: re-check then. Prefer limits keyed on an account/session plus a global
  spend cap, since IPs rotate cheaply.
- **Live Edge.** When `/api/edge_api` starts returning real market gaps, it stays gated by the
  key check in the function itself; never move that check into a routing layer or make it
  conditional on `Origin`/`Referer`. Keep `private, no-store` and `Vary: Authorization` so the
  CDN never serves one tester's answer to someone else. If the "live engine" outside Vercel
  calls it, authenticate it with its own key, not an IP allowlist.
- **Any admin or internal endpoint.** Never "internal only because it checks an internal
  header" or "only from our IP". Use a secret, same as the beta gate.

## Sources

- GitHub advisory GHSA-f82v-jwr5-mffw / CVE-2025-29927: https://github.com/advisories/GHSA-f82v-jwr5-mffw
- Next.js: CVE-2025-29927 announcement: https://nextjs.org/blog/cve-2025-29927
- Vercel postmortem on the Next.js middleware bypass: https://vercel.com/blog/postmortem-on-next-js-middleware-bypass
- Original research (Allam & Allam, "Next.js and the corrupt middleware"): https://zhero-web-sec.github.io/research-and-things/nextjs-and-the-corrupt-middleware
- NVD entry: https://nvd.nist.gov/vuln/detail/CVE-2025-29927
- Vercel request headers (X-Forwarded-For overwritten to prevent spoofing; x-vercel-forwarded-for, x-real-ip, host): https://vercel.com/docs/headers/request-headers
- PortSwigger, HTTP Host header attacks: https://portswigger.net/web-security/host-header
- PortSwigger, access control (X-Original-URL bypass): https://portswigger.net/web-security/access-control
- OWASP HTML5 Security Cheat Sheet, CORS (CORS is not access control): https://cheatsheetseries.owasp.org/cheatsheets/HTML5_Security_Cheat_Sheet.html
- Vercel Security Checkpoint / Attack Challenge Mode: https://vercel.com/docs/vercel-firewall/attack-challenge-mode
