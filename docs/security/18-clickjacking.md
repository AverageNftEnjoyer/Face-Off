# 18. Clickjacking (UI redressing)

**Verdict:** Exposed now. Any website can load faceoffcs.com inside an invisible frame: the live page sends neither `X-Frame-Options` nor a `Content-Security-Policy` with `frame-ancestors`, and `vercel.json` sets no security headers at all.
**Severity if exploited:** Low today, because Face-Off has no accounts, no money and no action a framed click can do that hurts the visitor. The browser's storage partitioning also means a framed copy of the site cannot see the visitor's real beta key or settings. It rises to **High** the day accounts, payments, OAuth sign-in or Live Edge actions arrive. The fix is a few lines of `vercel.json`, so it is worth shipping now.

## In plain English

Clickjacking means another website shows Face-Off inside an invisible window (an iframe set to transparent) and lays its own bait on top, such as "Click to claim your free skin". The visitor thinks they are clicking the bait. The click actually lands on a Face-Off button underneath, in the visitor's own browser.

An attacker gets whatever that one click does on Face-Off. Today that is very little:

- the Terms "Agree" bar;
- "Forget this key" on the beta page;
- "Clear follows";
- a test alert sent to the visitor's own Discord webhook.

None of these give the attacker data or money. Two other abuses are more realistic today:

- **Brand abuse.** A scam or tipster site can wrap the real faceoffcs.com in its own page, add its own Polymarket referral links or "VIP picks" around it, and borrow Face-Off's credibility. The Terms already forbid this ("copy, frame, mirror...", `viewer/template.html:4245`), but nothing technically stops it.
- **Later features.** Once there is a "Subscribe", "Connect wallet", "Delete account" or "Authorize" button, one hijacked click is a real loss.

The fix is to tell browsers "never show this site inside someone else's page". It takes two response headers.

## How the attack works

1. The attacker's page embeds the target: `<iframe src="https://faceoffcs.com/#beta" style="opacity:0;position:absolute;top:..;left:..">`.
2. CSS lines up the target's button exactly under a visible decoy button. `pointer-events` sends the click through to the frame.
3. The click is a genuine, trusted user click inside the target's origin. So the target's JavaScript runs exactly as if the user meant it, and Same-Origin Policy does nothing about it. Variants include:
   - **cursorjacking:** a fake cursor drawn at an offset from the real one;
   - **drag-and-drop:** text dragged into the target's inputs;
   - **keystroke redirection:** a frame focused under a fake text box, so the typing goes into the target.
4. **Defence:** the browser refuses to render the page in a frame when the response carries `Content-Security-Policy: frame-ancestors 'none'` (modern) or `X-Frame-Options: DENY` (legacy, still honoured by every browser). Both must be HTTP headers: a `<meta>` tag is ignored for either. JavaScript "frame-busting" (`if (top !== self) top.location = self.location`) is known to be bypassable, for example with a sandboxed iframe, double framing or `onbeforeunload`. OWASP calls it the weakest option.
5. **DoubleClickjacking** (Paulos Yibelo, Dec 2024) is a newer variant. It needs no iframe, so the headers above do not stop it:
   - the attacker page asks for a double-click ("captcha");
   - on the first mousedown it swaps the window under the cursor to the real target as a top-level page, often an OAuth "Authorize" screen;
   - the second click lands on the real button.

   Mitigations:
   - sensitive buttons stay disabled until a real pointer movement or keypress happens on that page;
   - re-confirmation is done on the server.

Real incidents:

- **Adobe Flash Settings Manager (2008).** Robert Hansen and Jeremiah Grossman coined "clickjacking" by showing a framed Flash settings page that turned on a visitor's webcam and microphone.
- **Twitter "Don't Click" worm (Feb 2009).** A framed Twitter page with a pre-filled tweet made each victim tweet the link on.
- **Facebook "likejacking" (2010 onwards).** Invisible Like buttons spread spam pages.
- **DoubleClickjacking demos (2024-25).** Account takeovers through OAuth consent on Shopify, Slack and Salesforce (researcher's claims).

## Does it apply to Face-Off?

### Live headers (read-only checks, 2026-10-28 00:07 UTC)

`curl -sS -I https://faceoffcs.com/` (the page) returned:
```
HTTP/1.1 200 OK
Access-Control-Allow-Origin: *
Cache-Control: public, max-age=0, must-revalidate
Content-Type: text/html; charset=utf-8
Server: Vercel
Strict-Transport-Security: max-age=63072000
X-Vercel-Cache: HIT
```
The page has no `X-Frame-Options`, `Content-Security-Policy`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` or `Cross-Origin-Opener-Policy`. `https://www.faceoffcs.com/` returned the same headers, also as a 200, not a redirect to the apex.

`curl -sS -I https://faceoffcs.com/status.json` (a lazy file) returned the same set: `Cache-Control: no-store` from `vercel.json:35-42`, HSTS, and nothing else.

`curl -sS -I https://faceoffcs.com/api/notes_api` returned `400`, with `X-Content-Type-Options: nosniff` (set in code, `api/notes_api.py:172`) and `Access-Control-Allow-Origin: *`. It sends no XFO or CSP.

`curl -sS -I https://faceoffcs.com/api/edge_api` returned `401`, with these headers:
- `X-Content-Type-Options: nosniff` (`api/edge_api.py:51`);
- `Access-Control-Allow-Origin: https://faceoffcs.com` (`api/edge_api.py:42`);
- `Cache-Control: private, no-store`;
- `WWW-Authenticate: Bearer`.

It sends no XFO or CSP.

What the live checks found, header by header:

| Header | Page | Lazy files (`status.json`; `/img`, `/pairs`, `/notes`, `/sim`, `/ctx` by config) | `/api/*` |
|---|---|---|---|
| X-Frame-Options | missing | missing | missing |
| CSP (frame-ancestors) | missing | missing | missing |
| Strict-Transport-Security | `max-age=63072000` (Vercel's default; no `includeSubDomains`, no `preload`) | same | same |
| X-Content-Type-Options | missing | missing | `nosniff` (set in Python) |
| Referrer-Policy | missing (browser default `strict-origin-when-cross-origin` applies) | missing | missing |
| Permissions-Policy | missing | missing | missing |
| Cross-Origin-Opener-Policy | missing | missing | missing |

What I could not verify live:
- After about 6 requests, Vercel's firewall began answering my client with `403` and `X-Vercel-Mitigated: challenge` (the "Vercel Security Checkpoint" page). A plain `GET /` was challenged too.
- So I could not read headers live for `/img/...`, `/pairs/...` and a 404 path. Their headers are inferred from `vercel.json`, which gives them only `Cache-Control` (`vercel.json:26-59`).
- I stopped there, within the brief's request budget.
- Side note for Jack: the bot challenge is on. Uptime monitors, link-preview bots and any future CI check that curls the live site will be challenged too. Confirm that this is intended.

### Config

- `vercel.json:15-60`: the `headers` block contains only `Cache-Control` rules: for everything outside `/api/`, `/img/*`, `/status.json`, `/pairs/*` and `/notes/*`. It has no security headers.
- No `<meta http-equiv>` is in the template. That is correct, since a meta tag could not set `frame-ancestors` or XFO anyway.
- There is no frame-busting script and no `window.top` / `frameElement` check (grep of `viewer/template.html` for `window.top|top.location|frameElement|postMessage`: no matches).
- `checks/page_smoke.py` checks the page size only. Nothing checks headers.

### Clicks that a framed Face-Off could be tricked into

| Control | Where | What one hijacked click does | Real impact today |
|---|---|---|---|
| Terms **Agree** bar | `viewer/template.html:4061-4066`, handler `:6137-6141` | Sets `faceoff.tos` and the `faceoff_tos` cookie (SameSite=Lax) | Low. Inside a cross-site frame, modern browsers partition storage (Chrome 115+, Firefox, Safari), and a `SameSite=Lax` cookie is not set from a cross-site frame. So the "agreement" does not carry over to the real site. The risk is legal: a clickwrap obtained through an overlay is weak evidence of consent, which is a reason to block framing. |
| **Beta key** form (`#beta`) | `:6048-6052`, submit `:6056-6061` | Submits whatever is typed. The attacker cannot read the field (cross-origin) | Low. The attacker would need the victim to type their own key into a disguised box (keystroke redirection). Even then the key goes to Face-Off's own API, `/api/edge_api` (`:6020`), not to the attacker. The key the visitor already saved is in first-party storage, which a framed copy cannot see. |
| **Forget this key** | `:6042` | Removes the beta key from storage | Nuisance only, and only in the partitioned frame storage. |
| **Clear follows** | `:5999`, `:6008` | Clears followed events | Nuisance, partitioned storage. |
| Settings: AI key / webhook, **Show**, **Clear everything** (two clicks: "Click again to clear everything") | `:4114-4117`, `:10148-10160` | Show reveals the key only inside the victim's frame: the attacker cannot read cross-origin pixels or DOM. Wipe clears settings | Low. No URL opens the Settings dialog directly (it opens only from buttons, `:9980`, `:10057`), so a framed attack needs several precisely placed clicks. The two-click wipe is the shape DoubleClickjacking targets, but it only deletes the visitor's own local settings. |
| Alert **Test** / browser notification | `:10190`, `:10212`, `:10219-10228` | Sends a test to the visitor's own Discord webhook, or asks for notification permission | Low. Chrome and Firefox block permission prompts from cross-origin iframes, and the webhook test goes to the visitor's own URL. |
| Links out (HLTV, source links) | `:7126`, `:7425`, `:8742`, `:9570` | Open in a new tab with `rel=noopener` | None. |
| Links to Polymarket | none today: Polymarket appears only in text (`:4260`, `:4381`, `:6043`), and the beta list renders names only (`:6041`) | n/a | Planned risk (see Future risk). |

Two things are safe today:
- No action changes server-side state for the visitor: there are no accounts, and the API has no POST that does anything (`edge_api` is GET-only, `api/edge_api.py:68`).
- Storage partitioning isolates a framed copy from the visitor's real beta key and settings.

One thing is not safe:
- The site renders in any frame. That allows brand-abuse wrapping today and leaves every future sensitive button exposed by default.

Does Face-Off itself need to be framed? No. Nothing in the repo embeds the site, and nothing legitimate frames it either: Discord and X previews use metadata, not iframes. So `'none'` is the right value, not `'self'`.

### What the page needs (to check the full header set against)

These are from `out/index.html` (the 2026-10-26 local build) and `viewer/template.html`:

- **Scripts:** two inline `<script>` blocks (`template.html:4023` and `:4466`; the second holds `DATA`, which changes every build) and the same-origin `/_vercel/insights/script.js` (`:4026`). There are no inline `on*=` handlers (0 matches), no `eval` or `new Function`, and no workers.
- **Styles:** inline `<style>` blocks, 60 `style="..."` attributes, and the Google Fonts stylesheet `https://fonts.googleapis.com/css2?family=Saira...` (`:9`).
- **Fonts:** `https://fonts.gstatic.com` (`:8`).
- **Images:** all are same-origin `img/<hash>.<ext>` (`viewer/build_viewer.py:90-110`), plus one `data:image/svg+xml` favicon (`:6`). The page references no external image hosts.
- **fetch() targets:**
  - same-origin: `pairs/`, `notes/`, `sim/`, `ctx/`, `status.json`, `/api/notes_api`, `/api/edge_api`;
  - the visitor's own AI provider: `https://api.anthropic.com`, `https://api.openai.com/v1`, or any base URL the visitor types, including `http://` for a local model (`:9886-9908`, check at `:10176`);
  - the visitor's own Discord webhook (`:10212`);
  - in development only, the `?notesapi=http://127.0.0.1:8787` override (`:7312`).
- **Frames, embeds, objects:** none.
- **Popups:** `window.open(href, "_blank", "noopener")` to HLTV (`:9570`). Nothing relies on `window.opener`.
- **Powerful features used:** Notifications only. Camera, microphone, geolocation, payment, USB, clipboard and fullscreen are not used.

## Fix plan

### Step 1: add the security headers to every response

Add this object to the `headers` array in `vercel.json`. It can sit first or last: no other rule sets these keys. Its `source` is `/(.*)`, so it covers the page, every lazy folder, the 404 page and `/api/*`. On the JSON responses the frame headers are harmless and still worth having, because a JSON body shown in a frame can be clickjacked too.

```json
    {
      "source": "/(.*)",
      "headers": [
        { "key": "Content-Security-Policy", "value": "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'" },
        { "key": "X-Frame-Options", "value": "DENY" },
        { "key": "X-Content-Type-Options", "value": "nosniff" },
        { "key": "Referrer-Policy", "value": "strict-origin-when-cross-origin" },
        { "key": "Permissions-Policy", "value": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), hid=(), bluetooth=(), midi=(), display-capture=(), accelerometer=(), gyroscope=(), magnetometer=(), browsing-topics=()" },
        { "key": "Cross-Origin-Opener-Policy", "value": "same-origin" },
        { "key": "Strict-Transport-Security", "value": "max-age=63072000; includeSubDomains" }
      ]
    },
```

Why each value is safe for this page:

- **`frame-ancestors 'none'` and `X-Frame-Options: DENY`.** This is the actual fix. The site is never legitimately framed, and XFO covers old browsers. Both are needed because they are not in a meta tag.
- **`base-uri 'none'`, `object-src 'none'` and `form-action 'self'`.** These carry no breakage risk:
  - the page uses no `<base>` and no `<object>`/`<embed>`;
  - both forms (`#betaForm` at `:6048`, `#setForm` at `:10173`) call `preventDefault()` and never navigate.

  They are included because the enforced CSP header now exists anyway. They block two script-free injection tricks: a `<base>` tag that rewrites relative URLs, and a form that posts to an attacker.
- **The enforced CSP deliberately stops short of `script-src`, `style-src` and `connect-src`.** A full policy is Step 3, in report-only mode. It belongs to the XSS item, and it needs `'unsafe-inline'` until the build hashes its inline scripts.
- **`nosniff`.** It is already sent by both functions with the same value. Static files gain it as well.
- **`Referrer-Policy`.** This is the browser default, made explicit so a browser change cannot loosen it. Outbound links (HLTV, sources) then receive only `https://faceoffcs.com/`. Hash routes are never sent in a referrer anyway.
- **`Permissions-Policy`.** Every feature listed is unused (see above). Notifications are not governed by Permissions-Policy, so alerts keep working. Leave `fullscreen` and `clipboard-*` out of the list in case a future share or copy button needs them.
- **`COOP: same-origin`.** It cuts the window link between Face-Off and any page that opened it. That limits tab-nabbing and XS-Leaks, and it hampers the "opener-swap" step of DoubleClickjacking. Face-Off opens HLTV with `noopener` and uses no OAuth popups, so nothing breaks. When OAuth popups arrive, switch to `same-origin-allow-popups`.
- **HSTS `includeSubDomains`.** This keeps Vercel's two-year max-age and also covers subdomains. DNS shows only `faceoffcs.com` and `www.faceoffcs.com`, both on Vercel. I could not list every subdomain, so before adding this, confirm no `http://`-only subdomain exists or is planned, for example a mail or status host. Add `preload` and submit the domain to hstspreload.org only after that check: preload is hard to undo.
- **Not added, on purpose:**
  - `Cross-Origin-Embedder-Policy`: it would break Google Fonts unless CORP and CORS are tuned, and the page does not need cross-origin isolation;
  - `Cross-Origin-Resource-Policy`: not needed; static files already send Vercel's default `Access-Control-Allow-Origin: *`;
  - `X-XSS-Protection`: deprecated.

Where function headers and `vercel.json` headers set the same key (only `X-Content-Type-Options`, same value), the result is identical either way. Vercel's docs say `vercel.json` headers apply to function routes too. I did not verify which one wins on a clash, so check it after deploy.

**Verify:**
1. After deploy, open faceoffcs.com in a browser and check the Network tab. Look at the response headers for `/`, one `img/...` file, one `pairs/...` file, `status.json` and `/api/edge_api`. All seven headers should be there. Use the browser, not curl: Vercel's bot challenge answers scripted clients with a 403.
2. Save a scratch file `frame-test.html` containing `<iframe src="https://faceoffcs.com/" width=800 height=600></iframe>` and open it in Chrome. The frame should stay blank, and the console should say *"Refused to frame 'https://faceoffcs.com/' because an ancestor violates the following Content Security Policy directive: "frame-ancestors 'none'"."* Delete the file afterwards.
3. Click through the real site to confirm nothing broke:
   - Saira font loads;
   - logos and maps show;
   - a matchup opens (pairs fetch);
   - notes load;
   - the beta page answers;
   - Settings saves;
   - an alert test reaches Discord;
   - Vercel Analytics events still post.
4. Run `python -m unittest discover -s tests`. Run `python viewer/build_bundle.py viewer/data-bundle.json && python viewer/build_viewer.py out/index.html` too, although this change does not touch the page.
5. Add one `ARCHITECTURE.md` change-log line, e.g. `- **2026-10-xx**: vercel.json: security headers on every response (no framing: CSP frame-ancestors 'none' + X-Frame-Options DENY; nosniff, Referrer-Policy, Permissions-Policy, COOP, HSTS includeSubDomains).` No Privacy Policy change is needed: no new data, storage or third party. The Terms' existing "no framing" clause (`template.html:4245`) is now enforced. That does not change what the Terms say.

### Step 2: add a guardrail so the headers cannot quietly disappear

Put a small assertion in `checks/page_smoke.py`. It already runs in the Vercel build, CI and pre-push, so no new module or suite test is needed. The assertion reads `vercel.json` and fails if:
- no `source: "/(.*)"` rule carries `X-Frame-Options: DENY`, or
- no `Content-Security-Policy` contains `frame-ancestors 'none'`.

It should check by key, not by the whole value string, so the other directives can evolve.

**Verify:** delete the XFO line locally, run `python checks/page_smoke.py out/index.html` and expect a failure, then restore the line.

A live post-deploy curl check would be stronger, but Vercel's firewall challenges scripted clients. If wanted, it needs a firewall bypass rule for that one check. Otherwise leave it as the manual DevTools check in Step 1.

### Step 3 (belongs with the XSS item; listed here because it is the same header): a full CSP, report-only first

Ship this alongside Step 1 as `Content-Security-Policy-Report-Only`. Watch the browser console for a week, then fold it into the enforced header:

```json
        { "key": "Content-Security-Policy-Report-Only", "value": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self' https: http://localhost:* http://127.0.0.1:*; frame-src 'none'; worker-src 'none'; media-src 'none'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'" }
```

Why each part is there:
- **`connect-src` is wide** (`https:` plus localhost) because Settings lets the visitor point the chat at any AI base URL, including a local `http://` model (`template.html:10176`). If the chat is narrowed to Face-Off's own server-side proxy, as the chatbot plan intends, tighten it to `'self'`.
- **`'unsafe-inline'` in `script-src`** is needed while the main script, with `DATA` inline, changes every build. Removing it later means one of two things:
  - `build_viewer.py` emits the script's SHA-256, and the build writes the header (Vercel Build Output API `config.json`);
  - the inline data moves into a JSON `<script type="application/json">` block and the code moves to a hashed same-origin file.
- **The Vercel Toolbar:** if Jack uses it on production, add `https://vercel.live` to `script-src`, `connect-src` and `frame-src`. Otherwise the toolbar alone is blocked, which is harmless.

**Verify:** the console shows no `[Report Only]` violations while you click through every view and the chat.

## Future risk

- **Accounts or sign-in** (planned):
  - every account page and action must sit behind the Step 1 headers;
  - session cookies must be `HttpOnly; Secure; SameSite=Lax` (or `Strict`), so a framed or cross-site request carries no session (OWASP's defence in depth);
  - actions that cannot be undone need server-side re-confirmation: delete account, change email, revoke sessions;
  - an "Authorize" or OAuth consent step must resist DoubleClickjacking: keep the button disabled until a real `pointermove` or keypress happens on that page, and require a fresh click after the page gains focus;
  - when OAuth uses popups, set COOP to `same-origin-allow-popups`.
- **Paid tier or payments.** Do not frame a checkout of your own. Use the payment provider's hosted page or its official iframe:
  - Face-Off frames the provider, not the other way round, so add its origin to `frame-src`;
  - the provider's own page carries its own `frame-ancestors`;
  - set `payment=(self "https://<provider>")` in Permissions-Policy if the Payment Request API is used.
- **Live Edge** (Polymarket gaps):
  - links out to Polymarket must open in a new tab with `rel="noopener noreferrer"`;
  - the gap view must never become a one-click "trade" or "connect wallet" control inside Face-Off;
  - any such control must be on a page that cannot be framed and must re-confirm on the server;
  - keep the wording rule ("gaps in markets, do your own research").
- **Chatbot:**
  - a server-side chat endpoint that spends money per message must not act on a framed click alone;
  - it needs the beta or account token in an `Authorization` header (as `edge_api` does), not a cookie, so a framed or cross-site page cannot spend it;
  - keep the $5/month cap on the server.
- **Embeds for partners.** If Face-Off ever offers an embeddable widget (match card, win-chance badge), serve it from its own path, e.g. `/embed/*`:
  - give that path a separate rule with `frame-ancestors https:` or a named allow-list, and `X-Frame-Options` removed;
  - keep it read-only, with no buttons that act;
  - never loosen the main page's rule.

## Sources

- OWASP Clickjacking Defense Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Clickjacking_Defense_Cheat_Sheet.html
- OWASP: Clickjacking: https://owasp.org/www-community/attacks/Clickjacking
- MDN, CSP `frame-ancestors`: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Content-Security-Policy/frame-ancestors
- MDN, `X-Frame-Options`: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/X-Frame-Options
- MDN, `Cross-Origin-Opener-Policy`: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Cross-Origin-Opener-Policy
- MDN, `Permissions-Policy`: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Permissions-Policy
- Vercel, vercel.json `headers`: https://vercel.com/docs/project-configuration/vercel-json#headers
- Vercel, security headers guide: https://vercel.com/docs/headers/security-headers
- Chrome storage partitioning: https://developers.google.com/privacy-sandbox/cookies/storage-partitioning
- Paulos Yibelo, DoubleClickjacking (Dec 2024): https://paulosyibelo.com/2024/12
- BleepingComputer on DoubleClickjacking: https://www.bleepingcomputer.com/news/security/new-doubleclickjacking-attack-exploits-double-clicks-to-hijack-accounts/
- The Hacker News on DoubleClickjacking: https://thehackernews.com/2025/01/new-doubleclickjacking-exploit-bypasses.html
- Hansen and Grossman, original clickjacking disclosure (2008): https://www.grc.com/sn/sn-168.htm (Security Now coverage), https://en.wikipedia.org/wiki/Clickjacking
- HSTS preload requirements: https://hstspreload.org/

## Resolution (2026-10-28)

### What was done

- **Step 1 (headers): already covered by item 7.** `vercel.json` has had the `"/(.*)"` rule since item 7: CSP `frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'`, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` and `COOP: same-origin`. Nothing to redo.
- **HSTS `includeSubDomains`: added** to the same rule (`Strict-Transport-Security: max-age=63072000; includeSubDomains`, Vercel's own two-year max-age kept). It is live after the next push.
- **`preload`: deliberately not added.** See "HSTS decision" below.
- **Step 2 (guardrail): rule 7 in `checks/header_trust.py`**, not `page_smoke.py` as first planned: header_trust already reads repo config, runs first in the Vercel build (`scripts/vercel-build.sh`), in `ci.yml` and in the pre-push hook, so no new step. `frame_violations()` fails the build when:
  - no unconditional rule (`source` exactly `"/(.*)"`, no `has` / `missing`) carries `X-Frame-Options: DENY`, a `Content-Security-Policy` with a `frame-ancestors 'none'` directive, and `X-Content-Type-Options: nosniff`;
  - any other rule sets one of those three keys to a weaker value (in Vercel a later matching rule wins, so e.g. `/embed/(.*)` with `SAMEORIGIN` would quietly undo the catch-all);
  - `vercel.json` is missing or unreadable.
  It checks by directive, not by the whole CSP string, so the other directives can change freely. A future partner `/embed/*` path (Future risk) must be a deliberate edit to this rule.
- **Step 3 (full CSP)**: not part of this item. The page already carries an enforced CSP `<meta>` with hashed inline scripts, checked by `checks/page_smoke.py` (an earlier item).

### Verified (2026-10-28, safe GET requests, 11 in all)

Every response tested carries all six headers from item 7 with the values in `vercel.json`, and Vercel's `Strict-Transport-Security: max-age=63072000` (no `includeSubDomains` yet: that comes with the push):

| Path | Status | Cache-Control (from its own rule) |
|---|---|---|
| `/` | 200 | `public, max-age=0, must-revalidate` |
| `/img/d5f1ee1ce85a2f66.woff2` | 200 | `public, max-age=31536000, immutable` |
| `/pairs/ad6551b00dc2/9z-team.json` | 200 | `public, max-age=31536000, immutable` |
| `/status.json` | 200 | `no-store` |
| `/api/notes_api` (no query) | 400 | `public, max-age=60` |
| `/api/edge_api` (no key) | 401 | `private, no-store` |
| `/this-path-does-not-exist-18` | 404 | `public, max-age=0, must-revalidate` |

So `vercel.json` headers do reach the Python functions and the 404 page, and on the `nosniff` clash (functions set it too) the single value is `nosniff`. No bot challenge (`X-Vercel-Mitigated`) this time.

**Real browser:** a throwaway page on `http://127.0.0.1` with `<iframe src="https://faceoffcs.com/">`, loaded in Playwright (Chrome). The frame was blocked: it showed Chrome's error page (`chrome-error://chromewebdata/`) and the console said *"Framing 'https://faceoffcs.com/' violates the following Content Security Policy directive: "frame-ancestors 'none'". The request has been blocked."* The page and screenshot were deleted afterwards.

**Guardrail:** run against scratch copies of `vercel.json`. Unchanged: OK. Each of these failed with a `docs/security/18` message:
- XFO removed; CSP removed; nosniff removed;
- XFO set to `SAMEORIGIN`; CSP set to `frame-ancestors 'self'`;
- the catch-all given a `has` condition, or narrowed to `"/"`;
- a later `/embed/(.*)` rule setting `SAMEORIGIN`;
- the `headers` block removed, or `vercel.json` missing.

On the real repo, `python checks/header_trust.py` says OK. `python -m unittest discover -s tests`: 180 tests, OK (6 skipped).

### HSTS decision

- **`includeSubDomains`: safe, added.** DNS (Cloudflare 1.1.1.1, 2026-10-28) shows only the apex and `www`, both on Vercel, both serving HTTPS. Mail is MX to Porkbun forwarding (`fwd1/fwd2.porkbun.com`), which does not use HTTP on a `faceoffcs.com` name. `mail`, `status`, `api`, `app`, `blog`, `dev`, `staging`, `cdn`, `admin`, `docs` and a random name do not resolve (no wildcard). `http://faceoffcs.com/` and `http://www.faceoffcs.com/` both 308 to https. Any future subdomain on Vercel gets a certificate automatically. The one rule it adds: **never point a subdomain at an http-only host** (e.g. a third-party status page or Porkbun URL forwarding without TLS); browsers that saw the header would refuse it for two years.
- **`preload`: not recommended now.** It is close to irreversible (removal from browser lists takes months), it binds every future subdomain to HTTPS in every browser, and the gain is small: only a visitor's very first visit, typed as `http://`, is exposed, and that already 308s to HTTPS. Revisit when accounts or payments ship (docs/security/README.md "Before the user system ships"). If chosen then: add `; preload` to the header, push, check the header live on the apex, then submit at hstspreload.org.

### Note for Jack

- `https://www.faceoffcs.com/` answered `200` (not the item 13 redirect) while `https://www.faceoffcs.com/status.json` answered `308` to the apex. The redirect is live; `/` on `www` looks like an old edge-cached response. It should clear on the next deploy. If `www/` still answers 200 afterwards, purge the Vercel cache for the project.
- No other action. Push as usual: `includeSubDomains` goes live with the deploy, and the guardrail runs from then on.
