# 05. Credential stuffing (and brute force / key guessing)

**Verdict:** Partly exposed. The site's own beta keys cannot be guessed or stuffed, but nothing
throttles or records failed key attempts, and the real credential-stuffing target today is Jack's
own accounts (GitHub, Vercel, Neon, Porkbun, OpenAI), whose 2FA status this audit could not see.
**Severity if exploited:** Critical for Jack's accounts: one takeover of GitHub, Vercel, Neon or
Porkbun gives full control of the site, the data or the domain. Low for beta keys today: a key
unlocks an endpoint that returns `"edges": []`. It becomes Medium once Live Edge data is behind it.

## In plain English

Billions of leaked email/password pairs from old breaches circulate freely. Credential stuffing
means a bot tries those pairs on another site's login, because many people reuse passwords. Brute
force means guessing: trying many passwords or keys until one works. Infostealer malware does
something close to this. It copies saved passwords and logged-in session cookies off a PC, and the
attacker replays them.

Face-Off has no user logins, so nobody can stuff a Face-Off login today. It has two things worth
attacking:

1. **Beta keys.** These are random 43-character strings. They are far too long to guess, but the
   endpoint that checks them has no attempt limit and keeps no record of failed attempts.
2. **Jack's accounts.** Whoever logs into Jack's GitHub can change the site's code and read its
   workflow secrets. Whoever logs into Vercel can redeploy the site and read `FACEOFF_BETA_KEYS`
   and `DATABASE_URL`. Neon holds all the data. Porkbun holds the domain: whoever controls it can
   point faceoffcs.com anywhere. OpenAI can be billed. A reused password with no 2FA on any of
   these is the realistic way Face-Off gets taken over.

## How the attack works

- **Credential stuffing:** combo lists from earlier breaches are replayed through rotating
  residential proxies. Each IP makes only a few tries, so a simple per-IP limit misses it.
  Success rates are low (around 0.1 to 2%), but millions of attempts make it pay. OWASP's
  [Credential Stuffing Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Credential_Stuffing_Prevention_Cheat_Sheet.html)
  names MFA as the main defence and cites Microsoft's figure that MFA would have stopped 99.9% of
  account compromises. Its other layers are breached-password checks, selective CAPTCHA, IP and
  connection (JA3/JA4) fingerprinting, and multi-step login, with no single fixed threshold.
- **Password spraying / brute force:** a few common passwords against many accounts, or many
  guesses against one. NIST SP 800-63B requires the verifier to limit consecutive failed attempts
  per account; 100 is the ceiling, not the target. Instead of hard lockout it allows growing
  delays, bot challenges and risk-based checks.
- **Guessing API keys / tokens:** this only works when keys are short, predictable or come from a
  weak random generator. A 256-bit random key cannot be enumerated. Real token incidents come from
  leaks instead: repos, logs, screenshots, browser storage read through XSS, and infostealers.
- **Real incidents:**
  - **Snowflake customers (2024):** about 165 organisations' data was stolen using credentials
    harvested by infostealers, on accounts without MFA (Mandiant UNC5537).
  - **23andMe (2023):** credential stuffing on reused passwords exposed data on about 6.9 million
    users through a relatives-sharing feature.
  - Both are "no MFA + reused or stolen password" failures, and that is exactly Face-Off's
    owner-account risk.

## Does it apply to Face-Off?

### Beta keys: how they are minted and checked (safe)

| Property | Evidence | Assessment |
|---|---|---|
| Minting | `api/_beta.py:84-89` `secrets.token_urlsafe(32)` | CSPRNG, 32 bytes = **256 bits**. Even at 10^12 guesses/s, finding one of N keys takes about 10^64 years. Brute force is not feasible. |
| Format check | `api/_beta.py:39` `KEY = ^[A-Za-z0-9_-]{43}$`, `:72` | Malformed input is rejected before hashing. |
| Storage | `api/_beta.py:42-43, 46-60` | Only SHA-256 hashes are kept, in the env var `FACEOFF_BETA_KEYS`. A plain (unsalted, fast) hash is acceptable here because the input is 256 random bits, not a password. That reasoning must not be copied to passwords (see Future risk). |
| Comparison | `api/_beta.py:68-80` `hmac.compare_digest`, no early exit | Constant time; no timing oracle. |
| Transport | `api/_beta.py:63-66` Bearer header only; `api/edge_api.py:31-35` | Keys never go in the query string, so they stay out of access logs. |
| Fails closed | `api/_beta.py:73` | An empty or missing allowlist admits nobody. |
| Usernames | n/a | There are none. A key is its own identifier, so there is no list of usernames to stuff. |
| Cache | `api/edge_api.py:49-50, 43` | `private, no-store`, `Vary: Origin, Authorization`. |

**Key guessing and stuffing: not exposed.** Leaked password lists do not contain these keys, and
the key space cannot be searched.

### What is missing (partly exposed)

1. **No rate limit or lockout at function level.** `api/edge_api.py:31-35` answers 401 to every
   bad key without limit. `vercel.json:57-68` configures no firewall rules (WAF rules live in the
   Vercel dashboard, not the repo, so this audit cannot see whether any exist). The Live Edge
   plan says the endpoint "rate-limits its own callers" (`docs/live-edge/plan.md:154`), but that
   was deferred to Sub-prompt D (`docs/live-edge/a-beta-gating.md:69`). Because of the key's
   entropy, this does not make guessing feasible. The cost is elsewhere:
   - every bad request is a paid function invocation (cost abuse, see item on DoS / bill abuse);
   - the defence will not carry over when something weaker sits behind the same pattern.
2. **No logging of failed or successful attempts.** `api/edge_api.py:76-77` silences
   `log_message`, and `answer()` logs nothing, including the matched label. Vercel's own runtime
   logs record each request's status code and user agent, but on Hobby they are kept for
   **1 hour** ([Vercel runtime logs](https://vercel.com/docs/logs/runtime)). Jack would not see a
   guessing run, a leaked key used from a new place, or a revoked key still being tried.
3. **Keys never expire**, and revoking one needs a redeploy (`api/_beta.py:26`,
   `a-beta-gating.md:51`). A key a tester leaks stays valid until Jack notices, and with point 2
   he has no way to notice.
4. **The key sits in `localStorage` in plain text** (`viewer/template.html:6016, 6023`; disclosed
   in the Privacy Policy, `template.html:4399`). Any XSS on faceoffcs.com, or any infostealer on a
   tester's PC, can read it. This is the realistic way to obtain a key; guessing is not. (The
   browser AI key and Discord webhook, by contrast, are sealed with AES-GCM:
   `template.html:9620-9690`.)
5. **What an attacker gains with a key today:** `{"ok":true,"edges":[],"status":"no market data
   yet"}` (`api/edge_api.py:35`). That is nothing. Once Sub-prompts B to F land, a key gives
   model-vs-Polymarket gaps meant for invited testers only. That is a confidentiality and
   reputational/legal risk (`memory: Live Edge is invited beta only`), not a money or account
   risk.

### Local passphrase vault (minor, offline only)

The optional passphrase on the browser vault uses PBKDF2-SHA256 with 310,000 iterations and a
random 16-byte salt (`viewer/template.html:9672-9675, 9684`). That matches OWASP's 2023 figure for
PBKDF2-SHA256; OWASP now lists 600,000. No minimum length is enforced (`template.html:10178-10179`
only checks that it is not empty). Only someone who already has the device's storage could attack
it, offline. The risk is low, but a 1-character passphrase gives no real protection.

### Live checks (8 requests total, 2026-10-28 00:07 UTC)

```
curl -H "Authorization: Bearer AAAA...A1"  https://faceoffcs.com/api/edge_api   (x3, 43-char dummy keys)
  -> 403 in 0.12-0.15 s each
curl -D - https://faceoffcs.com/api/edge_api
  HTTP/1.1 403 Forbidden
  Retry-After: 30
  X-Vercel-Mitigated: challenge
  (body: "Vercel Security Checkpoint")
curl -X OPTIONS -H "Origin: https://evil.example" ...      -> 403, X-Vercel-Mitigated: challenge
curl https://faceoffcs.com/                                -> 403, X-Vercel-Mitigated: challenge
curl -A "Mozilla/5.0 ... Chrome/130" .../api/edge_api      -> 403, X-Vercel-Mitigated: challenge
```

At the time of the check, Vercel was challenging every non-browser request to the whole site,
`/api/` included, so none of the requests reached the function. This is consistent with
**Attack Mode** (or a challenge custom rule / bot-protection rule) being on in the dashboard. It
might also have been set off by this audit's twenty agents probing at once; that cannot be told
apart from outside. Effects:

- **Good for this item:** a script (curl, python-requests) cannot reach `/api/edge_api` at all
  while the challenge is on, so it acts as a bot barrier. A real browser that has passed the
  challenge still gets through, and so would a headless browser that solves it.
- **Side effect to check:** `checks/validate_freshness.py:45, 59` fetches `https://faceoffcs.com/`
  with `urllib` from GitHub Actions (`.github/workflows/validate.yml:65, 130`). Attack Mode lets
  through the project's own Functions and Cron Jobs and verified bots, but **not** GitHub Actions.
  That check would see 403 for as long as the challenge stays on. Jack should look at the
  Firewall tab and decide whether it was meant to be on.
- I could not confirm the function's own 401 response live. It is covered by the local acceptance
  table in `docs/live-edge/a-beta-gating.md:55-63`.

### Jack's own accounts (the main exposure)

Each account below is a single point of failure that a stuffed or stolen password would open:

| Account | What it controls in this repo | Evidence |
|---|---|---|
| **GitHub** (`AverageNftEnjoyer`, repo private) | The code; Actions secrets `DATABASE_URL` (28 references), `OPENAI_API_KEY` (4), `VERCEL_DEPLOY_HOOK` (5); pushes to `main` deploy to production | `.github/workflows/*`, `vercel.json:7-13` |
| **Vercel** | Production deploys, env vars `FACEOFF_BETA_KEYS`, `DATABASE_URL`, `FACEOFF_SITE_ORIGIN`; firewall settings | `api/_beta.py:13`, `api/edge_api.py:27` |
| **Neon** | Every data file (`data_files`), the prediction ledger, the context store | `db/`, memory "Data lives in Neon" |
| **Porkbun** (registrar *and* DNS: `*.ns.porkbun.com`) | faceoffcs.com itself. A takeover lets an attacker repoint DNS, issue TLS certificates and phish the site's visitors and testers | RDAP: registrar Porkbun LLC, status `client transfer prohibited`, `client delete prohibited` (no `client update prohibited`) |
| **OpenAI** | API key used by notes/matchup-reads workflows; billing | `.github/workflows/daily-refresh.yml:170`, `matchup-reads.yml:78` |
| **Polymarket** | Not used by the code (read-only public APIs, no key: `edge/polymarket.py`). Only Jack's personal funds, if he trades. | |
| **Email account** behind all of the above | Password resets for every account above | |

I could not verify whether 2FA is on for any of these. The local `gh` token cannot read the
`two_factor_authentication` field (it came back `null`). The other accounts would need dashboard
access.

## Fix plan

Ordered by impact. None of these needs code until step 5.

1. **Turn on phishing-resistant MFA on every owner account (do this first).** Use passkeys or a
   hardware security key wherever offered, TOTP as fallback, and SMS never. Do it in this order:
   - **Email account:** do it first, because it resets all the others.
   - **GitHub:** Settings > Password and authentication > add a passkey and a security key. Save
     the recovery codes offline.
   - **Vercel:** Account Settings > Authentication: passkey or TOTP. If Vercel is used through
     "Continue with GitHub", it inherits GitHub's protection, so step 1b covers it; add a passkey
     anyway.
   - **Neon:** sign in with GitHub or Google so it inherits that MFA, or turn on Neon's own 2FA
     if the account uses email/password.
   - **Porkbun:** Account > Security: turn on 2FA (TOTP or WebAuthn). Also enable "API access"
     only if needed, and ask Porkbun for registry lock if it is offered for .com. At least
     confirm `client update prohibited` is not needed (transfer and delete are already locked).
   - **OpenAI:** turn on MFA, and set a monthly hard spend limit on the API project.
   - **Polymarket:** if Jack holds funds, use a hardware wallet or the strongest login option
     offered, separate from the Face-Off accounts.

   Every password should be unique and come from a password manager. Check the email address at
   haveibeenpwned.com and change any reused password.

   *Verify:* each dashboard shows MFA enabled; `gh api user --jq .two_factor_authentication`
   returns `true` with a token that has the `user` scope; recovery codes are stored offline.
2. **Shrink what one stolen account gives an attacker.**
   - GitHub: branch protection on `main`, with no force-push and no deletion. That conflicts with
     Jack pushing directly to main, so at least forbid force-push. Use fine-grained, expiring
     personal access tokens.
   - Vercel: make sure `FACEOFF_BETA_KEYS` and `DATABASE_URL` are stored as **Sensitive**
     variables.
   - Neon: give the site's build a read-only role where possible. This overlaps the
     secrets/least-privilege item.

   *Verify:* settings pages; a test push with `--force` is rejected.
3. **Make the Vercel firewall a deliberate setting, not an accident.**
   - Look at the Firewall tab. If Attack Mode is on, decide whether to keep it, and fix
     `validate_freshness.py`. Options: a WAF bypass rule for a secret header that only the
     workflow sends, or checking `status.json` through a path that skips the challenge rule.
   - Add the one Hobby **WAF rate-limit rule** ([Vercel WAF rate
     limiting](https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting): fixed window,
     keyed on IP or JA4, 1 rule on Hobby). Condition: path starts with `/api/edge_api`. Limit: 30
     requests / 60 s per IP. Action: 429.
   - Record the rule in `ARCHITECTURE.md` under Automation/hosting, because it lives outside the
     repo.

   *Verify:* with a key, send 35 requests in a minute from a browser console. Only one test, and
   it is the owner's own endpoint. Requests 31 to 35 should get 429. The Firewall overview should
   show the rule matching.
4. **Log beta-gate outcomes (small code change, `api/edge_api.py`).**
   - In `answer()`, print one structured line per request to stdout:
     `{"evt":"beta","ok":bool,"label":label|null,"reason":"missing|malformed|unknown"}`.
   - Never print the key or its hash. The label is fine.
   - Hobby keeps logs for 1 hour, so either add a log drain on Pro, or have the future live engine
     (Sub-prompt D) count failures per label/IP in memory and alert on spikes.

   *Verify:* a local run (`python api/edge_api.py --serve`) with a bad key and a good throwaway key
   prints two lines, and neither contains the key.
5. **Key hygiene before Live Edge shows real data.**
   - **Expiry:** change entries to `label:hash:YYYY-MM-DD` and have `allowlist()` drop expired
     ones. Fail closed.
   - **Revoke faster:** per-key revocation still means a redeploy. Write that down in the runbook
     (`a-beta-gating.md`) as the response to a leaked key.
   - **Get the key out of plain `localStorage`:** seal it with the same AES-GCM device vault the
     chat key uses (`template.html:9660-9690`). That stops casual reads; XSS can still use the key
     while the page is open, so the XSS item's CSP fixes matter more.
   - **Changes that go with this:**
     - update the Privacy Policy Section 3 wording and set its dates (`CLAUDE.md`);
     - add an `ARCHITECTURE.md` change-log line.

   *Verify:* an expired throwaway key gets 401 locally; DevTools > Application shows no readable
   key under `faceoff.beta`.
6. **Vault passphrase:**
   - require at least 12 characters (`template.html:10179`);
   - raise PBKDF2 to 600,000 iterations for new seals. Keep reading v1 blobs at 310,000, and
     store `iter` in the blob.

   *Verify:* a short passphrase is refused; an old vault still opens.

Guardrail so this stays fixed: a throwaway check (not a new test, per `CLAUDE.md`) during the
Live Edge sub-prompt that `edge_api.py` has a matching WAF rule documented. The Live Edge plan
already requires caller rate limiting before data ships (`plan.md:154`), so treat that line as a
release blocker for Sub-prompt D.

## Future risk

Planned features that open real credential stuffing: **accounts / paid tier**, **Live Edge for
more testers**, and a **server-side chatbot** (the $5/mo cap in memory becomes a target for cost
abuse once a shared key sits behind it). From day one they must have the following:

- **Don't build passwords yourself.** Use a managed auth provider: passkeys first, email magic
  link or OAuth (Google/Discord) second. Passwords only if unavoidable.
- **If there are passwords:**
  - hash with Argon2id (OWASP: m=19 MiB, t=2, p=1) or scrypt. Never the plain SHA-256 used for
    beta keys;
  - minimum 8 characters (15 for single-factor, under NIST 800-63B-4), a maximum of at least 64,
    and no composition rules;
  - check every new password against **Pwned Passwords** (k-anonymity range API, or a local copy).
- **MFA:** offer passkeys/TOTP to everyone. Require them for anything paid, for admin, and for
  changing email or payout details. Step up on risky logins (new device, new country,
  datacenter IP).
- **Rate limits on every auth endpoint:**
  - login, signup, password reset, magic-link send, MFA verify;
  - limit per account *and* per IP / JA4, with growing delays, not a hard permanent lockout
    (lockout lets anyone lock a victim out). NIST: at most 100 consecutive failures per account;
  - MFA codes: at most about 5 tries per code.
- **Bot protection:** Vercel BotID or Turnstile on signup and login, shown on risk rather than
  always. WAF rules on `/api/auth/*`.
- **No user enumeration:** login, reset and signup give the same response and take the same time
  whether or not the account exists.
- **Sessions:** cookies marked `HttpOnly`, `Secure` and `SameSite=Lax`, not `localStorage`. Rotate
  them on login and end them all on a password change. Show a "your sessions" list.
- **Notifications and logging:**
  - email the user on a new-device login and on MFA or email changes;
  - keep auth event logs for 30+ days (a log drain), with alerts on failure-rate spikes.
- **Payments:** let the processor (Stripe) handle card data. Its account-takeover risk is Jack's
  Stripe login, which goes on the step 1 MFA list.
- **Privacy Policy and Terms** must name the auth provider, the bot-protection vendor, the
  breached-password API and the log retention, in the same change (`CLAUDE.md`).

## Sources

- OWASP Credential Stuffing Prevention Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Credential_Stuffing_Prevention_Cheat_Sheet.html
- OWASP Authentication Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
- OWASP Password Storage Cheat Sheet (Argon2id, PBKDF2 600,000): https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
- NIST SP 800-63B-4 (rate limiting, password rules): https://pages.nist.gov/800-63-4/sp800-63b.html
- OWASP Automated Threats OAT-008 Credential Stuffing: https://owasp.org/www-project-automated-threats-to-web-applications/
- Vercel WAF rate limiting (Hobby: 1 rule, fixed window, IP/JA4): https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting
- Vercel Attack Mode (challenges non-browser clients; allows own Functions/Cron and verified bots): https://vercel.com/docs/vercel-firewall/attack-mode
- Vercel runtime logs retention (Hobby 1 hour): https://vercel.com/docs/logs/runtime
- Mandiant, UNC5537 targets Snowflake customer instances (2024): https://cloud.google.com/blog/topics/threat-intelligence/unc5537-snowflake-data-theft-extortion
- 23andMe credential stuffing (2023), TechCrunch: https://techcrunch.com/2023/12/04/23andme-confirms-hackers-stole-ancestry-data-on-6-9-million-users/
- Have I Been Pwned, Pwned Passwords API: https://haveibeenpwned.com/API/v3#PwnedPasswords
- GitHub, configuring 2FA and passkeys: https://docs.github.com/en/authentication/securing-your-account-with-two-factor-authentication-2fa
- Python `secrets` module: https://docs.python.org/3/library/secrets.html
