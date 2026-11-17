# 20. User enumeration

**Verdict:** Not exposed (but must stay that way). The beta gate answers malformed, unknown, revoked and wrong-scheme keys identically, and nothing reveals a label or config. One small related gap: `api/notes_api.py` has one input that crashes the function, which means its error handling is not airtight (details below). **Severity if exploited:** Low today. There are no accounts or emails to enumerate, and a beta key is a 256-bit secret, not an identifier. It becomes High once accounts exist, because an enumerated list of a betting-adjacent site's users is useful for phishing and credential stuffing.

## In plain English

"User enumeration" means an attacker learns *who is a member* by watching how the site answers. Say the login page answers "wrong password" for a real email and "no such account" for a fake one. Then anyone can feed it a list of a million emails and get back the ones that have an account. Small differences give it away too: a different status code, a longer reply, or a reply that comes back a few milliseconds slower. With that list, the attacker can:
- send targeted phishing ("your Face-Off Live Edge payment failed...");
- try leaked passwords against only the real accounts (credential stuffing);
- in Face-Off's case, learn which people are Polymarket-adjacent bettors, which is sensitive in itself.

A close cousin: error messages that leak internals, such as file paths, software versions, stack traces or config names. They tell an attacker how the system is built.

Face-Off has no accounts, emails or sign-ups today. The only "membership" is the beta key, so the questions for today are:
- can someone tell a revoked key from a never-issued key?
- does any reply reveal a tester's label?
- do error replies leak internals?

## How the attack works

- **Response discrepancy (CWE-204).** Different message text, status code, redirect or body length for "exists" and "doesn't exist". The classic places are login, password reset ("we sent you a link" vs "no such email"), sign-up ("email already registered"), and invite or redeem endpoints. The OWASP Authentication Cheat Sheet asks for one generic answer in every case:
  - login: "Login failed; Invalid user ID or password";
  - password reset: "If that email address is in our database, we will send you an email";
  - sign-up: "A link to activate your account has been emailed".

  It also notes that status codes alone (200 vs 403) can leak the answer.
- **Timing discrepancy (CWE-208).** A real user gets a slow password-hash check. An unknown user returns at once. Over many requests the gap of tens of milliseconds is easy to measure. OWASP's fix is to run the same work on both paths, e.g. hash against a dummy hash when the user does not exist.
- **Lookup APIs.** In December 2021 an attacker used a Twitter API bug that returned the account ID for any email or phone number submitted (HackerOne report #1439026, "Discoverability by phone number/email restriction bypass"). The resulting 5.4 million records were sold in July 2022 and later leaked for free.
- **Verbose errors (CWE-209).** Stack traces and framework debug pages reveal file paths, library versions and sometimes config values.

## Does it apply to Face-Off?

### Beta gate: `api/_beta.py` + `api/edge_api.py`

**Every 401 is identical.**
- `edge_api.py:33-35` returns the same constant `DENIED` (`edge_api.py:28`) for any failed check: `{"ok":false,"error":{"code":"BETA_ONLY","message":"This endpoint is for beta testers only."}}`.
- Every 401 also carries the same `WWW-Authenticate: Bearer realm="faceoff-beta"` (`:52-53`) and the same no-store, CORS and nosniff headers (`:45-58`).
- `_beta.check` returns only the label or `None` (`_beta.py:72-81`). The reason for a failure is never passed out, so it cannot reach the response.

**Verified locally** with a throwaway script and a fake 19-entry allowlist (fake keys only, no real ones):
- I called `edge_api.answer()` with no header, `Bearer abc`, the `Basic` scheme, a well-formed never-issued key, and a "revoked" key (minted, then left out of the list).
- All five returned `401` with byte-identical bodies.
- Only a valid key got `200 {"ok":true,"edges":[],"status":"no market data yet"}`.

The 200 vs 401 split is inherent, and fine. A beta key is the secret itself (`secrets.token_urlsafe(32)`, `_beta.py:86`, 256 bits), not a username. "Enumerating" keys therefore means guessing a 256-bit secret, which is infeasible.

**Revoked = unknown.** Revoking removes the entry from `FACEOFF_BETA_KEYS` (docstring `_beta.py:28`). After that, a revoked key takes exactly the same path as one that was never issued, and nothing in the system remembers that it once existed.

**Labels never leave the server.**
- The label is returned to `edge_api.answer`, which only tests it for `None` (`edge_api.py:33`). It is not in the 200 body.
- Malformed allowlist entries (`_beta.py:59-60`) are surfaced only by the local CLI `list` command (`:101-104`), never by the endpoint.
- The `#beta` page tells the user only "That key was not accepted." (`viewer/template.html:6045`). It then removes the stored key (`:6024-6026`).

**Timing.** I measured 20,000 `_beta.check()` calls per case, interleaved in random order on the same machine:

| case | median |
|---|---|
| no header / `Bearer abc` / `Basic` scheme | 37.6 to 37.7 µs |
| well-formed unknown / revoked / valid | 42.0 µs (identical) |

- Unknown, revoked and valid keys cannot be told apart by timing. Every entry is compared with `hmac.compare_digest` and there is no early exit (`_beta.py:77-80`).
- A malformed key comes back about 4 µs sooner, because `_beta.py:75` returns before hashing. That only tells an attacker "your string is not shaped like a key". The key format is not secret, and 4 µs is far below the jitter of a network round trip through Vercel's edge.
- An empty allowlist also returns early (`:75`). That could reveal "the gate admits nobody" from a few µs of timing. It is harmless, and not measurable remotely.

**Not covered: brute-force throttling.** There is no rate limit on the edge endpoint (docs/live-edge/a-beta-gating.md:69 defers it to the engine, Sub-prompt D). With 256-bit keys this is not an enumeration risk. It is item 9 or 10 territory (rate limiting / DoS).

### `api/notes_api.py` error bodies

Every expected failure is the structured contract `{"tool","tool_version","note_schema","ok":false,"error":{code,message,...}}` (`notes_api.py:157-159`, `insights/notes.py:556-557`). I ran 13 odd queries locally. What the error bodies can contain:
- **Input echoed back** (`team`, `value`, `field`), e.g. `"No team named '<script>' in the bundle."` (`insights/notes.py:520`). The body is JSON with `Content-Type: application/json` and `nosniff` (`notes_api.py:168,172`), so this is not an XSS vector.
- **`close_matches`** of team names (`insights/notes.py:518-521`). The team list is public on the page, so nothing new leaks.
- **`STALE_VERSION`** returns `current` = the deployed snapshot's `inputs_version` (`notes_api.py:97-98`). This is public too: the page itself carries it.
- **`tool_version` ("1.1.0") and `note_schema`.** These are the notes engine's own contract version, not a server, library or Python version. Low value to an attacker.
- **`BAD_SCHEMA` / `MISSING_FIELDS`** (`insights/notes.py:167-173`) return the found and supported schema dicts and the missing field names. They fire only on a broken deploy. Internal-ish but harmless.
- **No file paths.** `UNAVAILABLE` says only "The notes snapshot could not be loaded." (`notes_api.py:94`). The path-bearing message at `insights/notes.py:642` is CLI-only.

**Gap found: one input crashes the function instead of returning the contract.**
- `notes_api.py:135-137` checks `lim.isdigit()` and then calls `int(lim)`. Python's `isdigit()` is True for Unicode digits such as `²` (superscript two), but `int("²")` raises `ValueError`.
- `_answer` catches only `NT.NotesError` (`:157`), so the exception escapes.
- Reproduced locally: `GET /api/notes_api?a=Vitality&b=MOUZ&limit=%C2%B2`. Result: `ValueError: invalid literal for int() with base 10`; curl got an empty reply (exit 52); the full traceback with local paths went to the server's stderr.

What a visitor sees on Vercel:
- Vercel documents that a crashed function returns its generic 500 `FUNCTION_INVOCATION_FAILED` page (code and request ID only), with the traceback going to the Logs tab, not to the client.
- So this most likely leaks no internals today. It is a correctness gap: the "every failure is the structured error contract, never an exception" promise (`notes_api.py:115`) is not quite true. It also means any future unexpected exception depends on Vercel to hide the traceback.
- I could **not** confirm this live (see next section).

### Live checks (faceoffcs.com)

All of my requests got `HTTP/1.1 403 Forbidden` with `X-Vercel-Mitigated: challenge` and the "Vercel Security Checkpoint" HTML page. That includes `/` and both `/api/*` endpoints, with or without a browser User-Agent. Vercel's bot challenge is blocking all non-browser clients, so I could not compare 401 bodies, headers or timing on the live deployment.

The local results above come from the same code that is deployed. Side effect worth knowing: the challenge itself makes large-scale automated enumeration against the site much harder.

### Other places that could reveal internal state

- `public/index.html`, `public/status.json` and `viewer/notes-inputs.json` contain no Windows paths, `/home/runner`, `Traceback`, `DATABASE_URL` or `FACEOFF_BETA` strings (grep).
- `status.json` exposes `data_hash`, `data_through`, `generated_at` and recent results. All of this is public by design.
- The browser chat (`viewer/template.html:9860-9866`) calls the visitor's own AI provider with the visitor's own key. Its error text comes from that provider and reaches only that visitor. There is no Face-Off server to enumerate.
- `edge_api` POST returns 405 before any auth check (`edge_api.py:73-74`). It reveals nothing about keys.
- The repo is private (`gh repo view` → `PRIVATE`), so the code that would explain the key format and the codes is not public.

## Fix plan

1. **Close the crash in `api/notes_api.py:135`.** Replace `if not lim.isdigit():` with an ASCII-only test, e.g. `if not (lim.isascii() and lim.isdigit()):`, or a module regex `_LIM = re.compile(r"^[0-9]{1,2}$")`.
   - *Verify:* a scratch script calling `notes_api.answer("a=Vitality&b=MOUZ&limit=%C2%B2")` returns `400` with `"code":"BAD_REQUEST","field":"limit"`.
2. **Make the "never an exception" promise true.** After the `except NT.NotesError` branch in `_answer` (`notes_api.py:157-159`), add an `except Exception:` branch that:
   - writes `traceback.print_exc()` to stderr (Vercel logs);
   - returns `503, NT._fail(NT.NotesError("UNAVAILABLE", "The notes service had an error; try again shortly.")), CACHE_NONE`. No exception text or type goes in the body.

   Do the same in `edge_api.handler.do_GET`, so that a future Sub-prompt B to F bug answers with a generic JSON 500/503, not a crash.
   - *Verify:* in scratch, monkeypatch `NT.get_notes` to raise `RuntimeError("C:\\secret\\path")` and confirm the body holds only the generic message and no path. Rebuild, then run `python -m unittest discover -s tests`.
3. **Optional hardening in `api/_beta.py:72-81`.** Always compute `_digest(key)` (or the digest of a fixed dummy) before the `KEY.match` / empty-allowlist return, so all failure paths do the same work. This removes the ~4 µs malformed-key fast path. It is not exploitable today, so this is low priority; it is cheap and makes "every rejection looks the same" literally true.
   - *Verify:* rerun the interleaved timing script; all failure medians should match.
4. **Optional trim.** For the 503 codes (`BAD_SCHEMA`, `MISSING_FIELDS`), have `notes_api` return only the code and message, with no `found`/`supported`/`fields`, and log the details instead. Low value; only do it alongside step 2.
5. **Guardrail (only if Jack wants a check; CLAUDE.md says no new tests by default).** A `checks/api_errors.py` that runs `notes_api.answer` and `edge_api.answer` over a fixed list of hostile inputs: Unicode digits, empty, oversize, bad scheme, malformed key, unknown key. It would assert that:
   - every result is a `(status, dict)` and nothing raises;
   - no body contains `\\`, `/home`, `Traceback` or `File "`;
   - all `edge_api` rejections are byte-identical.

   Wire it into the pre-push/CI step next to `checks/page_smoke.py`.

## Future risk

Planned features that open this up, and what they must do from day one:

- **Accounts (paid tier, Live Edge membership).**
  - Login: one message for every failure ("Email or password is incorrect"), the same status code, and the same body length.
  - Unknown users: verify against a dummy hash with the same KDF and cost, so timing matches.
  - Locked or disabled accounts answer exactly like a wrong password.
  - Rate-limit per IP and per account.
  - If Neon Auth / Better Auth is used, check its defaults for these behaviours rather than assuming them.
- **Sign-up.** Always answer "Check your inbox to finish signing up". If the email already exists, send that inbox a "someone tried to register with your address" note instead of saying "already registered" on screen.
- **Password reset / magic link.** Always answer "If that address has an account, we've sent a link". Do the same work and the same delay on both paths: queue the email asynchronously so a real send isn't measurably slower.
- **Beta invite redemption** (if keys become invite links or codes):
  - every invalid, used, expired or revoked code gets one message ("This invite isn't valid");
  - never "already used by alice";
  - never return a label or the issuer to anyone but the holder.
- **Live Edge responses.** The 200 body must never list other testers, labels, counts of testers or allowlist size.
- **Payments (Stripe).** Never expose a "does this email have a subscription" lookup. Customer-portal and webhook endpoints must answer the same for unknown and known customers.
- **Private resources** (per-user saved items, alerts): answer `404` for both "doesn't exist" and "not yours", never `403` vs `404`.
- **Server-side chatbot.**
  - The proxy must not pass provider error bodies through verbatim, since they can include the model name, org ID or quota details of Face-Off's key.
  - Return generic messages and log the details.
  - Never return stack traces.
- **Email alerts / newsletter.** Unsubscribe and "manage preferences" links must use tokens, not `?email=`, and must answer the same for unknown addresses.

## Sources

- OWASP Authentication Cheat Sheet, "Authentication and Error Messages": https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
- OWASP Forgot Password Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html
- OWASP WSTG-IDNT-04, Testing for Account Enumeration and Guessable User Account: https://owasp.org/www-project-web-security-testing-guide/latest/4-Web_Application_Security_Testing/03-Identity_Management_Testing/04-Testing_for_Account_Enumeration_and_Guessable_User_Account
- OWASP Error Handling Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Error_Handling_Cheat_Sheet.html
- CWE-204 Observable Response Discrepancy: https://cwe.mitre.org/data/definitions/204.html
- CWE-208 Observable Timing Discrepancy: https://cwe.mitre.org/data/definitions/208.html
- CWE-209 Generation of Error Message Containing Sensitive Information: https://cwe.mitre.org/data/definitions/209.html
- Twitter 5.4M-account enumeration bug (HackerOne #1439026): https://hackerone.com/reports/1439026 ; https://news.trendmicro.com/2022/11/30/twitter-data-leak-vulnerability-2022/ ; https://www.techspot.com/news/95558-twitter-shut-down-major-security-flaw-but-not.html
- Vercel, FUNCTION_INVOCATION_FAILED: https://vercel.com/docs/errors/FUNCTION_INVOCATION_FAILED
- Python `str.isdigit` vs `int()` (Unicode digits): https://docs.python.org/3/library/stdtypes.html#str.isdigit

## Resolution (2026-10-28)

**Done**
- `api/notes_api.py`
  - `limit` now accepts ASCII digits only: `lim.isascii() and lim.isdigit()`. `limit=%C2%B2` gets `400 BAD_REQUEST` with `field: "limit"`, the same answer as every other bad `limit`, with the same short cache.
  - `_answer` has a catch-all `except Exception` after the `NotesError` branch. It calls `_internal_error()`, which writes the traceback to stderr (Vercel's logs) and returns `503 UNAVAILABLE` "The notes service had an error; try again shortly." in the usual contract with `no-store` on both the browser and the CDN header. The body carries no exception type, message or path.
  - `handler.do_GET` wraps `answer()` in the same catch-all, so an error in the request parsing around it also gets the generic answer.
  - The unknown-parameter check from item 8 (`PARAMS`) is unchanged.
- `api/edge_api.py`: `handler.do_GET` catches any exception from `answer()`, logs the traceback to stderr and sends `503 {"ok":false,"error":{"code":"UNAVAILABLE",...}}` with the usual `private, no-store`, nosniff, CORS and Vary headers. A caller without a key still gets the 401 first, because `_beta.check` runs before any data work, so the 503 never tells an outsider anything.
- `api/_beta.py`: `check` no longer returns early.
  - A missing or malformed key is replaced by a 43-character dummy. That dummy is hashed and compared against every entry, exactly like a well-formed key.
  - The result is forced to `None` unless the real key was well formed, so the outcome is unchanged: only a listed, well-formed key is admitted.
  - An empty allowlist still loops over nothing. Nothing can be learned from that remotely, as the report explains.

**Verified** (throwaway script, fake keys only, 19-entry fake allowlist, then deleted)
- `notes_api.answer("a=Vitality&b=MOUZ&limit=%C2%B2")` returned `400 {"code":"BAD_REQUEST","message":"limit must be an integer from 1 to 24.","field":"limit"}`. `limit=5` still returned 200.
- I patched `NT.get_notes` to raise `RuntimeError("C:\secret\path")`. The result was `503`, the generic `UNAVAILABLE` body, `('no-store','no-store')`, nothing of the path in the body, and the traceback on stderr. A forced error in either handler's `do_GET` gave the generic 503 JSON: `private, no-store` from edge_api and `no-store` / `no-store` from notes_api.
- `edge_api` with no header, `Bearer abc`, `Basic <key>`, an unknown well-formed key and a revoked key returned the same status, headers and body in all five cases (`401`, `WWW-Authenticate: Bearer realm="faceoff-beta"`, the same 93-byte body). A valid key still returned 200.
- Timing: I ran 20,000 `_beta.check()` calls per case, interleaved in random order. The medians were 22.4 µs for none, short and Basic, and 22.5 µs for unknown, revoked and valid. Before the fix the gap was about 4 µs; it is now within noise.
- `checks/header_trust.py`: OK. `tests.test_notes_api`: OK. Full suite: 180 tests OK (6 skipped).

**Deliberately not done**
- Fix-plan step 4: trimming `found`/`supported`/`fields` from `BAD_SCHEMA` / `MISSING_FIELDS`. These fire only on a broken deploy and reveal nothing that matters. It was optional and outside the files for this item.
- Step 5: a `checks/api_errors.py` guardrail. This would be a new check, and CLAUDE.md asks for none unless Jack wants one. It would also need a new step to run it, unless it is folded into an existing check.
- Rate limiting: covered by the rate-limiting / DoS item, not this one.

**For Jack**: after the push, check live with the commands in the hand-off. If Vercel's bot challenge answers 403 to curl, as it did during the audit, run them from a browser session or allow them through the challenge.
