# 19. Open redirect (and DOM XSS through hash routing / data-built links)

**Verdict:** Partly exposed. There is no open redirect anywhere: no server redirect takes a URL from input, and no client code sends the visitor to a URL from input. The weak spot is one scraped link. The VOD link on match pages comes straight from Liquipedia wikitext, which anyone can edit, and nothing checks its scheme or host. Today that lets someone plant an arbitrary `https://` phishing link labelled "VOD" on faceoffcs.com. A `javascript:` value would not execute in current Chrome or WebKit, but only because of `target="_blank" rel="noopener"`, which is a thin, browser-dependent guard (Firefox was not tested).

**Severity if exploited:** Medium. It would be a phishing link on a trusted page, which is Low to Medium. If the `rel="noopener"` guard is ever dropped, a `javascript:` VOD becomes stored XSS on every visitor's copy of the page, which is High: it would steal the beta key from `faceoff.beta`, and it could make the page's own vault decrypt the AI API key and the Discord webhook.

## In plain English

An "open redirect" is a link on your own domain that forwards people to any site the attacker names, for example `faceoffcs.com/login?next=https://evil.example`. Victims trust the faceoffcs.com part, click, and land on a fake page. In login systems (OAuth, "Sign in with Google") the same trick can carry a login token to the attacker.

The close cousin is a link whose address comes from data you do not control. If that address is `javascript:...`, clicking it runs the attacker's code inside your site. It can then read anything the site keeps in the browser.

Face-Off has no login and no redirect endpoints, so the classic attack has nothing to hit. The real gap is the "VOD" links. They are copied from Liquipedia, a public wiki, without checking where they point. Someone who edits a Liquipedia match page can make Face-Off show a "VOD" link to any website.

## How the attack works

- **Server-side open redirect (CWE-601):** an endpoint reads `?next=`, `?url=` or `?returnTo=` and replies `302 Location: <that value>`. It is used for phishing, because the link starts with a trusted domain and passes mail filters. In OAuth it is used for token or code theft: the identity provider allows any `redirect_uri` under the site's domain, and an open redirect on that domain forwards the code to the attacker.
  - Real case: Salt Labs chained a loose Facebook `redirect_uri` path check with an open redirect on Booking.com into full account takeover.
  - RFC 9700 (OAuth 2.0 Security BCP) now requires exact `redirect_uri` matching for this reason.
- **Client-side (DOM-based) open redirect:** JavaScript does `location = params.get("next")`, `location.href = location.hash.slice(1)` or `window.open(userValue)`.
- **DOM XSS through routing:**
  - A router puts part of `location.hash` into `innerHTML`, for example `#p-<img src=x onerror=...>`.
  - Or it builds `<a href>` from data or route parts without checking the scheme, so `javascript:` URLs run on click. HTML-escaping does not stop a `javascript:` URL: the attribute stays valid and the browser runs it.
- **Reverse tabnabbing:** `target="_blank"` without `rel="noopener"` lets the opened site rewrite the opener tab to a phishing page. Modern browsers imply `noopener` for `_blank`, but explicit is safer.

## Does it apply to Face-Off?

### 1. Server redirects: none (safe)

- `vercel.json` has no `redirects` or `rewrites` block. It only has `headers`, `functions` and `cleanUrls: true` (vercel.json:14).
- `api/notes_api.py` and `api/edge_api.py` only ever send JSON. A grep for `Location`, `redirect` and 30x across `api/*.py` finds no `Location` header and no 30x status (the send paths are notes_api.py:167-188 and edge_api.py:42-70).
- `api/_beta.py` does not redirect.

### 2. The router: `route()` (viewer/template.html:8972-8995)

`const h = decodeURIComponent((location.hash || "#home").slice(1))`. Route parts go to these views:

| Hash | View | How the route part is used | Result |
|---|---|---|---|
| `#p-` | `viewPlayer(raw)` | The only place a route part is echoed, and it goes through `esc()` (template:8804, `esc` at :4492). | Safe |
| `#t-` | `viewTeam` | Shows a static "not found" for unknown slugs (template:7841-7846). `ctx/teams/${slugv}.json` is fetched only after the slug resolves to a known team. | Safe |
| `#e-` | `viewEvent` | Shows a static "not found" for unknown slugs (template:6646). | Safe |
| `#m-` | `viewMatch` | Shows a static "not found" for unknown ids (template:7467). | Safe |
| `#record.x`, `#matches.x`, event sub-tabs | | Only compared against fixed strings (template:8153, 8481-8482, 6648). | Safe |

- `location` is never assigned from input. Every `location.hash = ...` is built from fixed prefixes plus dataset values the page wrote itself (template:9253, 9363, 9372, 9375, 9571).
- The only `window.open` is template:9570. It opens an HLTV URL built by `phref()`, and only when the value starts with `http(s):`.
- The query string is read in one place, `?notesapi=` (template:7311-7316). It only accepts `http://127.0.0.1` or `http://localhost`; anything else falls back to `/api/notes_api`.

**Crafted-hash test.** I ran a throwaway Playwright test against a fresh local build (`python viewer/build_viewer.py <scratch>/index.html`, served by `http.server`, in Chrome). For each URL I recorded dialogs, page errors, injected nodes and outgoing requests.

| Hash or URL | Result |
|---|---|
| `#p-<img src=x onerror=alert(1)>` and its %-encoded form | Text rendered escaped; no dialog, no injected node |
| `#t-<svg onload=alert(1)>`, `#e-"><img ...>.matchup`, `#e-x.<img ...>`, `#record.<img ...>`, `#matches.<img ...>` | No dialog, no injected node |
| `#m-javascript:alert(1)`, `#javascript:alert(1)` | "not found" or Home; nothing runs |
| `#t-../../index` | "Team not found"; no traversal fetch |
| `?notesapi=https://evil.example/api/notes_api` | Ignored: no request went to evil.example |
| `#%E0%A4%A`, `#p-%` | **Uncaught `URIError: URI malformed`, blank page** |
| `#e-constructor`, `#e-__proto__.matchup`, `#e-toString.matchup` | **TypeError, blank page** |
| `#t-constructor`, `#t-__proto__` | **Junk team page titled "function Object() { [native code] }" / "[object Object]"**, plus fetches of `ctx/teams/constructor.json` and `ctx/teams/__proto__.json` |
| `#p-constructor` | Junk player page |

The last three groups are robustness bugs, not injection: the text stays escaped. They happen because `EV_BY`, `BY_SLUG` and `DATA.players` are plain objects (template:4562-4565), so prototype keys resolve to something.

### 3. Links built from data

Every `href="${...}"` in the template (I enumerated them with a script):

| Link | Source | Scheme/host checked? | Verdict |
|---|---|---|---|
| **Map VOD** `<a href="${esc(x.vod)}" target="_blank" rel="noopener">` (template:5033) | `collectors/events.py:211`: `"vod": nm.get("vod", "").strip() or None`, raw from the Liquipedia `{{Map}}` template | **No.** No scheme check, no host check, anywhere from wikitext to page | **Gap** |
| Notes `source_url` (template:7126, 7425) | LLM web-search output (`collectors/notes_fetch.py`) | Yes: `insights/notes_facts.py:104` rejects anything not `https://`, at write time and again at read time (`clean()`, notes_facts.py:187-197, used by insights/notes.py:139) | Scheme safe; host is any https site the LLM found (prompt-injection angle is item 09) |
| Player HLTV link `phref`/`pext` (template:8737-8742) | Fixed `https://www.hltv.org/player/` plus a `"<int id>/<slug>"` from hand-maintained `data/hltv_players.json` (build_viewer.py:165-174, `int()` on the id); otherwise an HLTV search with `encodeURIComponent` | Host fixed; all 325 slugs match `[a-z0-9-]+` | Safe |
| Search option `data-href="${x.href}"` (template:9536) | `#t-<slug>`, `#m-<id>` or `phref()`; slugs and ids are `[a-z0-9-]` (events.py:154-155, :466) | **Not escaped** | Safe today only because the inputs happen to be clean; should be `esc()` |
| `${all}`, `${more}` (template:5666, 5904) | Fixed `#...` strings | n/a | Safe |
| `img src` (logos, flags, events) | Build-generated local `img/` paths | n/a | Safe |

Current data: all 1,511 VOD values in `viewer/data-bundle.json` are `https://youtu.be/...`, and the one notes `source_url` is `https://www.hltv.org/...`. So nothing is planted today. The attack needs a Liquipedia edit that survives until the next refresh.

**Does a `javascript:` VOD run?** I tested in Playwright by clicking a `javascript:` link that writes to localStorage, so the test does not depend on catching a dialog:

| Browser | `rel="noopener"` (Face-Off today) | `noopener noreferrer` | No `rel` |
|---|---|---|---|
| Chrome (installed) | Opened `about:blank`, nothing ran | Same | Same |
| WebKit 27.2 (Safari engine; all iOS browsers) | Nothing ran | Nothing ran | **Ran and read Face-Off's localStorage** (`"null read=SECRET"`) |
| Firefox | Not tested: Playwright's Firefox build was not installed | | |

A same-tab `javascript:` link (no `target`) ran in Chrome in an earlier probe.

So the current markup is protected only by `target="_blank" rel="noopener"`, and only in the engines I tested. One refactor that drops either attribute turns a wiki edit into stored XSS.

What such an XSS would reach: the beta key in plain localStorage (`faceoff.beta`, template:6016). The AI-provider API key and the Discord webhook are sealed with a non-extractable IndexedDB key (template:9620-9626). Code running in the origin cannot export that key, but it can ask the page's own vault to decrypt with it, so these secrets are reachable too. There is no Content-Security-Policy (none in `vercel.json` or the template) to act as a backstop.

**Phishing variant (works today).** `|vod=https://evil.example/fake-login` on Liquipedia would show as a normal "VOD" link on a Face-Off match page, which lends trust to the attacker's site.

**`target=_blank` without `rel=noopener`:** none. All four `_blank` links carry `rel="noopener"` (template:5033, 7126, 7425, 8742), and `window.open` passes `"noopener"` (template:9570).

### 4. Live checks (faceoffcs.com)

I made 13 requests in total, for example:
- `curl -sD- https://faceoffcs.com/`
- `curl -sD- https://faceoffcs.com//evil.example.html`
- `curl -sD- "https://faceoffcs.com/api/notes_api?next=https://evil.example&url=https://evil.example"`
- `curl -sD- "http://faceoffcs.com/?next=https://evil.example"`

Results:

| Request | Response |
|---|---|
| Every https request, including with a Chrome User-Agent | `HTTP/1.1 403 Forbidden`, `X-Vercel-Mitigated: challenge`. Vercel's bot challenge is on, so I could not see the real responses. |
| `http://faceoffcs.com/?next=https://evil.example` | `308`, `Location: https://faceoffcs.com/?next=https://evil.example`. This is the normal HTTP-to-HTTPS upgrade on the same host, not an open redirect. |
| `https://www.faceoffcs.com/x` | `404` (www does not redirect) |

**Not verified:** whether Vercel's `cleanUrls` `.html` redirect mishandles `//host.html` or `/%2F%2Fhost.html` paths (a protocol-relative `Location`). Check it in a browser that passes the challenge (step 6).

## Fix plan

1. **Validate VOD URLs where they are ingested** (`collectors/events.py` `parse_map`, line 211). Keep the value only if it parses with `urllib.parse.urlsplit`, the scheme is `https`, and the host is on a short allowlist: `youtu.be`, `youtube.com`, `www.youtube.com`, `m.youtube.com`, `twitch.tv`, `www.twitch.tv`, `kick.com`. Otherwise store `None`.
   - Verify with a throwaway script: rebuild the bundle and confirm all 1,511 current VODs survive. Feed `javascript:alert(1)`, `https://evil.example/` and `//evil.example` through `parse_map` and confirm each comes out `None`.
2. **Defence in depth in the page.** Add one helper next to `esc` in `viewer/template.html`, for example `extHref(u, hosts)`. It returns `u` only if `new URL(u)` has protocol `https:` and an allowed host, and `""` otherwise. Make every external link go through it: VOD (5033), notes `source_url` (7126, 7425; allow any https host there, but reject other schemes), and `phref` (8742). Then a bad value from any future pipeline renders no link instead of a dangerous one.
   - Verify: in the local build, set one map's `vod` to `javascript:alert(1)` and confirm no anchor renders.
3. **Escape `data-href`** at template:9536 (`data-href="${esc(x.href)}"`). In `goSearch` (9567-9571), allow only `#...` or `https://www.hltv.org/...`.
4. **Router robustness:**
   - Wrap `decodeURIComponent` in `route()` in try/catch and fall back to the raw hash.
   - Use own-property lookups (`Object.hasOwn(EV_BY, slug)` and the same for `MATCH`, `BY_SLUG`, `DATA.players`, `ctxIdx().bySlug`), or build those maps with `Object.create(null)`.
   - Verify by re-running the crafted hashes above: `#%E0%A4%A`, `#e-constructor` and `#t-__proto__` should show the normal "not found" state with no page error.
5. **Guardrail.** Add a check in `checks/page_smoke.py`, which already runs in the Vercel build, CI and pre-push. Scan the `DATA` object in the built page and fail if any `vod` or `source_url` is not `https://`, or if the literal `javascript:` (case-insensitive) appears anywhere in the inlined data or the lazy `notes/` files.
   - Verify: run it on a doctored copy of the page and confirm it fails.
6. **Confirm the Vercel path behaviour once by hand.** In a normal browser, open `https://faceoffcs.com//evil.example.html` and `https://faceoffcs.com/%2F%2Fevil.example.html`. Confirm you stay on faceoffcs.com (a 404 or the site) and are never sent to evil.example.
7. **Optional, with item 18 (headers): a Content-Security-Policy in `vercel.json`.** Even `script-src 'self' 'unsafe-inline' <analytics host>` cannot block `javascript:` hrefs while inline script is allowed. The real defence is steps 1-2. A full CSP needs the inline script moved to a hashed or nonced file, which is a bigger change.

## Future risk

- **Accounts / login (OAuth, magic links):**
  - Any `?next=` or `returnTo` must accept only a same-site path: it starts with a single `/`, not `//` or `/\`, and is checked against a list of known routes, or else it is a hash route the router already knows.
  - Never redirect to an absolute URL taken from input.
  - Register exact `redirect_uri` values with every identity provider (RFC 9700), with no wildcards and no "any path under the domain".
  - Password-reset and magic-link emails must build their links from a fixed configured origin, never from the request's `Host` header (see item 16).
- **Payments (Stripe Checkout or similar):** set `success_url` and `cancel_url` on the server from constants, never from client input.
- **Chatbot:** model output is untrusted and can be steered by prompt injection (item 09).
  - Render it as text, or as markdown through a sanitizer whose link rule is the same `extHref` allowlist.
  - Never put model markdown into `innerHTML` raw.
  - A chatbot that cites sources is exactly the "link from data" case.
- **Live Edge (Polymarket links):** build market links as `https://polymarket.com/event/${encodeURIComponent(slug)}` with a fixed host. Never use a URL field from the Polymarket API as-is.
- **Any new scraped field that is a URL** (team websites, streams, social links): it must go through the step 1 ingest validation and the step 2 page helper, and step 5's check should cover it.

## Sources

- OWASP Unvalidated Redirects and Forwards Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Unvalidated_Redirects_and_Forwards_Cheat_Sheet.html
- OWASP DOM based XSS Prevention Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/DOM_based_XSS_Prevention_Cheat_Sheet.html
- OWASP XSS Prevention Cheat Sheet (URL contexts: validate scheme, escaping is not enough): https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html
- CWE-601 URL Redirection to Untrusted Site: https://cwe.mitre.org/data/definitions/601.html
- PortSwigger, DOM-based open redirection: https://portswigger.net/web-security/dom-based/open-redirection
- PortSwigger, OAuth redirect_uri attacks: https://portswigger.net/web-security/oauth
- Salt Security, "Traveling with OAuth: Account Takeover on Booking.com": https://salt.security/blog/traveling-with-oauth-account-takeover-on-booking-com
- CSO Online write-up of the Booking.com chain: https://www.csoonline.com/article/3689869/booking-com-account-takeover-flaw-shows-possible-pitfalls-in-oauth-implementations.html
- RFC 9700, OAuth 2.0 Security Best Current Practice (exact redirect URI matching): https://www.rfc-editor.org/rfc/rfc9700
- MDN, `rel=noopener`: https://developer.mozilla.org/en-US/docs/Web/HTML/Attributes/rel/noopener
- OWASP, Reverse Tabnabbing: https://owasp.org/www-community/attacks/Reverse_Tabnabbing
- Vercel `cleanUrls` docs: https://vercel.com/docs/project-configuration#cleanurls

## Resolution (2026-10-28)

**Status: fixed.** A scraped or AI-written URL can no longer become a link to another kind of site, and the router no longer breaks on bad hashes.

### What was done

1. **VODs are checked when they are scraped** (`collectors/events.py`). New `VOD_HOSTS` and `safe_vod()`. `parse_map` keeps a `|vod=` value only if all of these hold:
   - it parses with `urlsplit` and the scheme is `https`;
   - it has no userinfo, no port, no whitespace or control characters, and is at most 500 characters;
   - the host is exactly one of: `youtu.be`, `youtube.com`, `twitch.tv`, `kick.com`, `blast.tv`, `bilibili.com`, each with its `www.` form, plus `m.youtube.com`, `m.twitch.tv` and `m.bilibili.com`.

   Anything else is stored as `None`, so no link is shown. The hosts are the ones the cached Liquipedia `{{Map}}` templates actually use, plus Twitch.
   - Current bundle: all **1,535** VODs survive (all `https://youtu.be`). The rebuilt bundle is identical to the old one apart from `generated_at`.
   - Whole raw cache (`data/raw/pages`, 973 pages): **28,753** of 28,759 `{{Map}}` VODs are kept. The 6 dropped are broken entries:
     - 3 `hhttps://www.youtube.com/...` typos;
     - 2 `http://youtube.com/...`;
     - 1 that is just `mibr`.
   - These come out `None`: `javascript:alert(1)`, `JaVaScRiPt:`, ` javascript:` (leading space), `https://evil.example/`, `//evil.example`, `http://youtu.be/x`, `https://youtu.be.evil.example/x`, `https://user@youtu.be/x`, `https://youtu.be:444/x`, a value with a newline, and `data:text/html,...`.
2. **One page helper for external links** (`viewer/template.html`). `extHref(url, kind)` sits next to `esc`, with its allowlist `EXT_HOSTS`. It returns the URL only if `new URL()` parses it and all of these hold, and returns `""` otherwise:
   - the protocol is `https:`;
   - it has no userinfo and no port;
   - the host is allowed for its kind:
     - `vod`: the exact host list above;
     - `hltv`: hltv.org or a subdomain;
     - `src`: `notes_facts.SOURCE_HOSTS` or a subdomain;
     - `liquipedia`: liquipedia.net, kept for future links.

   Links routed through it:
   - Map VOD: no anchor when it is rejected.
   - Notes `source_url`: falls back to the plain source label.
   - Player-form `source_url` (HLTV only): falls back to plain text.
   - Player HLTV links (`pext`).
3. **Search box.** `data-href` is now escaped (`esc(x.href)`). `goSearch` opens a new tab only for an `extHref(..., "hltv")` URL and otherwise follows only `#...` hashes.
4. **Router robustness.**
   - `route()` wraps `decodeURIComponent` in try/catch and falls back to the raw hash.
   - `BY_SLUG`, `EV_BY`, `MATCH`, `CTX.bySlug` and `CTX.byName` are null-prototype maps.
   - Player lookups (`viewPlayer`, `phref`) use an `own()` own-property helper.
   - Result: prototype keys find nothing and fall through to the normal not-found view.
5. **Guardrail** (`checks/page_smoke.py`, which already runs in the Vercel build, CI and pre-push; no new workflow or step). New `data_links()`. It fails the build if any of these is true:
   - any `vod` in the inlined data constants (`DATA`, `IMG`, `FIXTURES`, `RESULTS`, `META`, `NOTES`) or the lazy `notes/`, `ctx/`, `pairs/`, `sim/` JSON files is not https on `events.VOD_HOSTS`;
   - any `source_url` there is not https on `notes_facts.SOURCE_HOSTS`;
   - any string there contains `javascript:` or `vbscript:` (checked case-insensitively, with whitespace removed);
   - the template's `EXT_HOSTS.vod` / `.src` lists drift from the Python lists.

   It adds about 2 s to the check.

### Verification (actual results)

- `python viewer/build_bundle.py ... && python viewer/build_viewer.py out/index.html && python checks/page_smoke.py out/index.html`: OK.
  - Page size: 4,271,652 bytes (929,289 gzip); unchanged in substance.
- `python -m unittest discover -s tests`: 180 tests, OK (6 skipped).
- **Playwright** (Chrome, local `http.server`), each hash in a fresh page:
  - The hashes tested: every hash from the table above, plus `#p-%`, `#%E0%A4%A`, `#e-constructor`, `#e-__proto__.matchup`, `#e-toString.matchup`, `#e-hasOwnProperty`, `#t-constructor`, `#t-__proto__`, `#p-constructor`, `#p-__proto__`, `#m-constructor` and `#m-__proto__`.
  - All of them: no page error, no dialog, no injected node, no "function Object" / "[object Object]", and no fetch of `ctx/teams/constructor.json` or `__proto__.json`.
  - `#e-…` shows "Tournament not found", `#t-…` "Team not found", `#m-…` "That match isn't in this snapshot", and `#p-…` "We have no player called …".
  - `#%E0%A4%A` shows Home. This is the router's normal answer for any unknown top-level hash, the same as `#javascript:alert(1)`.
- **Planted VODs.** In a scratch copy of the built page, one match's two VODs were set to `javascript:localStorage.setItem('pwned','1')` and `https://evil.example/fake-login`.
  - The Results tab rendered **no** VOD anchor and the page threw no error. `localStorage.pwned` stayed unset.
  - `page_smoke` on that copy failed, naming both values.
  - A planted `notes/` file with an `evil.example` `source_url` and a `JavaScript :` string also failed.
  - A template whose `EXT_HOSTS.vod` was edited failed with the drift error.
- The unmodified match page still shows its VOD links with the same hrefs (for example `https://youtu.be/1Zuz3qKR-xM?t=31`), styled and underlined as before.
- Search still works: typing a team + Enter goes to `#t-team-vitality`, and a player + Enter opens `https://www.hltv.org/player/11893/zywoo`.
- **Step 6 (Vercel paths), checked live** with 3 read-only requests. Every redirect stays on faceoffcs.com with a single-slash relative path, so there is no protocol-relative redirect:

  | Request | Response |
  |---|---|
  | `https://faceoffcs.com//evil.example.html` | `308 Location: /evil.example.html` |
  | `/%2F%2Fevil.example.html` | `308 Location: /%2F%2Fevil.example` |
  | `//evil.example` | `308 Location: /evil.example` |

### Deliberately not done

- **No http-to-https upgrade of VODs.** The 2 `http://youtube.com` entries in old cached pages are dropped, not rewritten, to keep the rule simple: https only.
- **No CSP change.** The page CSP is item 07/18's work and already exists. Steps 1-2 here are the real defence against `javascript:` hrefs.
- **No new test in `tests/`** (CLAUDE.md). The guardrail lives inside the existing `page_smoke` check.
- **No Privacy Policy or Terms change.** Nothing collected or sent changed.

### For Jack

Nothing to do. When a new VOD host shows up on Liquipedia (its links would silently disappear), add it in three places; `page_smoke` fails the build if the first two disagree:
- `events.VOD_HOSTS`;
- the template's `EXT_HOSTS.vod`;
- this report.
