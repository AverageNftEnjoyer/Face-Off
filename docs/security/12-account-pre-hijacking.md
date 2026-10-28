# 12. Account pre-hijacking

**Verdict:** Not applicable today. It becomes relevant when Face-Off adds sign-up or log-in of any kind: accounts, the paid tier, account-based beta, or a per-user chatbot quota. One part applies now: the third-party services Jack signs up for (registrar, email, GitHub, Vercel, Neon, Polymarket and the planned paid services). On those services Jack is the potential victim, not the operator.
**Severity if exploited:** High for a future Face-Off account: the attacker shares a paying user's account without being noticed, can see the user's data and can use the plan they paid for. Critical for Jack's own service accounts: whoever holds the registrar, GitHub, Vercel or Neon account controls the site, its secrets and its data.

## In plain English

Normal account theft happens after you sign up. Pre-hijacking happens **before** you sign up. The attacker knows your email address and creates an account with it on a site you haven't joined yet. They can't confirm the email, so the account just sits there. Later you arrive and click "Sign in with Google", or sign up with the same email. A badly built site decides this must be the same person and gives you the account the attacker already made. Now two people are in one account: you think it's yours, and the attacker still has their password, a login session they never closed, or a second login method they attached. From then on the attacker sees everything you do there and can use anything you pay for.

Face-Off has no accounts today, so no Face-Off visitor can be pre-hijacked yet. The day accounts arrive, the design has to block this from the start, and the main protection is simple: **an account is unusable until its email is proven, and proving it wipes out anything that was attached before.**

## How the attack works

Sudhodanan and Paverd (Microsoft Security Response Center), *Pre-hijacked accounts: An Empirical Study of Security Failures in User Account Creation on the Web*, USENIX Security 2022, tested 75 popular services. At least 35 were vulnerable, including Dropbox, Instagram, LinkedIn, WordPress.com and Zoom; they have since fixed it. The attacker needs only the victim's email address. The paper describes five variants:

| Variant | What the attacker does first | What breaks | Why they keep access |
|---|---|---|---|
| **Classic-federated merge (CFM)** | Signs up with email and password, using the victim's email | The victim later uses "Sign in with Google"; the site matches on email and merges the two | The attacker's password still works on the merged account |
| **Unexpired session (US)** | Signs up with the victim's email and stays logged in, keeping the session alive | The victim uses "forgot password" to take the account back | The site never ends the sessions that existed before the reset |
| **Trojan identifier (TID)** | Signs up, then attaches a second login they control (their own Google account, a phone number, a second email) | The victim resets the password | The extra login method is never removed |
| **Unexpired email change (UEC)** | Signs up, then starts an email change to their own address and leaves the confirmation link unused | The victim recovers the account and starts using it | The attacker clicks the old link and the account's email moves to them |
| **Non-verifying IdP (NV)** | Uses an identity provider that does not verify email to create a federated identity carrying the victim's email | The victim signs up with email and password; the site merges by email | The attacker logs in through their IdP |

The root cause every time: **the site lets an account be used, or merged, before anyone has proven they own the identifier**, and it does not clear what was attached before that proof.

Related real cases in the same class:

- **nOAuth (Descope, June 2023):** in Microsoft Entra ID (Azure AD) the `email` claim could be edited by the account owner. Apps that keyed users on email gave the attacker the victim's account; Microsoft paid a $75,000 bounty and changed its guidance to "never use email as the user identifier."
- **Google "Sign in with Google" and lapsed domains (Truffle Security, Jan 2025):** a startup lets its domain expire, someone buys it, recreates `former-employee@domain` in Google Workspace, and logs into SaaS tools that trust the `email` or `hd` claim instead of the stable `sub` ID.
- **Better Auth CVE-2026-53516 (GHSA-g38m-r43w-p2q7, fixed in 1.6.11):** a textbook CFM. The OAuth callback linked automatically whenever the provider said `email_verified: true`, without checking that the *local* row was verified. An attacker's `/sign-up/email` row with `emailVerified: false` therefore became the victim's account. The advisory notes that turning on `requireEmailVerification` did not help, because linking itself marked the attacker's row as verified.
- **Better Auth CVE-2026-67327 (GHSA-qq9h-g4jm-xgf3, CVSS 8.3, fixed in 1.6.22 / 1.7.0-beta.10):** the same pattern for magic-link and email-OTP sign-in. The attacker's password survived the victim's first passwordless verification. The fix **removes the password and revokes existing sessions before marking the account verified.** That is exactly the rule Face-Off needs.

Better Auth matters here because **Neon Auth is managed Better Auth**, the obvious choice for this stack (see Fix plan).

## Does it apply to Face-Off?

### The site today: no accounts, so nothing to pre-hijack

- **The Profile page stores data locally only.** `viewer/template.html:5976` says: "profile page (#user): no accounts, so this is what this browser keeps: alert set-up and followed tournaments". The page itself tells the visitor (`:5988`): "No account needed. What you follow is saved on this device only." Everything it shows comes from browser storage:
  - `faceoff.favs` (followed events, `:5517-5521`);
  - `fo.mx` / `fo.spoil` / `fo.picks` / `fo.pscore` (Simulate picks and filters, `:8205-8216`);
  - `faceoff.alerts.v1` / `faceoff.ai.v1` (alert and chat settings, `:9638-9645`);
  - an AES-GCM vault for the visitor's own LLM key and Discord webhook, in `faceoff.vault.v1` plus IndexedDB `faceoff-vault` (`:9651-9690`);
  - `faceoff.tos` plus the cookie `faceoff_tos` (`:6131-6139`).
  None of this goes to a Face-Off server. No identifier exists that an attacker could claim first.
- **No server code does sign-up or log-in.** `api/` holds only `notes_api.py` (public GET), `edge_api.py` and `_beta.py`. A grep of all `.py`, `.md`, `.json` and `.yml` files outside `data/`, `out/` and `public/` for `oauth|signup|sign-in|login|password|magic link|session|clerk|auth0|better-auth|supabase|stripe|subscription` finds nothing related to auth. (The hits are the Postgres connection code: password redaction in `db/pgconn.py:78-88` and `_session(conn)` DB helpers in `db/queries.py`.) The built page has zero matches for `oauth|accounts.google|signin|sign-in|/login` (`public/index.html`, `out/index.html`).
- **Beta access is a shared secret the owner hands out, not an account.** `api/_beta.py:7-26`: Jack mints a key with `secrets.token_urlsafe(32)`, and only its SHA-256 is stored in the `FACEOFF_BETA_KEYS` env var. The key is sent as `Authorization: Bearer` and compared in constant time (`:66-78`). It is checked on every `edge_api` request (`api/edge_api.py:33`). Nobody can register, so there is no "before the victim" step. The key is tied to a label, not an email. Revoking it means removing the entry and redeploying, which takes effect on the next request because nothing is cached server-side. Pre-hijacking does not apply.
- **The legal text matches the code.** Terms: "the Service has no user accounts and does not ask for your name, email or payment details" (`viewer/template.html:4279`). Privacy Policy: "Because we do not maintain accounts…" (`:4445`). Both are true today, and both must change on the day accounts ship (CLAUDE.md, "Keep the Privacy Policy and Terms current").

**Live check.** I sent `GET`/`HEAD` with curl to `https://faceoffcs.com/`, `/api/login`, `/api/auth`, `/api/edge_api` and `/.well-known/security.txt`, 7 requests in total. Every one returned `HTTP/1.1 403 Forbidden` with `X-Vercel-Mitigated: challenge` and the page title "Vercel Security Checkpoint", even with a browser User-Agent. The Vercel firewall or Attack Challenge Mode blocks scripted clients, so I could not confirm the live behaviour beyond "no endpoint answers a script". The repo evidence above is the basis of the verdict. (Another agent should check whether the challenge also blocks real users and link previews.)

### Jack's own service accounts: these apply now

Here Jack is the potential victim. For the variants above to hit him, an attacker would need to sign up on a service *Jack hasn't joined yet*, using an address Jack will later use there, and that service must have a merge or session flaw. The realistic targets:

- **The domain `faceoffcs.com`** (DNS `nslookup`, RDAP `rdap.verisign.com`, one request each):
  - Registrar Porkbun, registered **2026-10-21, expires 2027-10-21**.
  - Status `client delete prohibited`, `client transfer prohibited` (good; there is no `client update prohibited`, which is normal at Porkbun).
  - MX `fwd1/fwd2.porkbun.com`: Porkbun email forwarding is on, so `@faceoffcs.com` addresses deliver somewhere.
  - SPF `v=spf1 include:_spf.porkbun.com ~all` (soft fail).
  - **No DMARC record** (`_dmarc.faceoffcs.com` returns no TXT) and no DKIM at `default._domainkey`.
  - Risk 1, lapse: if the domain is ever allowed to expire, whoever buys it receives every password reset and every "Sign in with Google" for accounts registered with an `@faceoffcs.com` address. That is the Truffle Security attack, and it also covers future user accounts and service accounts tied to it. Auto-renew and a valid card on the Porkbun account are the control.
  - Risk 2, spoofing: without DMARC, anyone can send mail that claims to be from `@faceoffcs.com`. Once the site sends verification codes, spoofed "verify your Face-Off account" emails become a phishing route against users and beta testers.
- **The public contact inbox** `faceoffanalytics@gmail.com`: the only address in the template, 12 occurrences, e.g. `:4267`, `:4445`. It is public, so it is the address an attacker would pre-register on services Face-Off is likely to adopt: Stripe, PandaScore, GRID, Resend or another SMTP provider, Discord developer portal, Cloudflare, Anthropic or OpenAI consoles, Polymarket. (ARCHITECTURE.md's 2026-10-22 change log entry names `faceoffcs@gmail.com`, the address the Terms used for one day; the 2026-10-23 entry records the change to `faceoffanalytics@gmail.com`. The old address is in no live page or doc any more. Check that both inboxes are owned and protected: [12-13-owner-steps.md](12-13-owner-steps.md).)
- **Root accounts: GitHub `AverageNftEnjoyer`, Vercel, Neon.** The repo is private (`gh repo view` reports `PRIVATE`). Git history shows commits authored with a personal Apple (`me.com`) address (140 commits), not a GitHub noreply address. That address is visible to anyone who can read the repo and would become public if the repo is ever opened. It is also the likely login for other services. I could not see which login methods are attached to Jack's Vercel and Neon accounts (email, GitHub OAuth, Google), nor whether 2FA is on. Jack must check those himself (Fix plan step 1).
- **Polymarket:** the research uses only public Gamma/CLOB read endpoints (`docs/HANDOFF.md:70`, `:157`) and needs no account. If Jack ever creates one, it is a wallet/email account, and the same "claim it yourself first, check what is attached" rule applies.

What I could not verify: the 2FA state, recovery options and linked logins on any of Jack's accounts; which `@faceoffcs.com` aliases Porkbun forwards and where; whether Porkbun auto-renew is on. None of these are visible from the repo or DNS.

## Fix plan

### A. Nothing to fix in the site's code today

The guardrail that keeps it that way is a design gate: no sign-up, log-in, OAuth or paid-account code merges until it meets the "Day-one rules" in section C, and the auth launch ships with tests for those rules. Jack explicitly asking for that feature is what justifies adding the tests. No `checks/` script is proposed now: a check that "no auth exists" would only block the planned work.

### B. Jack's own accounts (do these now, no code)

1. **Inventory and lock down the root accounts:** Porkbun, both Gmail inboxes, the Apple ID, GitHub, Vercel, Neon, plus Discord if the alerts server is his.
   - On each, open the security page and turn on a passkey or hardware key, with TOTP as the fallback, not SMS.
   - Check **every attached login method** (Google, GitHub, Apple, second email, phone) and remove anything you don't recognise.
   - Use "sign out of all other sessions" once.
   - Make sure recovery email and phone are yours and current.
   - *Verify:* each security page lists only your methods and devices. GitHub: Settings, Password and authentication, plus Sessions. Vercel: Account, Authentication. Neon: Account settings.
2. **Claim before an attacker does.** Before Face-Off uses a new service (Stripe, a paid data feed, an SMTP provider, an LLM console), create the account yourself first, with a passkey and 2FA from minute one. If sign-up says "an account with this email already exists" and you never made one, treat it as hostile:
   - do a password reset;
   - check linked logins, API keys, team members and sessions, and sign everything out;
   - or contact the service's support and have it deleted.
   *Verify:* a short list (in a password manager note) of every Face-Off-related service, the address used, and its 2FA state.
3. **Domain:** in Porkbun, turn on auto-renew with a valid card and, if offered, a multi-year renewal. Keep both transfer and delete locks (already on). Turn on Porkbun 2FA.
   - Add DMARC as a TXT at `_dmarc.faceoffcs.com`. Start with `v=DMARC1; p=quarantine; rua=mailto:<an address you read>`, then move to `p=reject` once the auth email provider's SPF/DKIM are set up.
   - Until the site sends mail, `p=reject` is safe now, because nothing legitimately sends as `@faceoffcs.com`. Porkbun forwarding rewrites senders.
   - *Verify:* `nslookup -type=TXT _dmarc.faceoffcs.com` shows the record; RDAP shows the new expiration after renewal.
4. **Commit email:** switch git to the GitHub noreply address (`git config user.email <id>+AverageNftEnjoyer@users.noreply.github.com`) and turn on GitHub's "Block command line pushes that expose my email". This keeps the personal address, which is also a login identifier, out of history from now on. *Verify:* `git log -1 --format=%ae` on the next commit.

### C. Day-one rules for Face-Off accounts (the paid tier, account-based beta, chatbot quota)

These are the requirements. Each comes with how to test it at launch.

1. **Key users on `(provider, sub)`, never on email.** The user table has a stable internal ID. Each login method is a row `(provider, provider_subject)`. Email is a contact attribute.
   - *Test:* two OAuth identities with the same email never resolve to one user without an explicit link step.
2. **Unverified means unusable.** An account that has not proven its email cannot:
   - sign in or hold a session;
   - add or change a login method or email;
   - start a payment, hold a beta entitlement, or use chat quota.
   Sign-up returns the same "check your inbox" answer whether or not the email exists, so it can't be used to discover who has an account. Unverified rows expire after, say, 24 h and are deleted.
   - *Test:* sign up and skip verification; every authenticated endpoint returns 401 and no session cookie or JWT is issued.
3. **Verification resets the account.** When an email is first verified, by link, code or a verified OAuth login:
   - delete any password set before verification;
   - revoke every session;
   - drop every login method and pending email change that was added before verification.
   This is the CVE-2026-67327 fix, and it closes CFM, US, TID and UEC in one rule.
   - *Test:* create an account with a password, verify it through a second browser via OAuth or OTP, then try the old password and the old session. Both must fail.
4. **No silent merge (account linking).** Turn implicit linking off (`disableImplicitLinking: true` in Better Auth terms). An OAuth login whose email matches an existing account shows "an account with this email exists: sign in to it, then link Google from Settings". Linking happens only from a signed-in, verified session and only after a fresh re-authentication. Accept an OAuth email only if the provider marks it verified. Allow only providers that verify email (Google; GitHub's verified primary email). Never use a "trusted providers" override.
   - *Test:* pre-register `victim@x` with a password, then sign in with Google as `victim@x`. Expected: a refusal or a "sign in first" prompt, not a session.
5. **Sessions die on every security event:** password change or reset, email change, linking or unlinking a login, verification, and "sign out everywhere".
   - Sessions are server-side and revocable: an opaque random token in an `HttpOnly; Secure; SameSite=Lax` cookie, stored only as a hash in Neon.
   - If JWTs are used, they are short-lived (Neon Auth's are 15 minutes) and every refresh is checked against the server-side session.
   - *Test:* log in on two browsers, change the password on one; the other is logged out on its next request (within the JWT lifetime, if JWTs are used).
6. **Email change is confirmed at both ends and expires.** The confirmation link goes to the new address. A notice with a cancel link goes to the old one. Links are single-use, valid for at most 1 h, and cancelled by any password reset or recovery. This closes UEC.
7. **Beta and paid entitlements attach to a verified user, by an action of the owner or of the payer.** Never "any account that registers `tester@x` gets beta". Use a single-use invite redeemed from a verified session. A Stripe Checkout session is created only for a verified user, and the webhook writes the plan against that user ID, not against the email Stripe reports.
8. **Rate limits and no account-existence leak** on sign-up, OTP send and verification attempts: for example 5 OTP tries per code, 10-minute codes, per-IP and per-email send limits. This matters most because OTP and magic links are the main way users verify an email.
9. **Same change as the code:** the Privacy Policy (accounts, email, sessions, cookies, the auth provider as a processor, retention of unverified rows), the Terms (accounts, paid plans), a `TOS_VERSION` bump in `viewer/template.html:6131`, and new rows in the ARCHITECTURE.md module map. CLAUDE.md requires all of these.

### D. Recommended auth approach for this stack (Vercel Python functions + Neon)

**Recommendation: Neon Auth (managed Better Auth), passwordless only: email one-time code plus Google sign-in, no passwords.**

Why:
- **Users stay in your own Postgres** (`neon_auth` schema, which branches with the database). The Privacy Policy gains no new outside data processor for identity, apart from the SMTP sender.
- **No passwords** removes the password half of CFM, Trojan password and unexpired-session-after-reset. You also skip storing, hashing and resetting passwords, which is most of the risky code.
- **You don't write the hard parts** (OAuth state, PKCE, token exchange, email codes).
- **Better Auth's two 2026 pre-hijacking CVEs show the risk is real, and that it is fixed upstream.** On managed Neon Auth, Neon chooses the version.

Before choosing it, confirm these. I could not verify them from here:
- (a) Email/password sign-up can be **turned off** on Managed Auth. If it can't, rules C3 and C4 become critical, and you need written confirmation from Neon that their deployed Better Auth includes the fixes for CVE-2026-53516 (1.6.11) and CVE-2026-67327 (1.6.22).
- (b) Implicit linking can be disabled on Managed Auth.
- (c) The Neon project runs on **AWS**, a Managed Auth requirement.
- (d) **MFA is "Roadmap" on Managed Auth.** That's fine for users at launch, but admin accounts need it.
- (e) **Production needs custom SMTP** (the shared sender `auth@mail.myneon.app` is development-only). Use a sender on `faceoffcs.com` with SPF/DKIM and DMARC (step B3).

**The constraint that conflicts with the Python-only rule.** Neon Auth issues **EdDSA (Ed25519) JWTs with a 15-minute expiry** and publishes a JWKS. Python's standard library **cannot verify Ed25519 signatures**. The repo rule is "Stdlib only" (`CLAUDE.md`), and `api/requirements.txt` exists precisely to keep functions free of packages. Jack has to pick one of these, explicitly:
1. **(Recommended) Make one exception:** pin `PyJWT[crypto]` (or `cryptography`) in `api/requirements.txt` for the auth-checking functions only. Verify `iss`, `aud`, `exp` and the algorithm (`EdDSA` only, never `none`, never trusting the token's own `alg` blindly), and key users on `sub`. This needs no database query per request, which fits the beta gate's "no Neon query per request" design (`api/_beta.py:9-10`).
2. **Stay stdlib:** the Python function looks up the session server-side, either via an HTTPS call to Neon Auth's get-session endpoint (`urllib`) or a query on `neon_auth`'s session table. This costs a round trip per request and adds `psycopg` to `api/`, but revocation is immediate (better for rule C5).
3. **Not recommended:** hand-writing Ed25519 verification in pure Python. That is homemade crypto in the one place where a bug means account takeover.

On the browser side, the static page has no bundler, so either:
- call the auth REST endpoints with `fetch`; or
- load `@neondatabase/auth` from an allowed CDN at an exact, pinned version with SRI. That is a new third-party script, so the Privacy Policy changes in the same change.

Alternatives: Clerk or Auth0 handle linking well, but user data then leaves Neon and the JWT problem is the same. Building auth yourself is not recommended: every rule in section C would be custom code.

## Future risk

- **Accounts or the paid tier:** this is the trigger. A pre-hijacked paid account means:
  - the attacker watches a customer's activity and uses the plan the victim pays for;
  - after a password reset, the attacker can still see the billing email, plan and last four card digits, and can cancel or change the plan;
  - chargebacks and refund disputes land on Face-Off.
  Rules C1 to C9 must be in the first release, not a follow-up.
- **Live Edge beta moving from keys to accounts:** keep the owner-minted key model until accounts meet C2, C3 and C7. Today's keys can't be pre-hijacked. Don't trade that for a weaker account flow.
- **Chatbot ("Ask mode", $5/month hard cap, key server-side):** if quota is per account, unverified or pre-hijacked accounts are a way to burn the cap. Tie chat quota to verified users only (C2), plus a global cap.
- **Alerts (Discord or email) moving server-side:** an alert destination is a "login-adjacent" identifier. Changing it should follow C6 (confirm at both ends), or an attacker can redirect a user's alerts.
- **Sending email from `faceoffcs.com`:** DMARC, SPF and DKIM must be set before the first verification email, or the codes are easy to spoof and land in spam (B3, D-e).

## Sources

- Sudhodanan, A., Paverd, A. *Pre-hijacked accounts: An Empirical Study of Security Failures in User Account Creation on the Web*, USENIX Security 2022: https://www.microsoft.com/en-us/research/publication/pre-hijacked-accounts-an-empirical-study-of-security-failures-in-user-account-creation-on-the-web/ (preprint https://arxiv.org/abs/2205.10174)
- MSRC blog, "Pre-hijacking attacks": https://msrc.microsoft.com/blog/2022/05/pre-hijacking-attacks
- Help Net Security, "Account pre-hijacking attacks possible on many online services": https://www.helpnetsecurity.com/2022/05/24/account-pre-hijacking/
- Better Auth CVE-2026-53516, OAuth auto-link to unverified pre-registered email: https://advisories.gitlab.com/npm/better-auth/CVE-2026-53516/
- Better Auth GHSA-qq9h-g4jm-xgf3 / CVE-2026-67327, pre-account hijacking on magic-link and email-OTP: https://advisories.gitlab.com/npm/better-auth/GHSA-qq9h-g4jm-xgf3/ and https://securelayer7.net/lab/better-auth-pre-account-hijacking-magic-link-email-otp
- Better Auth docs, users and accounts (account linking options): https://www.better-auth.com/docs/concepts/users-accounts
- Descope, nOAuth: https://www.descope.com/blog/post/noauth ; The Hacker News: https://thehackernews.com/2023/06/critical-noauth-flaw-in-microsoft-azure.html
- Truffle Security / Google OAuth and lapsed domains: https://thehackernews.com/2025/01/google-oauth-vulnerability-exposes.html
- Neon Auth docs: plugins https://neon.com/docs/auth/guides/plugins.md ; production checklist https://neon.com/docs/auth/production-checklist.md ; OAuth setup https://neon.com/docs/auth/guides/setup-oauth.md
- OWASP Authentication Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html ; OWASP Session Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html
