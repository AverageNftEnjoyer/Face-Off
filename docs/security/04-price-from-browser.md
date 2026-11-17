# 04. Price from the browser (trusting client-sent values; client-side-only gating)

**Verdict:** Not exposed (but must stay that way). Today no endpoint takes a price, plan, role,
quantity, user id or "is_beta" from the browser, and the one gated feature (Live Edge) is checked
on the server and kept out of the page. The risk becomes real with the paid tier, accounts and the
server-side chatbot. **Severity if exploited:** High once money or paid content exists: free paid
access, payments at a price the attacker chose, or someone else running up the LLM bill. Today
it is Low, because there is nothing to steal.

## In plain English

The browser belongs to the visitor, not to you. Anything the page sends to your server (a price,
"I'm on the Pro plan", "I'm a beta tester", "user id 42", "give me 1,000 credits") can be changed
before it leaves their machine. A browser extension, the developer tools or a plain `curl` command
all do it, and it takes about ten seconds. Hiding a button in JavaScript works the same way. If the
data behind the button is already in the page, anyone who opens the page source can read it.

The rule is that the server decides. It looks up the price, works out who the person is from
something they cannot forge, and checks what they are allowed to see on every request. It only
sends gated data to people who pass that check.

## How the attack works

1. **Tampered parameters.** The client sends `{"item":"pro","price":999}`. The attacker edits it to
   `"price":1` (or `quantity:-1`, `plan:"pro"`, `role:"admin"`, `user_id:<someone else>`) and the
   server uses the value as sent. This is CWE-602 (client-side enforcement of server-side security)
   and CWE-472 (external control of an assumed-immutable parameter). When the value is an object
   field, OWASP calls it mass assignment, or API3:2023 Broken Object Property Level Authorization.
   When it is someone else's id, it is API1:2023 BOLA.
   - Real cases: CVE-2024-6010 (WordPress Cost Calculator Builder PRO: the order price field was
     taken from the client, so unauthenticated users set their own price). CVE-2024-30516 (Booking
     Package: insufficient server-side validation of pricing data). Bug-bounty write-ups of the same
     bug on course and shop checkouts, where `amount=300` was edited to `30` and a real receipt
     came back (links below).
2. **Fake success.** The site unlocks a purchase when the browser lands on `/success?session=...`,
   or when the client reports "payment ok". The attacker opens the success URL without paying. Stripe
   says fulfilment must come from a verified webhook (or a server-side retrieval of the session),
   never from the redirect.
3. **Unverified webhooks.** The webhook endpoint accepts any POST that looks like
   `checkout.session.completed`. Anyone can send one and give themselves a plan. Stripe signs every
   event (`Stripe-Signature`: HMAC-SHA256 of `timestamp.raw_body` with the endpoint secret). The
   server must check that signature over the **raw** body with a timestamp tolerance, and process
   each event id only once.
4. **Client-side-only gating.** The paid or beta data is in the page or in a public JSON file, and
   JavaScript only decides whether to show it. "View source", or fetching the lazy file directly,
   gets around the gate. OWASP lists this under API5:2023 (broken function-level authorization) and
   API6:2023 (unrestricted access to sensitive business flows).
5. **Client-chosen cost.** The client picks the expensive option (an Opus-class LLM model, a huge
   `limit`, 100 tool calls), and the server pays for whatever it is asked for.

## Does it apply to Face-Off?

### The API functions and everything they accept

There are three files in `api/`. Only two are served: the leading underscore in `_beta.py` keeps
Vercel from routing to it (`api/_beta.py:3-5`).

**`api/edge_api.py` (beta only).** It accepts **no** query or body parameters at all.
- `answer(headers)` reads only the request headers and passes them to `_beta.check`
  (`api/edge_api.py:31-35`). The query string is never parsed. POST returns 405
  (`api/edge_api.py:73-74`).
- `_beta.check` takes the key from `Authorization: Bearer` only (`api/_beta.py:62-65`). It checks the
  key's shape (`KEY` regex, 43 url-safe chars, `api/_beta.py:39,73`), hashes it with SHA-256 and
  compares the hash in constant time against **every** entry of the server-side env var
  `FACEOFF_BETA_KEYS` (`api/_beta.py:75-80`). With no allowlist it admits nobody
  (`api/_beta.py:73`). The client never says "I am beta": the server works it out from a 256-bit
  secret (`secrets.token_urlsafe(32)`, `api/_beta.py:87`).
- Response: `private, no-store`, `Vercel-CDN-Cache-Control: no-store`, `Vary: Origin,
  Authorization` (`api/edge_api.py:47-53`). A CDN therefore cannot hand one tester's answer to
  someone else.
- The `Access-Control-Allow-Origin: https://faceoffcs.com` header (`api/edge_api.py:27,42`) is a
  browser read-permission, **not** access control. A non-browser client can still call the endpoint.
  That is fine, because the bearer key is the real gate. The docstring line "only the site's own
  origin may call it from a browser" (`api/edge_api.py:12`) is accurate as worded. Nobody should
  ever treat Origin as an auth check.

Local check (a throwaway script in scratch, since deleted). I minted a key, set the allowlist and
called `edge_api.answer()`:

| Request headers | Status |
|---|---|
| none | 401 |
| `X-Beta: 1`, `Cookie: faceoff.beta=1` (client claims to be beta) | 401 |
| `Bearer` + 43 bogus chars | 401 |
| `Basic <valid key>` | 401 |
| `Bearer <the stored SHA-256 hash>` (replaying the allowlist value) | 401 |
| `bearer <valid key>` (lower-case header and scheme) | 200 |
| `Bearer <valid key>` | 200 |
| valid key, `FACEOFF_BETA_KEYS` empty | 401 (fails closed) |

**`api/notes_api.py` (public).** It accepts `v`, `a`, `b`, `team`, `asof`, `day`, `event` and
`limit` (`api/notes_api.py:10-12,120-139`).
- Each parameter is stripped and capped at 80 chars (`MAX_PARAM`, `api/notes_api.py:50,102-110`).
- `v` must be 12 hex (`api/notes_api.py:53,124-125`), so the URL built in `_load_remote`
  (`api/notes_api.py:80`) cannot be steered. Its host comes from Vercel env vars, never from the
  request.
- `asof` and `day` must be `YYYY-MM-DD` (`api/notes_api.py:129-131,138-139`).
- `limit` must be digits (`api/notes_api.py:133-137`), **and** the engine enforces 1 to 24 on its side
  (`insights/notes.py:497-502`). The client cannot ask for an unbounded amount of work.
- Nothing it trusts is sensitive. The snapshot it reads is the same public data the page build
  publishes (`public/notes/inputs-<v>.json`, `api/notes_api.py:20-24`). `asof` only narrows what is
  shown: a future `asof` just gives the latest view (local check: `team=x&asof=2099-01-01` returns
  404 UNKNOWN_TEAM, `a=x&b=y&limit=-1` returns 400, `v=../../etc` returns 400). Nothing about price,
  plan, role or identity is involved.
- `Access-Control-Allow-Origin: *` is correct for public, anonymous data.

**No other server code takes input from visitors.** The only `fetch` calls in the template go to
static files (`pairs/`, `ctx/`, `sim/`, `status.json`, `viewer/template.html:4814,6079,7324,7522,7544`),
the two endpoints above (`viewer/template.html:6020`), and the visitor's own third parties (below).

### Is gated (beta / Live Edge) data in the public page or lazy files?

No.
- The beta view renders only what `/api/edge_api` returns (`viewer/template.html:6011-6066`). The
  code comment "Nothing beta is in this page's data" (`viewer/template.html:6012`) matches the
  build. The page is built from `scripts/vercel-build.sh`, and none of its steps (`build_bundle`,
  `build_viewer`, `context_export`, `sim_build`, `write_status`) reads `edge/`, `market_map`,
  `market_prices` or `edge_alerts`. A grep of those builders for market, polymarket or edge found
  only unrelated words, and `data/` has no market files.
- In the current build (`out/index.html`, 4.2 MB, 2026-10-26) the only "Polymarket" strings are the
  Terms and Privacy text and the beta placeholder sentence. The only `"gap":` key is the calibration
  config (`"fit_end":"2025-10-08","gap":0.1,"min_n":30`), not a market gap. No `edges`, `best_ask`,
  `market_price`, `is_beta`, `plan` or `role` keys appear. The lazy files (`out/ctx`, `out/pairs`,
  `out/notes`, `out/sim`) have no market fields either.
- Market data stays server-side: it lives in Neon tables written by `edge/market_record.py`, and the
  Vercel functions exclude `data/**` and `public/**` (`vercel.json:62-71`).
- The repo, which holds research on model vs Polymarket gaps (`docs/research/lookback-model-vs-polymarket-2026-10-26.md`
  and others), is **private** (`gh repo view`: `"visibility":"PRIVATE"`), and `docs/` is not in the
  output directory (`vercel.json:7`, `outputDirectory: public`).
- The plan already says this in writing: "any +EV display is visible to beta-allowlisted users
  only, enforced server-side, never hidden in the UI alone" (`docs/live-edge/plan.md:27`).

**An honest caveat (product, not code):** the model's probabilities are public in the page, and
Polymarket prices are public on Polymarket. Anyone can work out a pre-match "model minus market"
gap from those two public sources, so the beta gate protects the **comparison display and alerts**,
not the inputs. That is fine for the beta, whose gate is about Terms and who is invited. A **paid
tier** could only sell, behind a server gate, what is *not* derivable from the free page, for
example the in-play model (Sub-prompts I to K), alerts and measured bands. If the paid content ever
becomes "probabilities the free page also shows", the paywall is client-side by construction.

### Client-side checks the server does not repeat

All of these are local preferences, not security gates. That is acceptable **only while they stay
that way**:
- **Terms acceptance bar** (`TOS_VERSION`, `viewer/template.html:6131-6139`): stored in localStorage or
  a cookie, and never sent to or recorded by the server. That is fine for a free anonymous site. It
  is not a consent record for beta testers (Terms 5A requires 18+ and lawful use,
  `viewer/template.html:4221`) or for future paying users.
- **Tier filter** (`faceoff.tiers`, `viewer/template.html:6147-6159`): only a display preference.
  All tiers are deliberately public.
- **Pick'em** (`fo.picks` / `fo.pscore`, scoring at `viewer/template.html:8525`, locking at
  `viewer/template.html:8541`): scored and locked in the browser and never submitted. It is harmless
  now. If it ever becomes a leaderboard or prize, a client-computed score or lock is trivial to forge.
- **Chat and alerts settings** (`viewer/template.html:9622-10220`): this is bring-your-own-key. The
  visitor's own LLM key goes from their browser straight to Anthropic or OpenAI
  (`viewer/template.html:9885-9910`), and Discord alerts go to their own webhook
  (`viewer/template.html:10212`). The client picks the model and provider, but it is the visitor's
  own money, so nothing Face-Off pays for is trusted to the client.
- **Beta key in localStorage** (`faceoff.beta`, `viewer/template.html:6016,6023`): this is the
  credential itself. Storing it is fine for this item. An XSS on the page could read it, which is
  covered by the XSS item.

### Live-site checks

I tried `HEAD /api/edge_api`, `GET` with a bogus bearer, `GET ?key=x&beta=1&is_beta=true` with
`X-Beta: 1`, `GET /api/_beta` and `OPTIONS` with a foreign Origin. All returned
`HTTP/1.1 403 Forbidden` with `X-Vercel-Mitigated: challenge`: Vercel's bot challenge (the "We're
verifying your browser" page). A browser User-Agent and `GET /` got the same result. Seven requests
in total. **I could not reach the functions from a script**, so the table above comes from running
the deployed code locally, not from production. To confirm in production, open
`https://faceoffcs.com/api/edge_api` in a normal browser with no key (expect a 401 JSON body
`BETA_ONLY`), then use `#beta` with a wrong key (expect "That key was not accepted").

### Summary

| Area | Status |
|---|---|
| Prices, plans, roles, quantities, user ids from the client | None exist today |
| Beta identity | Derived server-side from a secret, checked on every request, fails closed |
| Gated data in the page or lazy files | None found in the current build |
| notes_api parameters | Validated and bounded, and none is sensitive |
| Client-only checks | Preferences only. The Terms acceptance is not recorded (matters later) |

## Fix plan

Nothing is exploitable today. The steps are guardrails that keep it so, plus the day-one rules for
the planned features.

1. **Build check: no gated fields in public output.** Add a function to `checks/page_smoke.py`, which
   already runs in Vercel, CI and pre-push. It should fail when `public/index.html` or any file under
   `public/` (pairs, ctx, sim, notes) contains market keys (`best_ask`, `market_price`, `spread`,
   `edges`, `market_map`, `polymarket_` token ids, `edge_alert`) outside the Terms and Privacy text.
   It should also fail when a public builder imports from `edge/` (the same style as the import
   rules in `checks/context_wall.py`).
   *Verify:* inject a fake `"best_ask":0.5` into a copy of the built page and confirm the check exits
   non-zero; the clean build passes.
2. **Keep the beta gate centralised.** Every future Live Edge endpoint (Sub-prompts G and K) must
   start with `if _beta.check(self.headers) is None: return 401`. It must never take an "is_beta",
   label or user parameter, and it must keep `private, no-store` and `Vary: Authorization`.
   *Verify:* for each new endpoint, a scratch script like the table above: no header, client-claimed
   flags and a bogus key give 401, and a valid key gives 200.
3. **Record beta consent server-side when minting a key.** `python api/_beta.py new LABEL` could
   print a reminder, or the owner could keep a dated note that the tester confirmed 18+ and accepted
   Terms version `TOS_VERSION`. The browser bar alone is not evidence.
   *Verify:* the record exists for each label in `_beta.py list`.
4. **Production confirmation (manual, once).** Run the browser check from "Live-site checks" above.
   Record the result in this file.

## Future risk

**Paid tier (Stripe), from day one:**
- **Price on the server.** The browser sends only a plan *name* (`"pro_monthly"`). The server maps
  it to a Stripe **Price ID** from an allowlist in env or config and creates the Checkout Session
  server-side. It never accepts `amount`, `price`, `currency`, `quantity`, `coupon` or `trial_days`
  from the request. Promotion codes are Stripe's (`allow_promotion_codes`), never a client
  discount field.
- **Fulfil from the webhook only.** Grant the plan in `checkout.session.completed` /
  `customer.subscription.*` / `invoice.paid` handlers, never on the success redirect. A success page
  may say "processing" and poll the server for the user's entitlement.
- **Verify every webhook.** Read the **raw** body (Python: `self.rfile.read(int(Content-Length))`
  before any JSON parse). Parse `Stripe-Signature` (`t=`, `v1=`), compute
  `HMAC-SHA256(STRIPE_WEBHOOK_SECRET, f"{t}.{raw}")`, compare each `v1` with `hmac.compare_digest`,
  and reject when `|now - t| > 300 s`. This is stdlib-only, so it fits the repo rule; the official SDK
  does the same. Store processed `event.id`s (a Neon table with a unique key) so a retry or replay
  does nothing. Then re-fetch the object from the Stripe API, or at least check that its
  `price.id` is in the allowlist, before granting. Use separate test and live secrets.
- **Entitlements on the server.** Keep a table `entitlements(user_id, plan, status, current_period_end,
  stripe_customer, stripe_subscription)` written only by the webhook. Every paid endpoint looks it up
  from the authenticated session's user id, never from a `user_id`, `plan` or `is_pro` parameter or
  a client-readable cookie flag. A signed session cookie may cache the plan for a few minutes, but
  the database is the truth, and cancellations or refunds must revoke access.
- **Paid data never ships to the page.** It should be served only by authenticated endpoints with
  `private, no-store`, not as hash-named lazy files under `public/`. Those files are public by URL:
  the `pairs/` pattern is right for free data and wrong for paid data. Only sell what the free page
  does not already contain (see the caveat above).

**Accounts:** the user id comes from the server session only. Every query that touches a user's
data is scoped `WHERE user_id = <session user>`, so an id in the URL or body is never trusted
(BOLA). Profile updates take an explicit allowlist of editable fields, which blocks mass assignment
of `role`, `plan` or `is_beta`. Beta could then move from shared keys to an account flag that only
the owner sets.

**Chatbot (server key, $5/month cap):** the server picks the model and enforces the cap. A
client-sent `model`, `max_tokens`, `tools` or `web_search: true` is ignored or clamped against a
server allowlist. The monthly spend counter lives server-side (in Neon) and is checked before each
call, and the endpoint is rate-limited per IP or user. Otherwise anyone can name the most expensive
model and drain the budget in minutes.

**Live Edge alerts (Sub-prompt K, Telegram):** membership of the channel is the gate, and Jack
controls invites. Nothing about alerts should be a public URL or a client-side toggle over data
the page already holds.

**Pick'em leaderboard or prizes (if ever):** picks are submitted to the server and locked by
**server** time against the match start, and the server scores them from results it holds. The
browser's `locked` flag and its point totals are never trusted.

## Sources

- OWASP API Security Top 10 2023: API1 BOLA, https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/ ; API3 BOPLA, https://owasp.org/API-Security/editions/2023/en/0xa3-broken-object-property-level-authorization/ ; API5 BFLA, https://owasp.org/API-Security/editions/2023/en/0xa5-broken-function-level-authorization/ ; API6, https://owasp.org/API-Security/editions/2023/en/0xa6-unrestricted-access-to-sensitive-business-flows/
- OWASP Mass Assignment Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Mass_Assignment_Cheat_Sheet.html
- OWASP WSTG, Business Logic Testing: https://owasp.org/www-project-web-security-testing-guide/latest/4-Web_Application_Security_Testing/10-Business_Logic_Testing/
- CWE-602, Client-Side Enforcement of Server-Side Security: https://cwe.mitre.org/data/definitions/602.html ; CWE-472: https://cwe.mitre.org/data/definitions/472.html
- CVE-2024-6010 (Cost Calculator Builder PRO, client-controlled price): https://nvd.nist.gov/vuln/detail/CVE-2024-6010
- CVE-2024-30516 (Booking Package, price manipulation): https://wordfence.com/threat-intel/vulnerabilities/id/5b611abb-460c-44d4-9f77-052a208f8d85
- Price-tampering write-ups: https://infosecwriteups.com/parameter-tampering-result-in-product-price-manipulation-356c07a571e5 ; https://hackerdna.com/daily-hack/pay-your-own-price ; https://hackerbadger-dev.pages.dev/writeups/cheesy-does-it-price-tampering ; https://dev.to/oopssec-store/client-side-price-manipulation-pay-whatever-you-want-at-checkout-2g6a
- Stripe: verify webhook signatures, https://docs.stripe.com/webhooks#verify-events and https://docs.stripe.com/webhooks/signature ; fulfil orders from webhooks, https://docs.stripe.com/checkout/fulfillment ; Prices / Checkout, https://docs.stripe.com/payments/checkout
- Webhook verification notes (raw body, idempotency, retries): https://dev.to/whoffagents/stripe-webhook-security-signature-verification-idempotency-and-local-testing-1lk3 ; https://yepcode.io/blog/validate-stripe-webhook-signatures/
