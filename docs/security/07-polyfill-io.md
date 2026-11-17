# 07. Polyfill.io (third-party scripts and the build supply chain)

**Verdict:** Partly exposed. The page loads no third-party JavaScript today. The only cross-origin
loads are the Google Fonts stylesheet and its font files. The rest of the defence is missing:
there is no Content-Security-Policy (CSP) and no Subresource Integrity (SRI). The build supply
chain (GitHub Actions on mutable tags, pip without hashes and with one unpinned transitive
dependency) runs with the database secret and writes the page every visitor gets.

**Severity if exploited:** High. Code that gets into the page or the build runs on faceoffcs.com
itself. It can read every visitor's Beta Key, which is stored in plain text, and the saved
LLM / Discord secrets once their vault is open. It can also rewrite predictions or redirect
visitors. A poisoned build dependency also gets `DATABASE_URL`, `OPENAI_API_KEY` and a
`contents: write` token. It is not Critical today because no accounts, payments or personal data
exist yet, and because nothing loaded at run time today can serve JavaScript.

## In plain English

When a website includes a script from someone else's server, that script runs with the
website's full powers. It can read anything the page shows or stores, change what visitors see,
and send data anywhere. The website owner is trusting that server forever, including whoever
owns it next.

In February 2024 the domain `polyfill.io` was sold. It hosted a popular free script that more
than 100,000 sites included with one `<script>` line. The new owner started serving malware from
the same URL, mostly redirecting phone visitors to scam and betting sites. None of those sites
changed a line of code. They were hacked because they trusted a URL.

The same thing happens one level down, in the build. A build step pulls tools from GitHub
(Actions) and from PyPI (pip). If one of those is hijacked, the hijacker's code runs inside your
build, with your secrets, and can quietly change the page before it is published.

For Face-Off, an attacker who gets in this way gets:
- every visitor's browser session on faceoffcs.com, so they can alter numbers, inject scam links
  or redirect;
- the Beta Keys that testers saved;
- any LLM API key or Discord webhook a visitor saved, while their vault is open;
- from the build: the Neon database (read and write) and the OpenAI key.

## How the attack works

**Polyfill.io (June 2024).** Funnull, a Chinese CDN company, bought the `polyfill.io` domain and
its GitHub account in February 2024. From around June, `cdn.polyfill.io/v3/polyfill.min.js`
returned code built per request from the request's headers. It:
- targeted only mobile user agents and certain referrers;
- ran only at certain hours;
- did not run when admin cookies were present, so staff would not see it;
- waited until web analytics had loaded, which kept the visits out of the site's own stats;
- redirected to betting and adult sites through the typo-squat domain `googie-anaiytics.com`.

Sansec counted more than 100,000 embedding sites, among them JSTOR, Intuit and the World Economic
Forum. The fix was only ever "delete the tag": Namecheap suspended the domain, and Cloudflare and
Fastly put up clean mirrors. The original author had warned users to stop using it as soon as the
sale was announced.

Sansec and Cloudflare: https://sansec.io/research/polyfill-supply-chain-attack ,
https://blog.cloudflare.com/automatically-replacing-polyfill-io-links-with-cloudflares-mirror-for-a-safer-internet/

Lessons:
1. A `<script src>` to a host you do not control hands that host control of your page.
2. SRI (`integrity="sha384-..."`) would have made browsers refuse the changed file. Polyfill.io
   could not be pinned this way, because its output differed per browser. Dynamic third-party
   scripts are unpinnable.
3. A CSP with a host allowlist limits which origins can run scripts or receive data, and its
   violation reports show when something new appears.

**The same pattern in the build.**
- **tj-actions/changed-files (CVE-2025-30066, March 2025).** An attacker with a stolen token moved
  every version tag (v1 to v45.0.7) of a GitHub Action used by about 23,000 repositories to a
  malicious commit. The commit dumped the runner's memory, and with it every CI secret, into the
  build logs. Workflows pinned to a commit SHA were unaffected; workflows on `@v45`-style tags ran
  the malware. It is in CISA's KEV catalogue. https://threats.wiz.io/all-incidents/tj-actionschanged-files-supply-chain-attack ,
  https://www.cisa.gov/news-events/alerts/2025/03/18/supply-chain-compromise-third-party-tj-actionschanged-files-cve-2025-30066-and-reviewdogaction-setup
- **Ultralytics on PyPI (December 2024).** The attacker poisoned the GitHub Actions cache through
  a `pull_request_target` workflow. The project's own release pipeline then published versions
  with a crypto-miner to PyPI. Every `pip install ultralytics` without a pinned version or hash
  pulled them in. https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/
- **The pattern** (typosquats, hijacked maintainer accounts, a new malicious version of a real
  package) is why OWASP and pip recommend exact pins plus `--require-hashes`. With hash checking,
  a substituted file fails the install instead of running.
  https://pip.pypa.io/en/stable/topics/secure-installs/

**The defences:**
- **SRI.** A hash on each cross-origin `<script>` and `<link rel=stylesheet>`. It only works for
  files that never change.
- **CSP.** A browser-enforced allowlist of where scripts, styles, fonts, images and connections
  may come from, with hashes or nonces for inline scripts. It also blocks `javascript:` URLs and
  inline event handlers.
- **Pinning the build.** Actions by full commit SHA; pip by exact version plus hash.
- **Fewer third parties.** Self-host what you can.

OWASP: https://cheatsheetseries.owasp.org/cheatsheets/Content_Security_Policy_Cheat_Sheet.html ,
https://cheatsheetseries.owasp.org/cheatsheets/Third_Party_Javascript_Management_Cheat_Sheet.html ,
GitHub: https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions#using-third-party-actions

## Does it apply to Face-Off?

### A. What the browser loads (template and live page)

Inventory from `viewer/template.html`, checked against the live page:
`GET https://www.faceoffcs.com/` returned 200, 915,824 bytes compressed and `Content-Length:
4271805`. Every `<script>`, `<link>`, `<iframe>`, `<img>` and `fetch(` was grepped, and so was
every `https?://` host.

| What | Where | Origin | Runs code? | SRI? |
|---|---|---|---|---|
| Saira font stylesheet | `viewer/template.html:9` | fonts.googleapis.com | No (CSS) | No |
| Font files (woff2, via that CSS) | `:8` preconnect | fonts.gstatic.com | No | n/a |
| Vercel Web Analytics | `:4026` `<script defer src="/_vercel/insights/script.js">` | same origin, served by Vercel (live: 200, 4,522 bytes JS) | Yes, Vercel's code | No (same origin) |
| Inline scripts | `:4023-4025` (analytics queue), `:4466-10287` (the whole app plus inlined DATA) | inline | Yes | n/a |
| Images: logos, flags, maps | `IMG` map `:4468`, written by `viewer/build_viewer.py:20,90` to `public/img/<hash>` | same origin | No | n/a |
| Favicon | `:6` | `data:` URI | No | n/a |
| Lazy data | `:4814` (pairs), `:7522` (sim), `:7544` (context), `:6079/:10257` (`status.json`) | same origin, relative URLs | No (JSON) | n/a |
| Notes API | `:7311-7315` `nxApi()`: `/api/notes_api`; a `?notesapi=` override accepts only `http://127.0.0.1` / `localhost` | same origin | No | n/a |
| Beta edge API | `:6020` `fetch("/api/edge_api", {Authorization: Bearer ...})` | same origin | No | n/a |
| Chat (BYOK) | `:9885-9909`: `https://api.anthropic.com/v1/messages` or `https://api.openai.com/v1/chat/completions`, **or any base URL the visitor types** (`aiBase`, `:4136`, `:10085`) | cross-origin, sends the visitor's key | No | n/a |
| Discord alerts | `:10210-10213`, the visitor's own webhook, checked against `DISCORD_RE` `:9633` (`discord.com`, `discordapp.com`, `ptb.`, `canary.`) | cross-origin | No | n/a |
| Outbound links only | VOD links (`youtu.be`, 1,533 in the live page), HLTV `:8739` | navigation, `rel="noopener"` | No | n/a |

Findings:

1. **No third-party JavaScript is loaded.** No CDN script, tag manager, ad, embed or iframe.
   Live page: three `<script>` tags, two inline and the same-origin `/_vercel/insights/script.js`.
   No `eval(`, `new Function`, string `setTimeout`, inline `on*=` handler or `javascript:` URL
   exists in the template (grep: zero hits). A strict CSP is therefore realistic.
   - The analytics script is Vercel's code. Vercel already hosts and builds the site, so trusting
     it adds no new party, but it is still code Face-Off does not review.
2. **Google Fonts is the only third-party load at first paint.** It is CSS, not JS. A compromised
   or hijacked stylesheet could still:
   - restyle the page, for example hide or overlay content or forge a fake "Download" button;
   - use CSS attribute selectors and `background:url()` beacons to leak attribute values.
     Password inputs do not reflect typed values into attributes, so keys typed there are not
     exposed this way.
   - It also gives Google every visitor's IP address. The Privacy Policy says so accurately
     (`viewer/template.html:4379`).
   - There is no SRI (`grep -c integrity= live page` gives 0). SRI is not possible here anyway:
     Google serves different CSS per browser.
3. **No CSP anywhere.**
   - No `<meta http-equiv="Content-Security-Policy">` in the template or the live page (grep: 0).
   - `vercel.json:15-63` sets only `Cache-Control` headers.
   - Live response headers for `https://www.faceoffcs.com/`: `Access-Control-Allow-Origin: *`,
     `Cache-Control`, `Content-Type`, `Etag`, `Strict-Transport-Security: max-age=63072000`,
     `X-Vercel-Cache`. There is no `Content-Security-Policy`, `X-Content-Type-Options`,
     `X-Frame-Options` / `frame-ancestors`, `Referrer-Policy` or `Permissions-Policy`.
   - So if any script ever gets onto the page (a future embed, an XSS from scraped data, a
     poisoned build), nothing in the browser limits where it loads from or sends data to.
   - The API functions set `X-Content-Type-Options: nosniff` (`api/notes_api.py:172`,
     `api/edge_api.py:51`). The page does not.
4. **What injected code would reach today.**
   - **Beta Key:** stored as plain text in `localStorage["faceoff.beta"]` (`:6016`, `:6023`).
   - **LLM API key and Discord webhook:** sealed in an AES-GCM "vault" (`:9646-9700`). In
     "device" mode the key is a non-extractable CryptoKey in IndexedDB `faceoff-vault`.
     Non-extractable stops copying the key out. It does not stop same-origin code from calling
     `crypto.subtle.decrypt` with it. Any script on the origin can therefore open a device-mode
     vault, and can capture a passphrase as it is typed.
   - The chat button is hidden today (`:4068` `hidden`; no code un-hides it). The settings dialog
     and the alerts (Discord webhook) are reachable from the header bell (`:6007`).
   - This is the asset a Polyfill-style compromise would harvest.
5. **Unvalidated link scheme in scraped data.** This belongs mostly to the XSS item; a CSP is its
   backstop. VOD links render as `<a href="${esc(x.vod)}">` (`:5033`) from Liquipedia data
   (`collectors/events.py:211`), with no check that the scheme is `https:`.
   - `esc()` stops attribute breakout, but a `javascript:` value would run on click.
   - A CSP without `'unsafe-inline'` in `script-src` blocks `javascript:` URLs, so the policy
     below closes this as well. The scheme check should be added regardless.
6. **Observation (not in scope, reported for completeness).** `HEAD https://faceoffcs.com/` (the
   apex) returned `403` with `X-Vercel-Mitigated: challenge` to a script client, both with curl's
   default User-Agent and with a Chrome one. `www.faceoffcs.com` returned 200 directly. Vercel
   bot or attack-challenge protection is active on the apex. Browsers pass the challenge; it was
   not investigated further.

### B. GitHub Actions

All `uses:` are GitHub's own actions, on **mutable major tags**, none pinned to a SHA (grep of
`.github/workflows/*.yml`):

| Action | Uses (file:line) |
|---|---|
| `actions/checkout@v5` | ci.yml:25,86; daily-refresh.yml:59; ledger-bootstrap.yml:33; live-refresh.yml:47; matchup-reads.yml:45; notes-facts.yml:52; roster-edit.yml:46; validate.yml:36 |
| `actions/setup-python@v6` | ci.yml:27,88; daily-refresh.yml:63; ledger-bootstrap.yml:38; live-refresh.yml:51; matchup-reads.yml:49; notes-facts.yml:56; roster-edit.yml:48; validate.yml:38 |
| `actions/cache/restore@v5`, `actions/cache/save@v5` | ci.yml:37,98; daily-refresh.yml:74,295; live-refresh.yml:61,145; notes-facts.yml:66; validate.yml:44,116 |
| `actions/cache/restore@v4` (one older major) | matchup-reads.yml:57 |

- **No third-party action** (no tj-actions, reviewdog, marketplace action) and no npm/npx step.
  The pipeline runs plain `python` on the runner and `node --check` from the runner image
  (`checks/page_smoke.py`). That is the best part of this audit.
- **The risk is lower than with a third-party action, but real.** A GitHub-owned tag can be moved
  if GitHub's own account or release process is compromised, and every workflow would pick that up
  on its next run.
- **What a moved tag would see:**
  - `DATABASE_URL`, used in every workflow (e.g. daily-refresh.yml:87);
  - `OPENAI_API_KEY` (daily-refresh.yml:170, matchup-reads.yml:78);
  - `VERCEL_DEPLOY_HOOK` (daily-refresh.yml:284 and four others);
  - a `GITHUB_TOKEN` with `contents: write` + `issues: write` (daily-refresh, live-refresh,
    notes-facts) or `actions: write` (validate).
- **Token defaults are reasonable.** The repo default is read
  (`gh api repos/.../actions/permissions/workflow` returned `"default_workflow_permissions":
  "read"`), so `ci.yml` without a `permissions:` block gets read-only. Every other workflow
  declares its permissions.
- **No `pull_request_target`** (grep: none). `ci.yml:13` runs on `pull_request`, where forks get
  no secrets. The repo is **private** (`gh repo view` gave `"visibility":"PRIVATE"`), so outside
  forks are not a path today.
- **Cache poisoning: low risk while private.** `actions/cache/restore` uses `restore-keys:
  data-` (ci.yml:41), and a PR run can save caches its own branch reads. Default-branch runs
  cannot read a cache saved on a PR branch, so this stays low.
- **No Dependabot / Renovate.** `.github/` contains only `workflows/`, so pins would not be bumped
  automatically.

### C. pip and the Vercel install

- **`requirements.txt`** has a single line, `psycopg[binary]==3.3.6`. It is pinned, but there are
  **no `--hash` lines**.
- **Transitive dependencies are not pinned.** psycopg 3.3.6 metadata (PyPI JSON) declares:
  - `psycopg-binary==3.3.6`, exact, fine;
  - `typing-extensions>=4.6; python_version < "3.13"`, **unpinned**. CI and the runners use
    Python 3.12 (`setup-python` with `python-version: "3.12"`, e.g. ci.yml:29), so pip installs
    whatever typing-extensions is newest there;
  - `tzdata` (Windows only).
  - A malicious new typing-extensions release would install with no change on our side.
- **`vercel.json:4` `installCommand`:** `python3 -m pip install --break-system-packages
  --root-user-action=ignore --disable-pip-version-check -r requirements.txt`. No
  `--require-hashes`, no `--only-binary`. It is the same file and the same exposure.
  - The Vercel build image's `python3` version was not verified. On 3.12 typing-extensions is
    pulled; on 3.13+ it is not.
- **Why it matters on Vercel.** `scripts/vercel-build.sh` runs `db/datasync.py pull --build` with
  `FACEOFF_DATA_STORE=neon`, so the Vercel build has `DATABASE_URL`. The build then writes
  `public/index.html`. Package code that runs at import time, or a modified psycopg, would have
  both the database and the page.
- **Exposure is small.** One direct dependency from a well-run project, plus one transitive
  dependency maintained by the Python typing team.
- **`.githooks/pre-push`** builds and checks locally with no installs.

### What is safe and why

- No third-party JS, no CDN script tags, no embeds. The Polyfill scenario as it happened needs a
  `<script src="https://someone-else/...">`, and Face-Off has none.
- All data and images are same-origin and content-hashed (`public/img/<hash>`, `pairs/`,
  `notes/`).
- No npm toolchain in the build, so the largest supply-chain attack surface (npm worms such as
  Shai-Hulud, 2025) does not apply.
- Only GitHub-owned actions; a read-only default token; a private repo; no `pull_request_target`.

### What is not safe

- **No CSP:** zero browser-side containment if anything gets in.
- **The page lacks** `X-Content-Type-Options`, `frame-ancestors` (the site can be framed for
  clickjacking) and `Referrer-Policy`.
- **Actions on tags, not SHAs**, in workflows that hold `DATABASE_URL`, `OPENAI_API_KEY` and a
  write token.
- **pip without hashes** and with an unpinned transitive dependency, in the Vercel build that holds
  `DATABASE_URL` and writes the page.
- **The Beta Key** is plain text in `localStorage`, readable by any script on the origin.

## Fix plan

Ordered by value per effort. Every step keeps the stdlib-only rule. Steps 1 to 3 change
`viewer/template.html`, `viewer/build_viewer.py`, `vercel.json`, `checks/page_smoke.py`,
`requirements.txt` and the workflows. Each needs its ARCHITECTURE.md change-log line (headers
and build are structure and visible behaviour). Step 4 changes the Privacy Policy.

### 1. Add a Content-Security-Policy: hash-based, emitted by the build, plus static headers

The inline app script holds `DATA` and changes every build. A static header in `vercel.json`
therefore cannot list its hash. Split the policy in two:

**1a. Static headers in `vercel.json`** (one new entry on `"source": "/(.*)"`; these never change):

```
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()
Content-Security-Policy: frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'
```

- `frame-ancestors` only works as a header, not in `<meta>`.
- Browsers enforce every CSP they receive (header and meta), so this header and the meta policy
  in 1b combine.
- Do **not** add `X-Frame-Options` as well unless old browsers matter; `frame-ancestors`
  supersedes it.

**1b. A `<meta http-equiv="Content-Security-Policy">` that `viewer/build_viewer.py` writes.** It
goes right after `<meta charset>`, before the first `<link>` or `<script>`. `main()`
(`viewer/build_viewer.py:1057`) already substitutes the placeholders. After the last substitution
it hashes the exact text of each inline `<script>` body (SHA-256, base64) and fills a placeholder
`<!--__CSP__-->`:

```
default-src 'none';
script-src 'self' 'sha256-<analytics-queue>' 'sha256-<app>';
style-src 'self' 'unsafe-inline' https://fonts.googleapis.com;
font-src https://fonts.gstatic.com;
img-src 'self' data:;
connect-src 'self' https://api.anthropic.com https://api.openai.com https://discord.com https://discordapp.com https://ptb.discord.com https://canary.discord.com;
manifest-src 'self';
base-uri 'none';
object-src 'none';
form-action 'self';
upgrade-insecure-requests
```

Why each part:
- **`script-src`:** `'self'` covers `/_vercel/insights/script.js`. The two hashes cover
  `:4023-4025` and `:4466-10287`.
  - There is no `'unsafe-inline'` and no `'unsafe-eval'`; the code needs neither (grep above).
  - That also blocks `javascript:` URLs (finding A.5) and any injected inline handler.
  - Hashing a 4 MB string in `hashlib` takes milliseconds.
- **`style-src 'unsafe-inline'`:** needed for the `<style>` block and about 60 `style="..."`
  attributes, many built in JS (e.g. `:6444`). Style injection is a far smaller risk than script
  injection, and OWASP accepts it as a step-1 compromise. Dropping Google Fonts (step 4) removes
  its host from this line.
- **`connect-src`:** the chat and Discord hosts the code actually calls.
  - **Trade-off:** the chat's free-form "base URL" field (`aiBase`, `:4136`) would be blocked for
    any other host. Since the chat is hidden today, the right call is to keep the allowlist and
    remove or limit the base-URL field when the chat ships. "Send my key to any URL I type" is not
    something the page should allow.
  - The `?notesapi=http://127.0.0.1...` developer override (`:7311-7315`) would also be blocked.
    The build should add `http://127.0.0.1:* http://localhost:*` to `connect-src` only for a local
    build, never for `public/index.html`. For example, `build_viewer.py` adds them when the
    output is not under `public/`; or simply accept that local testing of that override needs the
    meta tag removed.
- **`img-src`:** images are all `/img/<hash>` plus the `data:` favicon.
- **`frame-src`/`child-src`:** fall back to `'none'` via `default-src`; no iframes exist.
- **`upgrade-insecure-requests`:** harmless, since HSTS is already on.

**Rollout.**
- `Content-Security-Policy-Report-Only` cannot be sent in `<meta>`.
- So test before enforcing:
  1. Rebuild (`python viewer/build_bundle.py viewer/data-bundle.json && python
     viewer/build_viewer.py out/index.html`).
  2. Serve `out/` over `http://localhost`.
  3. Open it in a browser with DevTools open.
  4. Click through Home, Matches, a team, a matchup, an event, a match page, the beta page, the
     alerts settings (test Discord) and, if it can be unhidden locally, the chat.
- Any "Refused to ..." console line is a miss.
- After deploy, repeat on `https://www.faceoffcs.com` and check that the response carries the 1a
  headers (`curl -sI`).
- Optional later: add a `report-to` / `report-uri` endpoint in the header policy. There is no
  endpoint today, and a CSP report sink is itself a small data-collection feature. It needs a
  Privacy Policy line if added.

**Verify:**
- `curl -sI https://www.faceoffcs.com/ | grep -i -E "content-security|nosniff|referrer"`;
- the page source shows the meta tag with two `sha256-` values;
- the site renders and every lazy view loads;
- DevTools shows zero CSP violations;
- in DevTools, `document.body.insertAdjacentHTML("beforeend", "<img src=x onerror=alert(1)>")`
  produces a CSP refusal and no alert.

### 2. Guardrail in `checks/page_smoke.py` (runs on Vercel, CI and pre-push)

Add to the existing checks (stdlib `re` + `hashlib`, no new test file):

- **(a)** The page has the CSP `<meta>`, and its `script-src` hashes equal the SHA-256 of every
  inline `<script>` body. This catches a template edit that adds a third inline script and would
  otherwise ship a broken page.
- **(b)** Every `<script src>` is same-origin (starts with `/`, or has no scheme).
- **(c)** Every `<link rel=stylesheet|preconnect href>` and every `https?://` host in the policy
  is in a short `ALLOWED_ORIGINS` tuple in `page_smoke.py`. That tuple is the one place a new
  third party gets approved, next to a comment saying "add only with a Privacy Policy update".
- **(d)** No `<iframe>` and no `integrity`-less cross-origin `<script>`.

This is the guardrail that keeps "no third-party JS" true. A future "just paste this embed
snippet" fails the build.

**Verify:** add a throwaway `<script src="https://example.com/x.js">` locally. `python
checks/page_smoke.py out/index.html` must exit non-zero. Remove it and the check passes.

### 3. Pin the build supply chain

**3a. Actions by commit SHA**, keeping the tag as a comment:
- Rewrite every `uses:` in `.github/workflows/*.yml`, e.g.
  `uses: actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09 # v5`.
- SHAs the tags pointed to on 2026-10-27 (from `gh api repos/<o>/<r>/git/ref/tags/<tag>`):

  | Tag | Commit |
  |---|---|
  | `actions/checkout@v5` | `fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09` |
  | `actions/setup-python@v6` | `ece7cb06caefa5fff74198d8649806c4678c61a1` |
  | `actions/cache@v5` (also used for `cache/restore`, `cache/save`) | `caa296126883cff596d87d8935842f9db880ef25` |
  | `actions/cache@v4` | `0057852bfaa89a56745cba8c7296529d2fc39830` |

- **Resolve them again on the day of the change; don't copy these blindly.**
- Move `matchup-reads.yml:57` from v4 to v5 at the same time.
- Optionally enable the repo setting "Require actions to be pinned to a full-length commit SHA"
  (Settings > Actions > General, under the allowed-actions policy). Also restrict allowed actions
  to "GitHub-owned only", which matches today's usage exactly.
- **Verify:**
  `grep -nE "uses: [^@]+@" .github/workflows/*.yml | grep -vE "@[0-9a-f]{40}"` prints nothing.
  The next CI and daily-refresh runs pass.

**3b. Dependabot** (`.github/dependabot.yml`: `github-actions` weekly and `pip` weekly):
- It bumps SHA pins and their `# vX` comments by PR, so pinning does not mean "frozen forever".
- This is config, not code; it fits the conventions. Jack reviews the PRs.

**3c. pip hashes.**
- Change `requirements.txt` to exact pins with hashes for every package on Linux/3.12:
  `psycopg==3.3.6`, `psycopg-binary==3.3.6`, `typing-extensions==<current>`, each with `--hash=sha256:...`
  lines. Take the hashes from PyPI's JSON (`https://pypi.org/pypi/<pkg>/<ver>/json`, field
  `digests.sha256`). Use the manylinux x86_64 cp312 wheel for psycopg-binary, plus the Windows
  wheel if Jack installs locally on Windows; `tzdata` too for Windows.
- Keep `psycopg[binary]` semantics by listing `psycopg-binary` explicitly.
- With any `--hash` present, pip enters hash-checking mode. Every dependency must then be pinned
  and hashed, or the install fails. That failure is the protection.
- Add `--require-hashes --only-binary=:all:` to `vercel.json:4` and to the workflow `pip install`
  lines (ci.yml:34,93; daily-refresh.yml:69; ledger-bootstrap.yml:43; live-refresh.yml:57;
  matchup-reads.yml:54; notes-facts.yml:62; roster-edit.yml:53; validate.yml:57).
  `--only-binary` stops any source build (`setup.py`) from running at install time.
- **Verify:**
  - `python -m pip install --dry-run --require-hashes --only-binary=:all: -r requirements.txt`
    succeeds on the runner;
  - the next Vercel build log shows the install with no resolver step;
  - changing one hash character locally makes the install fail with `THESE PACKAGES DO NOT MATCH
    THE HASHES`.

### 4. Remove the last third-party load: self-host Saira

- Saira is SIL Open Font License, so self-hosting is allowed.
- Download the variable woff2 files (latin, and latin-ext if team names need it). Serve them
  content-hashed under `public/img/` or a new `public/fonts/`, which already has an immutable
  cache header (`vercel.json`, `/img/(.*)`), from `build_viewer.py`, the same way images are copied.
- Replace `viewer/template.html:7-9` with an inline `@font-face` pointing at the hashed file, and
  `<link rel="preload" as="font" crossorigin>` for first paint.
- Then `style-src` drops `https://fonts.googleapis.com` and `font-src` becomes `'self'`.
  Nothing cross-origin loads at first paint.
- **Privacy Policy:** remove the Google Fonts paragraph (`viewer/template.html:4379`) and update
  Sections 2 to 7 plus the "Effective / Last updated" dates (`:4364`). If the Terms are untouched,
  `TOS_VERSION` stays.
- **Verify:**
  - the DevTools Network tab on a fresh load shows only `www.faceoffcs.com` requests;
  - a screenshot shows Saira rendering (condensed headings unchanged);
  - page size and gzip size are reported (the font is a separate file, so the page does not grow).

### 5. Shrink what injected code could steal (defence in depth)

This overlaps the secrets-in-browser item; listed so it is not lost.
- **Beta Key:** do not keep it in plain `localStorage["faceoff.beta"]`
  (`viewer/template.html:6016,6023`). The planned direction is a server-set `HttpOnly; Secure;
  SameSite=Strict` session cookie from `api/edge_api.py`, so page JavaScript never holds the key.
  Until then, default "remember" to off.
- **Link schemes:** validate `vod` to `^https://` at build time (`collectors/events.py:211`) or at
  render time (`:5033`).

## Future risk

- **Ads, affiliate links, analytics or tracking pixels (paid tier / growth).** Ad networks and tag
  managers are the Polyfill pattern exactly: dynamic third-party JS that can't be hash-pinned and
  changes owner or behaviour without notice.
  - If ads come, put them in a sandboxed cross-origin `<iframe sandbox="allow-scripts
    allow-popups">` with a matching `frame-src`. Never run ad script in the main page.
  - Add the origin to `ALLOWED_ORIGINS` (step 2) and to the Privacy Policy in the same change.
- **Payments.** Use a hosted checkout redirect (Stripe Checkout) instead of embedding a payment
  form script in the page.
  - PCI DSS v4.0 requirements 6.4.3 and 11.6.1 require an inventory, integrity checks and
    change-detection for every script on payment pages; Polyfill was the reason they were
    written.
  - If Stripe.js must run on-page, it is the one allowed script origin: `script-src
    https://js.stripe.com`, `frame-src https://js.stripe.com`, and nothing else.
- **Accounts.** Session tokens must be `HttpOnly` cookies from day one, never `localStorage`. The
  CSP from step 1 must be in place **before** accounts launch. An auth SDK, e.g. Neon Auth / Better
  Auth client, should be bundled or self-hosted at a fixed version, not loaded from a CDN.
- **Chatbot (server-side Ask mode).**
  - When the chat moves server-side (the deferred plan), the browser no longer calls LLM APIs.
    Remove `api.anthropic.com` / `api.openai.com` from `connect-src` and drop the BYOK vault and
    free-form base-URL field.
  - Any LLM output rendered as HTML stays escaped (`mdLite` escapes first, `:9934`). The CSP is
    the backstop if that ever slips.
  - New Python dependencies for it, e.g. an SDK, go into the hashed `requirements.txt`.
- **Live Edge (Polymarket in the browser).** If the page ever calls Polymarket or a WebSocket
  directly, add that exact origin to `connect-src`. Prefer proxying through `api/` so the browser
  keeps one origin.
  - Never embed Polymarket widgets in the main page; frame them if needed.
- **Any new GitHub Action.**
  - A third-party action (e.g. a Slack notifier or deploy helper) goes in only SHA-pinned, from a
    reviewed commit.
  - It goes only in a job whose secrets it needs, and with `permissions:` at the minimum.
  - Never add `pull_request_target` with a checkout of PR code.
  - If the repo ever becomes public, re-check cache keys and fork PR settings.
- **Any npm toolchain** (a bundler, a framework). It would multiply the dependency count by
  hundreds and bring install scripts. If it ever comes: a lockfile, `npm ci --ignore-scripts`,
  and Dependabot. Today's stdlib-only rule is the strongest control here; keep it.

## Sources

- Sansec, "Polyfill supply chain attack hits 100K+ sites" (June 2024): https://sansec.io/research/polyfill-supply-chain-attack
- Cloudflare, automatic replacement of polyfill.io links: https://blog.cloudflare.com/automatically-replacing-polyfill-io-links-with-cloudflares-mirror-for-a-safer-internet/
- CISA alert, tj-actions/changed-files (CVE-2025-30066) and reviewdog/action-setup: https://www.cisa.gov/news-events/alerts/2025/03/18/supply-chain-compromise-third-party-tj-actionschanged-files-cve-2025-30066-and-reviewdogaction-setup
- Wiz, tj-actions/changed-files incident: https://threats.wiz.io/all-incidents/tj-actionschanged-files-supply-chain-attack
- PyPI blog, Ultralytics attack analysis (Dec 2024): https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/
- pip, secure installs / hash-checking mode: https://pip.pypa.io/en/stable/topics/secure-installs/
- GitHub, security hardening for Actions (pin to full-length commit SHA): https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions#using-third-party-actions
- OWASP Content Security Policy Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Content_Security_Policy_Cheat_Sheet.html
- OWASP Third Party JavaScript Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Third_Party_Javascript_Management_Cheat_Sheet.html
- MDN, Subresource Integrity: https://developer.mozilla.org/en-US/docs/Web/Security/Subresource_Integrity
- MDN, CSP `frame-ancestors` (header only, ignored in `<meta>`): https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Content-Security-Policy/frame-ancestors
- W3C CSP Level 3 (hash sources, `<meta>` delivery): https://www.w3.org/TR/CSP3/
- Vercel, project configuration `headers`: https://vercel.com/docs/project-configuration#headers

## Not verified

- The Python version of Vercel's build image (it decides whether typing-extensions is installed
  there).
- Which environment variables the Vercel project exposes to the build and the functions. That
  `DATABASE_URL` is present is inferred from `scripts/vercel-build.sh` pulling from Neon.
- The exact network calls `/_vercel/insights/script.js` makes. They are expected to be
  same-origin `/_vercel/insights/*`; confirm in DevTools during the CSP rollout.
