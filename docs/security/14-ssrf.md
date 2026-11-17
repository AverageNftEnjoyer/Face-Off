# 14. SSRF (server-side request forgery)

**Verdict:** Not exposed (but must stay that way). No server-side fetch today builds its host from
request input, scraped text, LLM output or Polymarket data, with one soft spot: `collectors/fetch_assets.py`
downloads image URLs exactly as Liquipedia's API returns them, with no scheme or host check, inside a
GitHub Actions step that holds `DATABASE_URL` and a write-scoped `GITHUB_TOKEN`.
**Severity if exploited:** High. The only realistic route reads a local file such as
`file:///proc/self/environ` on the refresh runner. That file holds the database URL and the repo token,
and the bytes would be saved as a "logo" and published with the site.

## In plain English

SSRF means getting *your server* to fetch a web address that *the attacker* picked. Your server sits
inside places the attacker can't reach: the cloud provider's private "metadata" address
(169.254.169.254, which hands out the machine's credentials), internal services, and the machine's
own files (`file://`). It also carries your secrets. So the attacker uses your server as a remote
control. Typical ways in are a URL parameter (`?url=`), an "import from link" or image-proxy
feature, a webhook address, a link preview, or an AI tool that "browses" on request.

What an attacker gets: cloud credentials, database passwords, API keys, internal data, or the ability
to hit other sites from your IP address.

For Face-Off today: no visitor can make the site's servers fetch anything they choose. Every address
the code fetches is written into the code. The one weak spot is a script that trusts Liquipedia to
hand back sane image links. A cheap fix closes it, and a guardrail keeps it closed as the chatbot
and Live Edge arrive.

## How the attack works

1. The application takes a URL, or a piece of one (host, path, port), from something the attacker
   controls. That can be a query parameter, a form field, a JSON field from a third-party API, a link
   inside a scraped page, or an LLM's tool call.
2. Server-side code fetches it. The request comes from inside the trust boundary, so it can reach:
   - **Cloud metadata**: `http://169.254.169.254/latest/meta-data/iam/security-credentials/...`
     (AWS IMDSv1), plus the equivalent Azure and GCP endpoints. In the **Capital One breach (2019)**,
     an SSRF in a misconfigured WAF on EC2 read the instance role's credentials from IMDSv1. Those
     credentials pulled data from 700+ S3 buckets, about 106 million customers, and led to an $80M
     fine.
   - **Local files** through `file://`. Python's `urllib.request.urlopen` opens `file://`, `ftp://`
     and `data:` URLs by default (its default opener installs `FileHandler`, `FTPHandler` and
     `DataHandler`).
   - **Internal services** (localhost admin ports, databases, other functions), and port scans of
     the private network.
3. **Bypasses of naive filters**: redirects (an allowed host answers 302 to `169.254.169.254`),
   DNS rebinding (the name resolves public at check time and private at fetch time), alternate IP
   spellings (`2852039166`, `0xA9FEA9FE`, `[::ffff:169.254.169.254]`), and parser differences
   (CVE-2023-24329: a leading blank defeated `urllib.parse` blocklists).
4. **Credential leaks on redirect**: on Python 3.13.5 (this machine) I checked
   `urllib.request.HTTPRedirectHandler.redirect_request`. It copies **every** request header except
   Content-Length and Content-Type onto the redirected request, so it forwards `Authorization` to a
   different host. It also follows https to http downgrades. It does refuse redirects to `file://`,
   allowing only `http`, `https`, `ftp` and empty schemes, a fix dating from CVE-2011-1521. The
   third-party urllib3 had the same header bug and fixed it (CVE-2018-20060, CVE-2018-25091). The
   stdlib, as checked here, did not.
5. **LLM tools that browse**: if *your* code fetches URLs a model asks for, prompt injection in any
   page or user message can steer the model to `http://169.254.169.254/...` or an internal address.
   Then the model reads the result back into the conversation.

## Does it apply to Face-Off?

### Inventory: every server-side outbound fetch

`grep -rn "urlopen|urllib.request|http.client|requests.|httpx|socket."` over all code folders found
seven call sites, plus `curl` in workflows. No `requests` or `httpx` is installed (stdlib only).

| # | Where | URL | Can untrusted input reach the host or scheme? | Secrets on the request / in the process |
|---|---|---|---|---|
| 1 | `api/notes_api.py:76-80` (Vercel function) | `https://{VERCEL_URL or VERCEL_PROJECT_PRODUCTION_URL}/notes/{version}/{core|YYYYqN}.json` (since 2026-10-28; shard names from the core's index, checked against `notes.SHARD_NAME`) | **No.** The host comes from Vercel-set env vars. `version` must match `^[0-9a-f]{12}$` (`:53`, `:124`) after `.strip()` (`:105`). The fetch runs only as a fallback when the bundled snapshot is missing (`:90-92`). | none sent; the function env holds Vercel vars |
| 2 | `api/edge_api.py` | no outbound fetch at all | n/a | `FACEOFF_BETA_KEYS` (hashes) |
| 3 | `collectors/lpfetch.py:22, :101-109` | fixed `https://liquipedia.net/counterstrike/api.php?` + `urlencode(params)` | **No.** The host is a constant. Page titles from scraped wikitext or workflow inputs only become `titles=` values, URL-encoded (`:71`). | none sent |
| 4 | `collectors/valve_repo.py` (`TREES_URL`, `_tree_call`; tree of `live/` since 2026-10-28) | fixed `api.github.com` / `raw.githubusercontent.com` URLs | **No.** Constants. | **`GITHUB_TOKEN` sent as `Authorization`** to `api.github.com` (`:29-30`) |
| 5 | `collectors/notes_fetch.py:116, :285-288` | fixed `https://api.openai.com/v1/responses` (POST) | **No.** Constant. | **`OPENAI_API_KEY` sent as `Authorization`** |
| 6 | `edge/polymarket.py:42-43, :58-69` | fixed `gamma-api.polymarket.com` / `clob.polymarket.com` | **No.** Polymarket token ids go only into `urlencode` query values (`:89`, `:116-117`) or a JSON body (`:103`). | none sent |
| 7 | `checks/validate_freshness.py:36, :57-60` | `https://faceoffcs.com/`, or the `--site` CLI flag | **No.** The workflow runs it with no `--site` (`.github/workflows/validate.yml:65, :130`). | none sent |
| 8 | **`collectors/fetch_assets.py:208-233`** `download(url, name)` | **the `thumburl` / `url` field of Liquipedia's `imageinfo` API response** (`:196`), passed straight to `urlopen` (`:228-229`) | **Partly.** The URL comes from a third-party response with **no scheme or host check**. | none sent; the process env holds `DATABASE_URL` and `GITHUB_TOKEN` (see below) |
| 9 | workflows: `curl -fsS -X POST "$HOOK"` (`daily-refresh.yml:290`, `live-refresh.yml:140`, `matchup-reads.yml:108`, `notes-facts.yml:133`, `roster-edit.yml:80`) | `secrets.VERCEL_DEPLOY_HOOK` | **No.** A repo secret. | the hook URL itself |

Other places checked and found to fetch nothing on the server:

- `insights/notes_facts.py` stores LLM-returned `source_url` values (it requires `https://`, `:104-105`)
  and never fetches them. `evaluation/leakage_check.py` and `insights/notes.py` only read them.
- The matchup-reads web search is OpenAI's hosted `web_search` tool (`collectors/notes_fetch.py:213`).
  OpenAI's servers do the browsing, not our infrastructure, so it is not an SSRF surface for us
  (its prompt-injection risk is a separate item).
- `db/datastore.py:124 fetch()` is a Postgres read, not HTTP.
- `scripts/` has no `curl`, `wget` or `urlopen`.
- `vercel.json` has no `rewrites`, no external proxy destination and no `images` block, so the
  Vercel image optimizer (`/_vercel/image?url=`) is not configured.

### The soft spot: `collectors/fetch_assets.py download()`

- `imageinfo()` (`:173-190`) asks Liquipedia for thumbnail URLs. `_imageinfo_urls()` (`:192-205`)
  takes `ii.get("thumburl") or ii.get("url")` verbatim, and `fetch()` (`:350-351`) → `download()`
  → `urllib.request.urlopen(req)` (`:228-229`) fetches it.
- Nothing checks that the URL is `https://liquipedia.net/...`. `urlopen` accepts `file://`, `ftp://`
  and `data:`, and it follows redirects to any http(s) or ftp host.
- It runs in the **daily refresh**: `pipeline/daily_refresh.py:593-595` calls `fetch_assets.main()`.
  The step "Refresh Liquipedia data..." (`.github/workflows/daily-refresh.yml:89-102`) has
  `GITHUB_TOKEN` (the workflow token has `contents: write`, `:19-20`) and `DATABASE_URL` in its env.
- The downloaded bytes are written to `data/raw/media/...` (`:230-232`), and the page build embeds
  or publishes them as team logos. So a poisoned URL is a **read-and-publish** primitive, not a blind
  one. Example: a `thumburl` of `file:///proc/self/environ` would put the runner's environment
  (database URL, repo token) on the public site as an "image".
- **How likely is it?** Low. MediaWiki computes `thumburl` from Liquipedia's own server config. A wiki
  editor can choose *which file* a team page shows, but not the host or scheme of the thumbnail URL
  the API returns. Poisoning it needs one of:
  1. liquipedia.net itself compromised (or its CDN), or a malicious redirect from it;
  2. a forged API response (TLS is verified by default, so this is not practical);
  3. a planted cached response. `lpfetch` serves cached responses from `data/raw/pages/`, and those
     come from Neon (`_from_store`, `lpfetch.py:166-172`), so anyone with Neon write access could
     plant one. Neon write access is already full compromise, though.

  The impact if it happens is high, and the fix is a few lines, so it is worth closing.

### Token-bearing requests follow redirects with the token attached

`valve_repo._get` (sends `GITHUB_TOKEN`) and `notes_fetch.LiveLLM` (sends the OpenAI key) both use
default `urlopen`. As shown above, a 30x from `api.github.com` or `api.openai.com` would replay the
`Authorization` header to wherever `Location` points, including plain http. Both hosts are fixed and
trustworthy, so this is defence in depth, not a live hole. The same applies to `polymarket.py` and
`lpfetch.py`, but they send no credentials.

### `api/notes_api.py` in detail (the only internet-facing fetch)

I tested the validator locally with a throwaway call to `notes_api.answer()`, which reads the
bundled snapshot and makes no network call:

```
v=abc/../x&a=x&b=y               -> 400 BAD_REQUEST
v=http://169.254.169.254&a=x&b=y -> 400 BAD_REQUEST
v=0123456789ab%0A&a=x&b=y        -> 409 STALE_VERSION   (newline stripped first; then a valid-shape hex that isn't the current version)
v=0123456789ab&a=x&b=y           -> 409 STALE_VERSION
```

A visitor controls only a 12-hex path segment on the deployment's own host. That is not SSRF. Even
`VERCEL_URL` is set by the platform, not by the request (`Host` / `X-Forwarded-Host` are never read).

### Live checks

I sent read-only `GET`s to `https://faceoffcs.com/_vercel/image?url=%2Ffavicon.ico&w=64&q=75`,
`/_next/image?url=...`, `/api/notes_api?v=abc%2F..%2Fx&a=x&b=y`,
`/api/notes_api?v=http%3A%2F%2F169.254.169.254&a=x&b=y` and `/api/edge_api`. All five answered:

```
HTTP/1.1 403 Forbidden
Content-Type: text/html; charset=utf-8
<title>Vercel Security Checkpoint</title>
```

Vercel's bot challenge blocked the scripted client, so **I could not confirm the live responses**.
The code review and the local test above stand in for them. Re-check from a browser if wanted:
`/_vercel/image?url=...` should 404 or 400 because no `images` config exists.

### Client-side code (not SSRF, noted so nobody moves it server-side)

- The browser chat (`viewer/template.html:9883-9915`) lets the visitor set a custom API **base URL**
  (`cfg.base`) and calls it from *their own browser* with *their own key*. That is the visitor's own
  request, not SSRF. The same pattern on a server would be textbook SSRF.
- The Discord alert webhook (`template.html:9633`, `:10208-10215`) is called from the browser and
  checked by an anchored regex:
  `^https:\/\/(?:ptb\.|canary\.)?discord(?:app)?\.com\/api\/webhooks\/`.

## Fix plan

1. **One safe fetch helper for all server-side HTTP** (new module, e.g. `collectors/netsafe.py`; add
   its row to the ARCHITECTURE.md module map). Stdlib only:
   - Build the opener by hand: `OpenerDirector()` plus only `HTTPSHandler`, `HTTPErrorProcessor` and
     a custom redirect handler. Do **not** use `build_opener()`, which adds `FileHandler`,
     `FTPHandler`, `DataHandler` and plain `HTTPHandler`. That makes `file:`, `ftp:`, `data:` and
     `http:` impossible.
   - `get(url, allowed_hosts, headers=None, data=None, timeout=...)`: `urlsplit` the URL and require
     `scheme == "https"`, an exact `hostname in allowed_hosts`, and no userinfo. Do this **before**
     opening it.
   - Redirect handler: re-run the same check on every `Location`. If the redirect changes host,
     either refuse it (default) or drop `Authorization`. Cap redirects at 3.
   - Optional size cap (`r.read(MAX + 1)`) so a hostile server can't feed gigabytes.

   Verify: a throwaway script in the scratchpad checks that `get("file:///etc/passwd", ...)`,
   `get("http://liquipedia.net/...", ...)`, `get("https://169.254.169.254/", ...)` and a fake
   302-to-other-host response (mock `HTTPSHandler`) all raise; then delete the script.
2. **`collectors/fetch_assets.py download()`**: route it through the helper with
   `allowed_hosts={"liquipedia.net"}`, and accept only paths under `/commons/images/`. Refuse and
   warn (don't crash the refresh) on anything else, and fall back to the cached file. Verify: run
   `python collectors/fetch_assets.py --offline`. Assets come out identical (`git diff
   viewer/assets.json` is empty), and a hand-edited test response with `thumburl: "file:///..."`
   is refused.
3. **Token senders**: in `collectors/valve_repo.py` (`api.github.com`, `raw.githubusercontent.com`)
   and `collectors/notes_fetch.py` (`api.openai.com`), use the helper with **no cross-host
   redirects**, so the token can never follow a `Location` header. Also move `lpfetch.py`,
   `edge/polymarket.py`, `checks/validate_freshness.py` and `api/notes_api.py` onto it with their
   fixed host sets, for one consistent rule. `api/` imports collectors through `paths`; if keeping
   `api/` small matters, keep the tiny inline check `notes_api` already effectively has.
   Verify: `python -m unittest discover -s tests` passes. `tests/test_lpfetch_cache.py` and
   `tests/test_notes_fetch.py` patch `urllib.request.urlopen`, so the helper must still go through
   `urlopen`, or those mocks need retargeting. An existing test needing that update is allowed under
   CLAUDE.md.
4. **Least privilege in the refresh step**: `DATABASE_URL` is on the "Refresh Liquipedia data" step
   only because the context store needs it. If `fetch_assets` can run in a step without
   `DATABASE_URL` / `GITHUB_TOKEN`, a future fetch bug can't leak them. Verify: read the step's env
   in `daily-refresh.yml`.
5. **Guardrail**: a small `checks/` script, run in CI, that fails if `urllib.request.urlopen(` /
   `http.client` / `socket.create_connection` appears outside the helper module (and `tests/`).
   Any new fetch then has to declare its allowed hosts. Per CLAUDE.md, check with Jack before adding
   it to the suite or CI. Verify: add a stray `urlopen` in a scratch copy and the check fails.

## Future risk

- **Chatbot with web search (planned "Ask mode")**: the biggest future SSRF risk.
  - Prefer the provider's **hosted** search tool (as `notes_fetch` does with OpenAI `web_search`).
    The browsing then happens on the provider's machines, not ours.
  - If we ever run our own "fetch this page" tool for the model, treat every URL as hostile:
    https only; resolve DNS once and connect to that IP (defeats rebinding); reject private,
    loopback, link-local (169.254/16, fd00::/8, ::ffff:...), CGNAT and metadata ranges after
    resolution; re-check on every redirect or disallow redirects; set size and time caps; strip
    cookies and auth.
  - Run it in a separate function whose env has **no secrets** (no `DATABASE_URL`, no keys), so
    even a bypass yields nothing.
  - Never let the model choose the *host* of any internal tool call. Data tools take team names,
    not URLs.
- **Server-side chat proxy**: never carry over the browser chat's "custom base URL" field. A server
  should call fixed provider hosts only.
- **Live Edge engine (server)**: keep the Polymarket hosts as constants. Polymarket fields (slugs,
  token ids, `resolutionSource` / description links) must only ever be query values or JSON body,
  never a host or a URL to fetch.
- **Alerts moved server-side (Discord webhooks, email)**: a user-supplied webhook URL is classic
  SSRF. Keep the anchored Discord regex, add the helper's host check (`discord.com`,
  `discordapp.com`, ptb/canary), refuse redirects, and send from a function with no secrets.
- **Accounts / avatars / image uploads / link previews**: accept uploaded bytes, never "import from
  URL". If a URL import is ever needed, use the helper with the private-IP rules above. Don't run
  ImageMagick/SVG renderers on untrusted input (they fetch external references). No link-preview
  unfurling on the server.
- **Payments (Stripe etc.)**: webhooks are inbound. Never fetch a URL found inside a webhook
  payload; call the provider's fixed API host to confirm events.
- **Vercel**: if an `images` block is added to `vercel.json`, list `remotePatterns` / `domains`
  explicitly, never a wildcard. Vercel functions run on AWS Lambda, which has no IMDS. Credentials
  live in env vars, so a `file:///proc/self/environ` read is the main prize there. That is one more
  reason the helper must not have `FileHandler`.

## Sources

- OWASP, Server-Side Request Forgery Prevention Cheat Sheet:
  https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
- OWASP Top 10 2021, A10 Server-Side Request Forgery: https://owasp.org/Top10/A10_2021-Server-Side_Request_Forgery_%28SSRF%29/
- PortSwigger Web Security Academy, SSRF: https://portswigger.net/web-security/ssrf
- Capital One breach technical analysis (Snyk): https://snyk.io/blog/a-technical-analysis-of-the-capital-one-cloud-misconfiguration-breach
- Capital One / SSRF reporting (BankInfoSecurity): https://www.bankinfosecurity.com/capital-ones-breach-may-be-server-side-request-forgery-a-12871
- IMDSv1 attacks overview (SecureLayer7): https://securelayer7.net/learn/cloud-security/imdsv1-attacks
- AWS, IMDSv2: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-service.html
- urllib3 cross-host Authorization leak, CVE-2018-20060: https://research.averlon.ai/vulnerability-intelligence/cve/CVE-2018-20060
- urllib3 CVE-2018-25091 (incomplete fix): https://advisories.gitlab.com/pypi/urllib3/CVE-2018-25091/
- CVE-2023-24329 (urllib.parse leading-blank blocklist bypass): https://nvd.nist.gov/vuln/detail/CVE-2023-24329
- CVE-2011-1521 (urllib redirect to file://): https://nvd.nist.gov/vuln/detail/CVE-2011-1521
- Python `urllib.request` docs (default handlers): https://docs.python.org/3/library/urllib.request.html
- CPython redirect behaviour: verified from the local stdlib source, `urllib.request.HTTPRedirectHandler`
  (Python 3.13.5), not from an advisory.
