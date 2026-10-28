# 16. Reset poisoning (Host / X-Forwarded-Host header poisoning, and web cache poisoning)

**Verdict:** Not applicable today, becomes relevant when Face-Off adds accounts, sign-in links, email verification or any email that carries a link. The cache-poisoning half is **Not exposed (but must stay that way)**.
**Severity if exploited:** High once accounts exist: a poisoned reset or magic link hands the attacker the victim's account (and later their paid plan or Live Edge access). Today the worst case would be Low, because nothing Face-Off serves is built from request headers.

## In plain English

When a site emails you a "reset your password" or "click to sign in" link, the server has to write the address of the site into that link. Lazy code takes that address from the request itself: "whatever website name the visitor's browser said it was talking to". An attacker can send the reset request with a fake website name (`Host: evil.example`, or the `X-Forwarded-Host` header that proxies use). The site then emails the **real** user a real reset link that points at **the attacker's** site. If the user clicks it (it came from the genuine site, so why not), their secret reset token lands on the attacker's server, and the attacker uses it to take over the account.

The sister attack is **web cache poisoning**: a CDN (for Face-Off, Vercel's) stores one answer and gives it to everybody who asks for the same URL. If the server's answer depends on a header the CDN does not include in its "same URL?" test, an attacker sends one request with a poisoned header, the CDN stores the poisoned answer, and every visitor gets it until it expires.

What this means for Face-Off today: there are no accounts, no passwords, no emails and no reset or sign-in links, and the two API functions never read the Host or forwarding headers. So there is nothing to poison now. The risk arrives with the first account feature, and the rules for that are in "Future risk".

## How the attack works

**Reset / magic-link poisoning**

1. The attacker submits "forgot password" for `victim@example.com`, but changes `Host:` (or adds `X-Forwarded-Host:`, `X-Forwarded-Server:`, `X-Host:`, `Forwarded: host=`) to `evil.example`.
2. The app builds the link as `"https://" + request.host + "/reset?token=" + token`, so the email says `https://evil.example/reset?token=...`.
3. The victim gets a genuine email from the genuine sender and clicks. Even without a click, mail scanners and link previews often fetch the URL, and the token still reaches the attacker's server.
4. The attacker opens the real site's reset page with the stolen token and sets a new password. A magic link is worse still: the token *is* the sign-in, so no password step stands between the attacker and the account.

Variants: the injected host can go into a link anywhere in the email (the logo, the "unsubscribe" link), or it can be dangling markup that leaks the token through `Referer`. And when the token sits in the URL, the reset page itself can leak it through `Referer` to third-party scripts.

Real cases:
- **WordPress, CVE-2017-8295**: the password-reset email's From/Return-Path was built from `SERVER_NAME`, which comes from the Host header, so a reset could bounce to an attacker's mail server along with the reset key ([Tenable](https://tenable.com/cve/CVE-2017-8295), [Red Hat](https://access.redhat.com/security/cve/CVE-2017-8295), [The Hacker News](https://thehackernews.com/2017/05/hacking-wordpress-blog-admin.html)). It is classed as CWE-640, a weak password recovery mechanism.
- **Django** added `ALLOWED_HOSTS` and host validation in 2012-2013 after Host-header poisoning of password-reset links built from `request.get_host()` ([Django security release notes](https://www.djangoproject.com/weblog/2012/dec/10/security/)).
- PortSwigger's write-up and labs walk through the full attack, including the middleware and dangling-markup variants ([PortSwigger: password reset poisoning](https://portswigger.net/web-security/host-header/exploiting/password-reset-poisoning)).

**Web cache poisoning via unkeyed headers**

A CDN builds a cache key from a handful of request parts. Every other input is "unkeyed". If the origin reflects an unkeyed input into a cacheable response, one malicious request poisons the cached copy for every visitor. Typical unkeyed inputs are `X-Forwarded-Host` used to build script URLs or redirects, `X-Forwarded-Proto` driving a redirect loop, and a header that triggers an error page that then gets cached (cache-poisoned denial of service). See James Kettle, [Practical Web Cache Poisoning](https://portswigger.net/research/practical-web-cache-poisoning), and the [PortSwigger web cache poisoning topic](https://portswigger.net/web-security/web-cache-poisoning). Next.js has had real cases, for example [CVE-2024-46982](https://github.com/vercel/next.js/security/advisories/GHSA-gp8f-8m3g-qvj9) (cache poisoning of pages-router routes).

**Vercel specifics that matter here** (verified in Vercel's docs):
- The CDN cache key is: method, request URL (query string included for functions), **host domain**, deployment URL and scheme. On top of that come `Accept` and `Accept-Encoding`, plus any header named in `Vary` ([Purging / cache keys](https://vercel.com/docs/caching/cdn-cache/purge), [CDN cache, Vary](https://vercel.com/docs/caching/cdn-cache)). Every other request header is **unkeyed**.
- `x-forwarded-host` "is identical to the `host` header" on Vercel ([Request headers](https://vercel.com/docs/headers/request-headers)). In our live test a forged `X-Forwarded-Host` reached nothing (see below). Still, code must never rely on the platform's rewriting staying that way, because the host the visitor typed is itself attacker-influenced: any domain attached to the project (for example `www.`) is a valid Host.
- Vercel caches only 200/404/410/301/302/307/308 responses to GET/HEAD requests. A request with an `Authorization` header is never cached, and a response with `private`/`no-store` or `Set-Cookie` is never cached ([CDN cache criteria](https://vercel.com/docs/caching/cdn-cache)).

## Does it apply to Face-Off?

### 1. No reset, magic-link, verification or email flow exists (verified)

- A repo-wide grep (`*.py, *.html, *.js, *.sh, *.yml`, excluding data/ and public/) for `password|reset token|magic link|verify email|smtp|sendgrid|resend|postmark|mailgun|signup|login` finds only:
  - `db/pgconn.py:13,78-88`: redacting the *database* password from error messages;
  - `.github/workflows/ci.yml:46,77,107`: `datasync.py pull --reset` and a throwaway Postgres with no password;
  - `viewer/template.html:6049`: the beta-key field is `<input type="password">`, a masked field for an owner-issued key, not an account password;
  - `viewer/template.html:4382`: the Privacy Policy's line about people who email the owner.
- `api/` holds exactly three files: `notes_api.py`, `edge_api.py` and `_beta.py`. None of them sends email or creates a token. Beta keys are minted offline by the owner (`api/_beta.py:83-88`, `python api/_beta.py new LABEL`) and handed over by hand. No server ever emails a key, so there is no link to poison.
- No planning doc mentions an auth provider, magic links or password reset yet (grep of `docs/` and `ARCHITECTURE.md` for `magic link|password reset|Neon Auth|Better Auth|Clerk|Stripe` finds nothing).

### 2. No code builds an absolute URL from request headers (verified)

- A grep for `x-forwarded|HTTP_HOST|self.headers|headers.get(` in Python and JS code finds exactly two places that read request headers:
  - `api/edge_api.py:61` passes `self.headers` to `_beta.check`, and `api/_beta.py:63` reads **only** `Authorization`.
  - `collectors/lpfetch.py:111,129` and `collectors/notes_fetch.py:306` read *response* headers (`Content-Encoding`, `Retry-After`) from outbound fetches. That is not relevant here.
- `api/notes_api.py:76-80` does build an absolute URL (`https://{host}/notes/inputs-{version}.json`), but `host` comes from the **environment variables** `VERCEL_URL` / `VERCEL_PROJECT_PRODUCTION_URL`, which Vercel sets. A client cannot change them, so this is safe. The path is limited to `inputs-<12 hex>` (`_VER` regex, `notes_api.py:53,124`), and the page build keeps exactly one `inputs-*.json` per deployment (`viewer/build_viewer.py:1126-1129`). An attacker who picks a `v` therefore cannot pin a warm instance to an old snapshot: an unknown `v` loads nothing and gets `503 UNAVAILABLE` with `no-store`.
- `api/notes_api.py:178-180`: `do_GET` uses only `urlparse(self.path).query`. No header influences the body.
- CORS: `api/notes_api.py:171,186` sends a fixed `Access-Control-Allow-Origin: *` and `api/edge_api.py:27,42` a fixed `FACEOFF_SITE_ORIGIN` (default `https://faceoffcs.com`). **Neither echoes the request's `Origin`**, so the CORS headers cannot be poisoned.
- Client side: the notes API base is the constant `"/api/notes_api"` (`viewer/notes_data.py:178`). The only override, `?notesapi=`, is accepted only when it starts with `http://127.0.0.1` or `http://localhost` (`viewer/template.html:7311-7316`). Every other `fetch` is a relative path (`/api/edge_api`, `status.json`, pairs and notes files) or a user-configured AI/Discord URL in the visitor's own settings. The page has no `<link rel="canonical">` and no `og:url`, so it carries no server-derived absolute URL at all.

### 3. Cache headers on the API: responses vary only on keyed inputs (verified)

- `api/notes_api.py:57-59,165-170`: 200 responses get `Cache-Control: public, max-age=300` and `Vercel-CDN-Cache-Control: max-age=86400`. Errors get 60 s / 300 s (CDN), and 409/503 get `no-store`. Because the body depends only on the query string plus the deployment's snapshot, and Vercel keys on URL, query, host and deployment, **the cache key covers every input**. No unkeyed header exists to poison.
- Reflected input: a 404 echoes the requested team name (`"team":"Zzqx"`). That echo comes from the query, which is keyed, so an attacker can only "poison" their own odd URL that nobody else requests. It is served as `application/json` with `nosniff` (`notes_api.py:168,172`).
- `api/edge_api.py:49-50,43`: `private, no-store`, `Vercel-CDN-Cache-Control: no-store`, `Vary: Origin, Authorization`. In addition, Vercel never caches a request that carries `Authorization`. One user's beta answer cannot be served to another.
- `vercel.json:17-26`: the site-wide `public, max-age=0, must-revalidate` rule excludes `/api/` (`source: "/((?!api/).*)"`), so it never overrides the functions' own headers. The hashed `pairs/` and `notes/` files are immutable and contain no request-derived content.

### 4. Live checks (2026-10-27, 9 requests, read-only)

| Request | Result |
|---|---|
| `GET https://faceoffcs.com/` (curl UA, and again with a browser UA) | `403`, `X-Vercel-Mitigated: challenge`: the apex domain is behind Vercel's Security Checkpoint for scripted clients |
| same + `X-Forwarded-Host: evil.example`, `X-Forwarded-Proto: http`, `X-Original-URL: /evil` | same `403` challenge; nothing reflected |
| `GET https://www.faceoffcs.com/` | `200`, `X-Vercel-Cache: HIT`, full page (4,271,805 bytes). **www serves the site itself; it does not redirect to the apex** |
| `GET https://www.faceoffcs.com/api/notes_api?a=Zzqx&b=Yyqx` | `404`, `Cache-Control: public, max-age=60`, `X-Vercel-Cache: MISS`, body `{"...","error":{"code":"UNKNOWN_TEAM",...,"team":"Zzqx"}}` |
| same URL + `X-Forwarded-Host: evil.example` | `404`, `X-Vercel-Cache: HIT`, **identical** body (191 bytes): the header changes nothing, and the cached copy is the clean one |
| `OPTIONS /api/edge_api` with `Origin: https://evil.example` | `204`, `Access-Control-Allow-Origin: https://faceoffcs.com` (fixed, not echoed), `Vary: Origin, Authorization` |
| `GET /api/edge_api` with evil `Origin` + `X-Forwarded-Host`, no key | `401`, `Cache-Control: private, no-store`, ACAO fixed to `https://faceoffcs.com`, `X-Vercel-Cache: MISS` |
| `GET https://www.faceoffcs.com/` with `Host: evil.example` | `404 DEPLOYMENT_NOT_FOUND`: Vercel routes by Host, so a forged Host never reaches Face-Off's code |
| `nslookup` | `faceoffcs.com` resolves to 216.198.79.1; `www.faceoffcs.com` to 64.29.17.1 and 216.198.79.1 |

### What is safe, what is not

Safe: no reset or email flow exists; no code reads Host or `X-Forwarded-*`; CORS is fixed, not echoed; every cacheable response depends only on keyed inputs; the beta endpoint is uncacheable.

Not a vulnerability, but worth fixing before accounts arrive:
- **Two hostnames serve the site** (`faceoffcs.com` and `www.faceoffcs.com`), and the page declares no canonical URL. Today this is harmless. Once accounts exist, two live hosts mean two cookie scopes, two OAuth redirect URIs and two "valid" Host values, which is exactly the ambiguity reset poisoning exploits. One host should redirect to the other.
- The apex and www behave differently: the apex challenges scripted clients and www does not. That belongs to the bot/WAF item, not this one; noted here because it shows the two hosts are configured separately. I could not see the Vercel dashboard, so I could not verify which rule causes it.

## Fix plan

Nothing in the code needs to change today. These steps keep it that way and get the base ready for accounts:

1. **Pick one canonical host and redirect the other** (Vercel dashboard, Domains: set `www.faceoffcs.com` to "Redirect to faceoffcs.com", 308; or the reverse, if Jack prefers www). No code change.
   *Verify:* `curl -sI https://www.faceoffcs.com/` returns `308` with `location: https://faceoffcs.com/`.
2. **Name the canonical origin once, in config.** `FACEOFF_SITE_ORIGIN` already exists (`api/edge_api.py:27`). Make it *the* site origin for every future server-side absolute URL (emails, OAuth callbacks, Stripe success/cancel URLs, share links), set explicitly in Vercel's Production env. Document it in ARCHITECTURE.md beside `FACEOFF_BETA_KEYS` when the first email or auth feature lands.
   *Verify:* a grep of `api/` for `"https://"` + request data finds only `FACEOFF_SITE_ORIGIN` / `VERCEL_*` env usage.
3. **Guardrail (optional, Jack's call, since the repo adds no tests by default):** a small stdlib check, e.g. `checks/api_headers_check.py` run in CI. It fails when any `api/*.py` file reads `Host`, `X-Forwarded-*`, `Forwarded`, `X-Original-URL` or `X-Rewrite-URL`, or echoes `Origin` into `Access-Control-Allow-Origin`. It also fails when a function that sends a cacheable `Vercel-CDN-Cache-Control` / `s-maxage` reads any request header not listed in its `Vary`. Until then, the rule lives in review: **a cacheable API response may depend only on the URL; anything else must be in `Vary` or the response must be `no-store`.**
   *Verify:* temporarily add `self.headers.get("X-Forwarded-Host")` to a scratch copy of `notes_api.py` and confirm the check fails.
4. **Optional hardening:** add `<link rel="canonical" href="https://faceoffcs.com/">` to `viewer/template.html` once step 1 picks the host. It is cosmetic for security but removes ambiguity for crawlers and link previews.

## Future risk

The planned **accounts and paid tier** are where this becomes real. A **chatbot that emails transcripts** or a **Live Edge alert email** would also count, as would anything that sends a link by email, because each puts a token or a site URL into a message. Day-one rules:

1. **Fixed base URL from config, never from the request.** Every link in an email or redirect is built from `FACEOFF_SITE_ORIGIN` (or the auth library's equivalent), never from `Host`, `X-Forwarded-Host`, `Origin`, `Referer` or `request.url`. If the stack is **Neon Auth / Better Auth**, set `baseURL` (or `BETTER_AUTH_URL`) explicitly. Better Auth's own docs say that when neither is set "the base URL is inferred from the incoming request" and that "relying on request inference is not recommended". Keep `advanced.trustedProxyHeaders` off, and list exactly the canonical origin in `trustedOrigins` ([Better Auth options](https://www.better-auth.com/docs/reference/options)). For any other provider (Clerk, Supabase, Auth0), set the allowed redirect URLs to the canonical origin only.
2. **Tokens: random, short-lived, single-use, stored hashed.** At least 32 bytes from a CSPRNG (`secrets.token_urlsafe(32)`, as `api/_beta.py` already does), stored only as a SHA-256 hash (the `_beta.py` pattern again), expiring in 15-60 minutes (Better Auth's reset default is 3600 s; shorten magic links to about 15 min), invalidated on first use and whenever a newer token is issued, and compared in constant time ([OWASP Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html)).
3. **Generic responses.** "If an account exists for that address, we've sent a link", returned in the same time whether the account exists or not, so the form cannot be used to find out who has an account. Rate-limit requests per address and per IP.
4. **Send only to the address on file**, never to an address taken from the request body. (GitLab's [CVE-2023-7028](https://about.gitlab.com/releases/2024/01/11/critical-security-release-gitlab-16-7-2-released/) sent reset emails to an attacker-supplied second address.)
5. **Reset and magic-link landing pages:** `Referrer-Policy: no-referrer` and no third-party scripts, so the token in the URL cannot leak. Prefer having the page POST the token to the API rather than acting on the GET, so mail scanners that pre-fetch links do not burn or use it. After a reset, end every other session, and do not log the user straight in.
6. **Auth responses are never cacheable:** `Cache-Control: private, no-store` and `Vercel-CDN-Cache-Control: no-store` on every auth, account, billing and Live Edge response, as `edge_api.py` does today. Never cache anything that sets a cookie or depends on one. (Vercel refuses to cache `Vary: Cookie` and `Set-Cookie` responses, but don't depend on that.)
7. **One host** (Fix plan step 1) before the first cookie is set, so cookie scope, OAuth callbacks and email links all agree.
8. **Payments:** Stripe Checkout `success_url` / `cancel_url` and webhook endpoints come from config, and webhooks are verified by signature, never by the `Host` they arrive on.
9. **Paperwork:** the first email-sending feature changes the Privacy Policy (email address collected, email provider as a processor, retention) and the Terms (accounts). Both must change in the same change as the code, per CLAUDE.md.

## Sources

- OWASP, Forgot Password Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html
- PortSwigger, Password reset poisoning: https://portswigger.net/web-security/host-header/exploiting/password-reset-poisoning
- PortSwigger, HTTP Host header attacks: https://portswigger.net/web-security/host-header
- PortSwigger, Web cache poisoning: https://portswigger.net/web-security/web-cache-poisoning
- James Kettle, Practical Web Cache Poisoning: https://portswigger.net/research/practical-web-cache-poisoning
- CVE-2017-8295 (WordPress reset via Host / SERVER_NAME): https://tenable.com/cve/CVE-2017-8295, https://access.redhat.com/security/cve/CVE-2017-8295, https://thehackernews.com/2017/05/hacking-wordpress-blog-admin.html
- Django security release (Host header poisoning, Dec 2012): https://www.djangoproject.com/weblog/2012/dec/10/security/
- Next.js cache poisoning advisory CVE-2024-46982: https://github.com/vercel/next.js/security/advisories/GHSA-gp8f-8m3g-qvj9
- GitLab CVE-2023-7028 (reset email to attacker address): https://about.gitlab.com/releases/2024/01/11/critical-security-release-gitlab-16-7-2-released/
- Vercel, Request headers (host, x-forwarded-host): https://vercel.com/docs/headers/request-headers
- Vercel, CDN cache (Vary, cacheable criteria): https://vercel.com/docs/caching/cdn-cache
- Vercel, Cache keys: https://vercel.com/docs/caching/cdn-cache/purge
- Better Auth, options (baseURL inference, trustedOrigins, reset token expiry): https://www.better-auth.com/docs/reference/options
