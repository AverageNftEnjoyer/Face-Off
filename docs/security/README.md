# Security

The 20-item audit of 2026-10-27: one research report per item, each with its verdict, the evidence
in the code and on the live site, a fix plan and a **Future risk** section. Items are fixed in list
order; each report says what was done.

## Before the user system ships (read this first)

**Flagged by Jack, 2026-10-27:** accounts, log-in, payments and paid content are planned. Nothing
below applies today, because the site has no users. All of it must be designed in **before the
first account exists**, not added after. When account work starts, read every report's
**Future risk** section, starting with the ones marked ★, and turn each into a requirement of the
design.

| Area | Day-one rule | Report |
|---|---|---|
| ★ Sign-up and log-in | Identify users by provider + provider id, never by email alone; unusable until the email is verified; never auto-merge an OAuth log-in into an existing account; end every session on a password, email or log-in-method change | 12 |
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
| Email | DMARC `p=reject`, SPF `-all` on faceoffcs.com before the first email is sent | 13 |
| Privacy Policy and Terms | Updated in the same change as the account system (CLAUDE.md) | all |

## Push-day checklist (the audit is pushed once, at the end)

**The push itself needs no secret changes.** Every new secret falls back to the one that exists
(`DATABASE_URL_READ || DATABASE_URL`, `DATABASE_URL_ADMIN || DATABASE_URL`), so after the push
every workflow runs as it does today, and the live site is static files that keep serving even if
a build fails. Done already: migrations 0008 to 0010 are applied (2026-10-28). Before the push: `python db/migrate.py` once more for every migration added since (0011: the AI spend rows).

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

Runbook: [rotation.md](rotation.md), how to rotate every secret.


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
| 11 | [Race condition](11-race-condition.md) | Partly exposed | |
| 12 | [Account pre-hijacking](12-account-pre-hijacking.md) | Not applicable until accounts | |
| 13 | [Subdomain takeover](13-subdomain-takeover.md) | Not exposed | |
| 14 | [SSRF](14-ssrf.md) | Not exposed | |
| 15 | [Path traversal](15-path-traversal.md) | Not exposed | |
| 16 | [Reset poisoning](16-reset-poisoning.md) | Not applicable until accounts | |
| 17 | [Source maps](17-source-maps.md) | Not exposed | |
| 18 | [Clickjacking](18-clickjacking.md) | Exposed now (low today) | Headers added with item 7 (`frame-ancestors 'none'`, `X-Frame-Options: DENY`); to confirm live |
| 19 | [Open redirect](19-open-redirect.md) | Partly exposed | |
| 20 | [User enumeration](20-user-enumeration.md) | Not exposed | |
