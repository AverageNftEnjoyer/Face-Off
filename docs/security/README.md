# Security

The 20-item audit of 2026-10-27: one research report per item, each with its verdict, the evidence
in the code and on the live site, a fix plan and a **Future risk** section. Items are fixed in list
order; each report says what was done.

**Status: COMPLETE (2026-10-28).** All 20 items are fixed and live; each report ends with its
"Resolution". The guardrails that keep them fixed run in the Vercel build, CI and the pre-push hook
(`checks/header_trust.py`, `checks/public_files.py`, `checks/page_smoke.py`, `checks/secret_scan.py`).
**One part stays open on purpose:** "Before the user system ships" below. It applies when user
accounts / log-in are built, and is the checklist for that work. The owner dashboard steps (the
optional database logins below, docs/security/12-13-owner-steps.md) are settings, not open findings.

**Pass 2 (2026-10-28):** a second hacker list (CORS, SVG uploads, rate limits, missing secrets,
roles, input sizes, photo URLs, invite codes, pagination, debug tokens, IP logs, email checks) was
checked and fixed: [reel-2.md](reel-2.md). Its owner steps: a Vercel Firewall rate-limit rule on
`/api/` and Deployment Protection.

## Before the user system ships (OPEN: applies when accounts are built)

**Flagged by Jack, 2026-10-27:** accounts, log-in, payments and paid content are planned. Nothing
below applies today, because the site has no users. All of it must be designed in **before the
first account exists**, not added after. When account work starts, read every report's
**Future risk** section, starting with the ones marked ★, and turn each into a requirement of the
design.

| Area | Day-one rule | Report |
|---|---|---|
| ★ Sign-up and log-in | Identify users by provider + provider id, never by email alone; unusable until the email is verified; never auto-merge an OAuth log-in into an existing account; end every session on a password, email or log-in-method change | 12 |
| ★ Verification resets the account | When an email is first verified (link, code or a verified OAuth log-in): delete any password set before it, revoke every session, drop every log-in method and pending email change added before it; unverified rows can do nothing (no session, payment, beta or chat quota) and are deleted after 24 h | 12 |
| Account linking and the auth provider | No implicit linking (`disableImplicitLinking`); link only from a signed-in, verified, freshly re-authenticated session; accept an OAuth email only when the provider marks it verified, no "trusted providers" override. Neon Auth: first confirm password sign-up can be off, implicit linking can be off, and the deployed Better Auth has the CVE-2026-53516 / CVE-2026-67327 fixes; decide the EdDSA JWT check (one pinned exception to stdlib-only, or a server-side session lookup) | 12 |
| Email change | Confirm link to the new address, notice with a cancel link to the old one; single use, 1 h at most, cancelled by any reset or recovery | 12 |
| Entitlements | Beta, plan and chat quota attach to a verified user id by an owner or payer action: single-use invites redeemed from a verified session; Stripe Checkout only for a verified user, the webhook writes the plan against the user id, never the email Stripe reports | 12, 04 |
| OTP and sign-up limits | 10-minute codes, 5 tries per code, per-IP and per-email send limits, same answer whether the account exists | 12, 20 |
| ★ Passwords and bots | Prefer passwordless (email code + Google); if passwords exist: Argon2id, breached-password check, MFA, rate limits per account and per IP, bot protection | 05 |
| ★ Same answer for everyone | Log-in, sign-up, reset and invite flows answer the same (text, status, timing) whether the account exists or not | 20 |
| ★ Reset and magic links | One canonical domain (www redirects to it), links built from config never from the request, tokens 32+ random bytes, stored hashed, single use, 15-60 min, `Referrer-Policy: no-referrer`, `no-store` | 16 |
| ★ Payments | The browser sends a plan name only; the server picks the Stripe price, creates checkout, and grants access only from a verified webhook (HMAC over the raw body, 300 s tolerance, event ids stored once) | 04 |
| ★ Who the user is | From the server session only, never from an id in the URL, body or a cookie flag; every query scoped to the session user; profile edits through an allowlist (no `role`, `plan`, `is_beta`) | 04 |
| ★ Paid data | Served only by an `api/` endpoint behind the session check, `private, no-store`; never in the page or a lazy file (enforced: `checks/header_trust.py`, `checks/public_files.py`) | 04 |
| Sessions and tokens | HttpOnly, Secure, SameSite cookies; no long-lived tokens in browser storage; signing keys random and rotated; no `alg=none` | 10, 05 |
| Credits, quotas, coupons | One atomic database write per redemption (a conditional `UPDATE ... RETURNING` or a unique key), never check-then-act | 11 |
| Neon Data API | Off, or Row-Level Security on every table before any user token can reach it | 06, 10 |
| Clickjacking | `frame-ancestors 'none'` and `X-Frame-Options: DENY` before any log-in or payment button exists | 18 |
| Redirects | `?next=` only to a same-site path; exact OAuth `redirect_uri`; fixed Stripe success and cancel URLs | 19 |
| Server-side chatbot | Owner's key on the server only; server picks the model and clamps tokens and tools; the $5/month cap and per-user / per-IP limits checked before every call | 08, 09, 04 |
| Email | DMARC `p=reject`, SPF `-all` on faceoffcs.com before the first email is sent; the sender's DKIM on its own subdomain (`mail.`), its records deleted the day the provider is dropped | 13 |
| Cookies and subdomains | Session cookies host-only (`__Host-`, no `Domain=`); CORS, OAuth and Stripe URLs name exact origins, never `*.faceoffcs.com`; a retired subdomain's DNS record is deleted before the service it points at | 13 |
| Roles and permissions | Every write takes the user from the session and checks the role on that object in the same SQL statement (`UPDATE ... WHERE id=$1 AND owner_id=$2 RETURNING`); ranks owner > admin > member > viewer, an actor changes only strictly lower ranks, never their own, the last owner stays; one deny-by-default authorization function guards every mutating route; role changes go to an append-only audit table. Account tables live in their own schema with explicit grants: revoke the refresh and build logins' "every future table" defaults (0008, 0010) first | reel-2 |
| Rate limits | Vercel Firewall rules on `/api/auth/*` per IP; per-account and per-email counters in Neon on auth writes only; growing delays, never a permanent lock-out; bot challenge on sign-up and resend | reel-2, 05 |
| Session signing key | Read once at start; missing, under 32 bytes or a known placeholder means the endpoint answers 503, never a default; HMAC-SHA256 with `compare_digest`, algorithm fixed on the server; in `secret_scan.SECRET_ENV` and rotation.md | reel-2, 10 |
| Invite codes, reset tokens, OTPs | `secrets.token_urlsafe(32)` (never under 128 bits), stored hashed, single use by an atomic `UPDATE ... WHERE used_at IS NULL RETURNING`, expiring; the only short secret is a 6-digit OTP with 10 minutes, 5 tries and send limits | reel-2, 12 |
| Request bodies and fields | Only POST / PUT read a body: `application/json` only (415), Content-Length required (411) and at most 64 KB (413) before reading; known keys only; a max length on every field (email 254, display name 40, free text 2,000), matched by a Postgres `CHECK` | reel-2 |
| Avatars and uploads | No free URL field. PNG / JPEG / WebP only, decided by magic bytes, never SVG or HTML; size and pixel caps; re-encoded on the server; content-hash names; served with our own type, `nosniff` and the `/img/` sandbox CSP | reel-2 |
| Lists and leaderboards | Keyset pagination (never `OFFSET`), page size 25 clamped to 100, opaque signed cursors, a `statement_timeout`, leaderboards precomputed per refresh | reel-2 |
| Logs | Never log the IP, `X-Forwarded-For`, user agent, `Authorization`, cookies, emails or codes; user ids, or keyed hashes for rate limits; the Privacy Policy names what is kept | reel-2 |
| Email addresses | Real only once a link or code sent to it is used; trimmed, domain lower-cased, at most 254 characters, one `@`; never the account key (provider + id) | reel-2, 12 |
| Privacy Policy and Terms | Updated in the same change as the account system (CLAUDE.md) | all |

### UX to build with accounts (from the UX review of 2026-10-29; the review doc was removed 2026-11-10 once every item was resolved, it is in git history)

Not security rules: interface work that only makes sense once accounts store data on a server.
Today every follow, pick and setting lives in the visitor's browser and shows instantly.

| Item | When accounts ship | Review |
|---|---|---|
| Optimistic updates | Follows, follow-team and pick'em picks saved to the account show at once and sync in the background; a failed save rolls the change back with a short message. Never for the beta key check, the Discord test or a payment: those show the server's real answer | #2 |
| One-time code autofill | The 6-digit email code is one `<input autocomplete="one-time-code" inputmode="numeric">` (not six boxes), and the email ends with an `@faceoffcs.com #123456` line so phones offer it | #15 |
| Idempotency keys | A retried or double-tapped save, checkout or redemption sends the same key and is applied once (fits the atomic-write rules above); the header is added to `header_trust.ALLOWED_HEADERS` | #19 |

## Push-day checklist (the audit is pushed once, at the end)

**The push itself needs no secret changes.** Every new secret falls back to the one that exists
(`DATABASE_URL_READ || DATABASE_URL`, `DATABASE_URL_ADMIN || DATABASE_URL`), so after the push
every workflow runs as it does today, and the live site is static files that keep serving even if
a build fails. Done already: migrations 0008 to 0010 are applied (2026-10-28). Before the push: `python db/migrate.py` once more for every migration added since (0011: the AI spend rows, applied; 0012: the ledger's one-transition index).

After the push, three upgrades, each safe on its own, in any order (item 6):

1. **Writer login for the refreshes.** First add GitHub secret `DATABASE_URL_ADMIN` = the owner URL
   (the `DATABASE_URL=` line of the local `.env`). Then
   `python db/roles.py url writer --out .env.writer`, `python db/roles.py check writer --env
   .env.writer` must print OK, and set GitHub secret `DATABASE_URL` to the URL in `.env.writer`.
   Run the daily refresh by hand and check it is green (to undo: put the owner URL back in
   `DATABASE_URL`). Delete `.env.writer`.
2. **Read-only login for CI and validate.** `python db/roles.py url reader --out .env.reader` (this
   rotates the reader, so do both of the next in one go), `check reader` must print OK, then put the
   URL in Vercel `DATABASE_URL` (Production, Sensitive) **and** GitHub secret `DATABASE_URL_READ`.
   Redeploy on Vercel and check it is Ready. Delete `.env.reader`.
3. **New owner password**, after 1: Neon console, Roles, `neondb_owner`, Reset password; put the
   new URL in the local `.env` and GitHub `DATABASE_URL_ADMIN`.

Any time: Neon Settings, history / restore window at the plan maximum (1 day now; up to 7 on
Launch).

## Reports

Runbook: [rotation.md](rotation.md), how to rotate every secret. Owner checklist for items 12 and 13 (domain, DNS, Vercel, accounts): [12-13-owner-steps.md](12-13-owner-steps.md).


| # | Item | Verdict (2026-10-27) | Status |
|---|---|---|---|
| 01 | [Next.js header](01-nextjs-header.md) | Not exposed | Fixed: `checks/header_trust.py` |
| 02 | [.git folder](02-git-folder.md) | Not exposed | Fixed: `checks/public_files.py`, `checks/secret_scan.py`, `.vercelignore` |
| 03 | [Supabase storage](03-supabase-storage.md) | Not exposed | Fixed: read-only Neon login for Vercel (migration 0008, `db/roles.py`) |
| 04 | [Price from the browser](04-price-from-browser.md) | Not exposed | Fixed: gated-endpoint and gated-data rules |
| 05 | [Credential stuffing](05-credential-stuffing.md) | Partly exposed | Done: 2FA on every owner account (Gmail, GitHub, Vercel, Neon org required, Porkbun, OpenAI, Polymarket). Beta-key hardening skipped on purpose: the beta key system is temporary, replaced by the user system |
| 06 | [Open database](06-open-database.md) | Partly exposed | Fixed in code: Data API grants revoked (0009, live), writer role (0010), three logins per workflow, `migrate.ensure`. Owner steps on the push-day list |
| 07 | [Polyfill.io](07-polyfill-io.md) | Partly exposed | Fixed: self-hosted font, hash-based CSP + guardrail, security headers, Actions pinned to SHAs, hash-pinned pip. Dependabot not added (it opens branches and PRs); upgrades are by hand |
| 08 | [SMS pumping](08-sms-pumping.md) | Partly exposed | Fixed in code: per-call spend rows in Neon (0011), per-model prices with unknown models refused, notes API refuses unknown parameters, CI skips docs-only pushes. Owner caps: OpenAI hard limit; Actions budget is Jack's call (no limit chosen 2026-10-26) |
| 09 | [Prompt injection](09-prompt-injection.md) | Partly exposed | Fixed: approved source sites and plain names for AI facts, roster check, no raw AI text published, summaries told input is untrusted and checked for invented names, four-backtick issue fences, CLAUDE.md rule; CSP from item 7; the hidden BYOK chat removed |
| 10 | [Weak JWT secret](10-weak-jwt-secret.md) | Partly exposed | Fixed: no JWTs exist; least-privilege logins and Data API grants (items 3, 6), Actions pinned (item 7), rotation runbook [rotation.md](rotation.md). Beta key expiry skipped (temporary system) |
| 11 | [Race condition](11-race-condition.md) | Partly exposed | Fixed: one-transition unique index (0012) + guard check, ledger writers refused on a stale read and retried once, AI budget re-read per call, roster-edit own queue, `datasync import` guarded. `queue: max` not used (unconfirmed GitHub option) |
| 12 | [Account pre-hijacking](12-account-pre-hijacking.md) | Not applicable until accounts | Done in the repo: every day-one rule is in the table above. Owner steps: [12-13-owner-steps.md](12-13-owner-steps.md) (claim services first, account inventory, commit email) |
| 13 | [Subdomain takeover](13-subdomain-takeover.md) | Not exposed | Fixed in code: `www` redirects (308) to `faceoffcs.com` (`vercel.json` `redirects`), live after the push. Owner steps: [12-13-owner-steps.md](12-13-owner-steps.md) (DMARC, SPF `-all`, CAA, DNSSEC, auto-renew, Deployment Protection) |
| 14 | [SSRF](14-ssrf.md) | Not exposed | Fixed: `collectors/netsafe.py` (https to fixed hosts, no cross-host redirects) for the image downloader and both token senders, Liquipedia image addresses checked, guardrail in `header_trust` (no extra CI step). Separate no-secrets step for the logo download skipped (would add an Actions step) |
| 15 | [Path traversal](15-path-traversal.md) | Not exposed | Fixed: image copier confined to `data/raw/media/`, logo entries and flag codes checked, `datastore.local` refuses paths leaving `data/` |
| 16 | [Reset poisoning](16-reset-poisoning.md) | Not applicable until accounts | Nothing to change: no resets; header rule (item 1) and one canonical host (item 13) in place; day-one rules in the section above |
| 17 | [Source maps](17-source-maps.md) | Not exposed | Fixed: nothing exposed; `public_files.py` also blocks source-map references, `debugger`, more key shapes and unreviewed `?query` switches |
| 18 | [Clickjacking](18-clickjacking.md) | Exposed now (low today) | Fixed: anti-framing headers live on every response (framing refused in Chrome), guardrail `header_trust.py` rule 7, HSTS `includeSubDomains` (preload deferred) |
| 19 | [Open redirect](19-open-redirect.md) | Partly exposed | Fixed: VOD links allowlisted at scrape and in the page (`extHref`), `data-href` escaped, router hardened, guardrail in `page_smoke.py` |
| 20 | [User enumeration](20-user-enumeration.md) | Not exposed | Fixed: Unicode `limit` crash closed, generic no-store 503 for unexpected errors in both APIs, every beta-key rejection does the same work |
