# 10. Weak JWT secret (and every secret, token and key Face-Off holds)

**Verdict:** Partly exposed. The classic weak-JWT attack (guessable HMAC secret,
`alg=none`, algorithm confusion, no expiry) is **Not applicable today** — Face-Off signs
and verifies **no** JWTs, cookies or tokens of its own. But the broader "every secret, token
and key" audit the brief asks for finds two real issues: the production database credential
(`DATABASE_URL`) connects as the Neon **database owner** (`neondb_owner`, a superuser-class
role), and the **Neon Data API (PostgREST) is switched on** for the production branch with an
`authenticated` role that already holds full CRUD on every table and **no row-level security** —
a pre-wired token-verifying surface that becomes dangerous the moment accounts/JWKS are added.

**Severity if exploited:** **High.** A leaked `DATABASE_URL` is not read-only scoped data loss —
it is full control of the database (create roles, drop tables, disable the ledger's append-only
triggers). The Data API is the latent-JWT risk: today it verifies nothing (no JWKS), but it is
internet-reachable and one config change away from accepting tokens that can write every table.

---

## In plain English

A "JWT" is a signed token a server hands a logged-in user so the user can prove who they are on
later requests. The signature is made with a secret only the server knows. The classic hack: if
that secret is weak (`secret`, `changeme`, `password`, a short string), an attacker downloads one
token, cracks the secret offline with a tool like hashcat in seconds, and then **mints their own
tokens** — logging in as anyone, including an admin. Related tricks: `alg=none` (a token that says
"no signature, trust me" and some libraries do), and "algorithm confusion" (the server publishes a
public RSA key for verification; the attacker signs a token with HMAC using that public key as the
secret, and a buggy server accepts it).

**Face-Off issues no such tokens.** It has no accounts, no login, no sessions, no signed cookies.
The only credential it checks on an incoming request is a **beta key** (a random bearer string,
not a JWT) on the `/api/edge_api` endpoint, and that is implemented well.

So the live risk is not "someone cracked our JWT." It is the other end of the same subject — **the
keys and credentials Face-Off does hold**:

- The one secret that matters most, `DATABASE_URL`, logs in as the database **owner**. If it ever
  leaks (a workflow log, a mis-set Vercel var, a stolen laptop), the attacker owns the data, not
  just reads it.
- Neon has a feature called the **Data API** that turns the database into a public web API protected
  by JWTs. It is **on** for the production branch. Nobody in the code uses it, no JWT verifier is
  configured, so today it reads nothing — but it is sitting there, and the planned accounts feature
  is exactly what would arm it.

---

## How the attack works

**Weak HMAC secret (the headline attack).** A server signs `HS256` JWTs with a secret `K`. An
attacker who holds any one valid token has `header.payload.signature`; the signature is
`HMAC-SHA256(K, header.payload)`. They feed the token to hashcat mode 16500 and try a wordlist. A
secret like `secret`, `your-256-bit-secret` (the jsonwebtoken docs placeholder), or any dictionary
word falls in under a second. With `K` recovered they forge `{"sub":"admin","role":"admin"}`,
re-sign, and are authenticated as admin. Real incidents: countless bug-bounty reports; the 2018–2023
wave of "JWT secret = `secret`" findings; CVE-2015-9235 and the `alg` family.

**`alg: none`.** The attacker edits the header to `{"alg":"none"}`, strips the signature, and sends
`header.payload.` (trailing dot, empty signature). Libraries that honour the token's own `alg`
without an allow-list accept it unsigned. (`jsonwebtoken` < 4.2.2, `pyjwt` older versions.)

**Algorithm confusion (RS256 → HS256).** The server verifies with an RSA **public** key and an
`RS256`-only intent, but passes the public key bytes into a verify function that picks the algorithm
from the token. The attacker signs an `HS256` token using the *public* key (which is public) as the
HMAC secret; a naive verifier runs `HMAC(publicKey, …)` and it matches. CVE-2016-5431 and the Auth0
2017 write-ups.

**No expiry / no revocation.** A token with no `exp`, or a secret that is never rotated, means one
leaked token or secret is valid forever.

**PostgREST / Data API variant.** Neon's Data API is PostgREST. It reads the JWT, takes a role claim
(here `jwt_role_claim_key = .role`), and `SET ROLE`s to it for the query. Security therefore rests
entirely on (a) which signing keys (JWKS) it trusts and (b) what SQL grants each role has. If the
JWKS is attacker-controllable, or a role has broad grants and no row-level security, a valid token is
a direct `SELECT/INSERT/UPDATE/DELETE` on the tables that role can touch.

---

## Does it apply to Face-Off?

### No Face-Off-signed tokens exist — the classic attack has no target

- Searched the whole tree for JWT / HMAC-signing / signed-cookie code. The only `hmac` import is
  `api/_beta.py:30`, used for **constant-time comparison** (`hmac.compare_digest`), not signing.
- No session cookies, no `Set-Cookie`, no signed state. `document.cookie` appears once
  (`viewer/template.html:6133`) and is unrelated to auth. Browser state is `localStorage` /
  `sessionStorage` / IndexedDB, none of it signed or trusted by any server.
- The site is a static page plus two read-only Python functions (`api/notes_api.py` GET-only,
  `api/edge_api.py` beta-gated). No login flow to forge a token into.

**Conclusion: `alg=none`, weak-HMAC cracking and algorithm confusion have nothing to bite on today.**

### Beta keys — audited, and they are strong

`api/_beta.py` is the one credential checked on an incoming request. It is done right:

- **Generation:** `secrets.token_urlsafe(32)` (`api/_beta.py:87`) — 32 cryptographically random
  bytes = **256 bits** of entropy, URL-safe base64 (43 chars). Not guessable, not enumerable.
- **Storage:** the server never stores the key, only `sha256(key)` hex in the env var
  `FACEOFF_BETA_KEYS` as `label:sha256` entries (`api/_beta.py:45-60`). The key itself lives only in
  the tester's browser (`localStorage "faceoff.beta"`, `viewer/template.html:6016,6023`).
- **Comparison:** constant-time (`hmac.compare_digest`) against **every** entry with no early exit
  (`api/_beta.py:69-81`) — timing does not reveal a near-match.
- **Transport:** `Authorization: Bearer` only, never a query string (`api/_beta.py:14`,
  `api/edge_api.py` responses are `private, no-store, Vary: Authorization`) so keys don't land in
  access logs or shared caches.
- **Fail-closed:** no allowlist, empty allowlist, malformed/wrong/revoked key → `None` → 401
  (`api/edge_api.py:30-33`). Live-confirmed: `GET https://faceoffcs.com/api/edge_api` with no header
  and with a bogus bearer both returned **403** (Vercel/app refusal), never data; headers were
  `Cache-Control: private, no-store`.

**Is unsalted SHA-256 fine here?** **Yes.** Unsalted fast hashing is dangerous only for
*low-entropy* secrets (human passwords), where an attacker precomputes rainbow tables or brute-forces
the small space. A beta key is 256 bits of uniform randomness: there is no dictionary, no rainbow
table, and the preimage space (2^256) is not searchable. A salt would add nothing. The comment at
`api/_beta.py` lines 10-13 states this reasoning correctly. One residual note: SHA-256 of a *known*
input is reversible-by-lookup only if the input is guessable — it isn't. **No change needed.**

Weaknesses of the beta scheme (minor, by design):
- **No expiry** (`docs/live-edge/a-beta-gating.md:49`: "Keys do not expire on their own"). Revocation
  is manual (remove entry + redeploy). Fine for a handful of invited testers; see Fix plan for the
  threshold at which this should change.
- Revoke requires a **redeploy** (the allowlist is an env var, read per request, no DB lookup). A
  deliberate trade-off documented in `docs/live-edge/a-beta-gating.md:12-14`; acceptable at this
  scale.

### Neon credentials — over-privileged (the real finding)

Verified read-only against the live Neon project `FaceOffAnalytics`
(`frosty-sea-57404712`, branch `production` / `br-damp-sea-b5ycasv5`):

- `DATABASE_URL` connects as **`neondb_owner`**. That role is **not** least-privilege: `rolcreaterole`,
  `rolcreatedb`, `rolbypassrls = true`, and it is a member of `neon_superuser` **and** of
  `faceoff_ledger_writer`. It holds DELETE/TRUNCATE on 32 tables. In other words the credential the
  daily refresh, CI, and the Vercel build all use is the database **admin**. The ledger's careful
  append-only design (dedicated `faceoff_ledger_writer` with INSERT/SELECT only,
  `docs/architecture/adr-l4-ledger-store-postgres.md:37`) is reached via `SET LOCAL ROLE`, but the
  underlying connection can `bypassrls` and could disable the very triggers that protect the ledger.
- Password: Neon-generated (`npg_` prefix, 16 chars). Entropy and rotation are Neon-managed; fine.
  Transport is `sslmode=require` **and** `channel_binding=require` over the pooler host — good.
- `.env` holds `DATABASE_URL` locally, is git-ignored (`.gitignore:17`, confirmed by
  `git check-ignore`), and `db/pgconn.py` redacts the URL/password from every error message
  (`db/pgconn.py:78-103`). No DB URL is committed. Good.

### Neon Data API — a live, pre-wired JWT surface nobody uses

`neon data-api get` on the production branch returns **`status: active`**, `db_anon_role: anonymous`,
`db_schemas: [public]`, `jwt_role_claim_key: .role`. This is a PostgREST endpoint on the public
internet. What I verified (read-only):

- **JWKS configured: none** (`/projects/.../jwks` → `{"jwks": []}`). **Neon Auth: not enabled**
  (`/branches/.../auth` → "not enabled"). So PostgREST has no key to verify any `authenticated`
  token — today you **cannot** mint one. Unauthenticated GETs I sent to the Data API base and to
  `/data_files`, `/predictions` returned **400** with empty bodies.
- **Role grants:** `anonymous` has **zero** table privileges (so an anon request can reach PostgREST
  but read nothing). **`authenticated` has `SELECT, INSERT, UPDATE, DELETE` on all 16 public tables**
  — `predictions`, `prediction_ledger`, `market_prices`, `data_files`, `series`, etc. (PostgREST's
  default `GRANT ... TO authenticated`). **Row-level security is enabled on 0 of 14 tables.**

So the state today is *safe but fragile*: the endpoint is exposed, but with no JWKS the only reachable
role (`anonymous`) can read nothing. The danger is entirely latent — **the instant a JWKS/Neon Auth
is added (which the planned accounts feature will do), any valid `authenticated` token = full
read/write to the entire database, with no RLS to contain it.** That is the Data-API form of the
"weak/confused JWT" attack, pre-staged.

### GitHub Actions secrets and token scope — mostly good

- Repo is **private** (`AverageNftEnjoyer/Face-Off`), single collaborator.
- **Default workflow token permission = `read`** (`actions/permissions/workflow`:
  `default_workflow_permissions: "read"`, `can_approve_pull_request_reviews: false`). Least-privilege
  default — good.
- Every workflow sets an explicit `permissions:` block. Write is granted only where needed:
  `daily-refresh.yml`, `live-refresh.yml`, `notes-facts.yml` → `contents: write, issues: write`
  (they commit refreshed images and open tracking issues); `validate.yml` → `actions: write,
  issues: write`; `ci.yml`, `matchup-reads.yml`, `roster-edit.yml`, `ledger-bootstrap.yml` → `read`.
- Secrets: `DATABASE_URL`, `OPENAI_API_KEY`, `VERCEL_DEPLOY_HOOK` (3 repo secrets; names only). No
  secret value is echoed; `notes-facts.yml:16-22` documents masking and the fetcher scrubs anything
  OpenAI-key-shaped from logs/manifests (`collectors/notes_fetch.py:266`).
- `ci.yml` runs on `pull_request`; the comment at `ci.yml:32` correctly notes fork PRs don't receive
  secrets. **No `pull_request_target`** anywhere (the dangerous trigger that gives fork PRs secrets) —
  good.

One supply-chain gap: `actions/permissions` reports `allowed_actions: "all"` and
`sha_pinning_required: false`, and workflows pin third-party actions by **mutable tag**
(`actions/checkout@v5`, `actions/setup-python@v6`, `actions/cache@v5`). A compromised upstream tag
would run inside a job that has `contents: write` **and** `DATABASE_URL` in its env — i.e. it could
exfiltrate the owner DB credential. These are first-party `actions/*`, lower risk, but SHA-pinning is
the standard hardening.

### LLM keys and Discord webhooks — correctly scoped, not Face-Off secrets

- **`OPENAI_API_KEY`** is a GitHub Actions secret used only by the server-side notes pipeline, sent
  only to `api.openai.com` with scrubbing (`collectors/notes_fetch.py:116,286`,
  `collectors/notes_summarize.py:39`). Scoped correctly.
- **Browser chat ("Ask Faceoff")** sends requests straight from the visitor's browser to
  `api.openai.com` / `api.anthropic.com` with the **visitor's own** API key
  (`viewer/template.html:9883-9910`). Face-Off has no server in that path and never sees the key.
  The key and the Discord webhook are sealed client-side with **AES-GCM** via Web Crypto — either a
  non-extractable device key in IndexedDB, or a passphrase-derived key (**PBKDF2, 310 000 rounds,
  SHA-256**) (`viewer/template.html:9618-9700`). This is a genuinely strong design; the only server
  secrets are the three above.
- The **Discord webhook URL** is validated to the real discord.com host and stored in the same vault
  (`viewer/template.html:9633`). It is the visitor's secret, not Face-Off's.

### Git history

Scanned all history for live secret shapes (a Postgres URL with a password, `sk-…`, deploy-hook and
Discord-webhook URLs). All hits are **placeholders, fixtures, or redacted test strings** — e.g.
`tests/test_notes_fetch.py:233` uses a fake `sk-proj-AbC…` to assert the scrubber redacts it, and the
Neon URLs in history are `example.com`/`invalid` docs samples. No real credential is committed. (The
"sk-…" noise is Swedish/English prose like `sk-agree`, not keys.)

---

## Fix plan

Ordered by payoff. None of these fix a live breach; they shrink blast radius and close the latent
Data-API door before accounts arrive.

1. **Disable the Neon Data API if it is unused (highest value, low effort).** Nothing in the repo
   calls PostgREST. Turn it off:
   `neon data-api delete --project-id frosty-sea-57404712 --branch production --database neondb`.
   **Verify:** `neon data-api get …` returns not-active, and an unauthenticated GET to the former URL
   no longer resolves. This removes an internet-facing attack surface entirely. (If it is kept for a
   future feature, instead `REVOKE INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public FROM
   authenticated;` and plan RLS before any JWKS is added — see Future risk.)

2. **Give the refresh/build a least-privilege database role instead of `neondb_owner`.** Create a
   `faceoff_app` login role with exactly the grants the pipeline needs (SELECT/INSERT/UPDATE on the
   data tables, plus the ledger via its existing writer role), **without** `createrole`, `createdb`,
   `bypassrls`, or superuser membership. Put that role's URL in `DATABASE_URL` (Vercel + the 8
   workflows). Keep `neondb_owner` for migrations only, used by hand.
   **Verify:** rerun `db/datasync.py pull` and a CI build with the new URL (both must pass), then
   confirm the role cannot drop a table or disable the ledger triggers (`SET ROLE faceoff_app; DROP
   TABLE …` must error). This is the single biggest reduction in "leaked DB URL" impact.

3. **SHA-pin GitHub Actions and keep the read default.** Replace `@v5`/`@v6` tags with commit SHAs
   (Dependabot can bump them), and consider setting `allowed_actions` to `selected`.
   **Verify:** a CI run still passes with the pinned SHAs; `gh api …/actions/permissions/workflow`
   still shows `default_workflow_permissions: "read"`.

4. **Beta keys: add an expiry/rotation convention before the beta grows past a handful.** Today's "no
   expiry" is acceptable for invited testers. When the list grows, extend the `FACEOFF_BETA_KEYS`
   entry format to `label:sha256:expiry-ISO` and have `_beta.check` reject expired entries (constant
   logic, no DB). **Verify:** a throwaway expired entry returns 401; a current one 200. Document a
   rotation cadence (e.g. rotate every tester key every 90 days) in
   `docs/live-edge/a-beta-gating.md`.

5. **Write a one-page rotation runbook** (`docs/security/rotation.md`): for `DATABASE_URL`
   (Neon → reset password / rotate role, update Vercel + 8 workflow secrets), `OPENAI_API_KEY`
   (OpenAI dashboard → new key → update secret), `VERCEL_DEPLOY_HOOK` (regenerate hook → update
   secret), and beta keys (revoke+mint via `python api/_beta.py new`). The `docs/HANDOFF.md:54` note
   ("Jack's first key was pasted in chat, so it was rotated") shows rotation already happens ad hoc;
   make it a checklist. **Verify:** the runbook's steps each name the exact console/CLI action and the
   place the new value is pasted.

**Guardrail to keep "no weak JWT" true:** there is nothing to add today because no JWT exists. The
guardrail is the rule in Future risk below — enforced at the moment accounts are built, not now.

---

## Future risk

The planned features turn this from "not applicable" into the central risk, so set the rules now:

- **Accounts / sessions / a paid tier.** The instant Face-Off issues its own session tokens, every
  classic attack in this report becomes live. Day-one rules:
  - **Do not hand-roll JWT or signing.** Use a vetted library/provider (Neon Auth / Managed Better
    Auth is already available in this stack) that pins the algorithm server-side.
  - If self-signing: HMAC secret must be **≥ 256 bits from `secrets.token_bytes(32)`**, stored only
    as an env secret, **never** a literal in code or a guessable string. **Pin `algorithms=["HS256"]`
    (or RS256) explicitly** on verify — never trust the token's own `alg`; this kills `alg=none` and
    RS256→HS256 confusion. Short `exp` (minutes–hours) + refresh tokens + a revocation list.
  - Rotate signing secrets on a schedule and support two live keys (current + previous) so rotation
    doesn't log everyone out.
- **Neon Data API + accounts (the specific trap).** If accounts are built on Neon Auth, a JWKS gets
  added and the **already-granted `authenticated` CRUD on every table goes live**. Before that day:
  (a) revoke blanket write grants from `authenticated`, (b) enable **row-level security** on every
  table that holds user or market data (currently 0/14 have it), (c) expose only the specific
  views/tables the client needs. Treat the Data API as off-by-default and opt a table in, not out.
- **Live Edge expansion.** As `/api/edge_api` starts returning real market/+EV data, the beta key
  becomes a key that protects something valuable, not an empty `[]`. Then the "no expiry" gap in Fix
  step 4 matters — ship expiry/rotation before the endpoint carries data.
- **Chatbot.** Keep the current design (visitor's own key, client-side AES-GCM vault, no server-side
  key). If a server-side shared LLM key is ever introduced for a hosted chat, it becomes a Face-Off
  secret that needs the same env-secret + rotation handling as `OPENAI_API_KEY`, plus a per-user rate
  limit so one visitor can't burn the shared key (ties to the $5/mo cap in the chatbot plan).

---

## Sources

- OWASP JSON Web Token Cheat Sheet — https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_for_Java_Cheat_Sheet.html
- OWASP Authentication / Secrets Management Cheat Sheets — https://cheatsheetseries.owasp.org/
- PortSwigger Web Security Academy, "JWT attacks" (alg=none, weak secret, algorithm confusion) — https://portswigger.net/web-security/jwt
- hashcat mode 16500 (JWT HS256 cracking) — https://hashcat.net/wiki/doku.php?id=example_hashes
- CVE-2015-9235 / CVE-2016-5431 (JWT `alg` confusion family) — https://nvd.nist.gov/
- PostgREST authentication & roles (JWT role claim, anon vs authenticated) — https://postgrest.org/en/stable/references/auth.html
- Neon Data API (PostgREST on a branch) — https://neon.tech/docs/data-api/get-started
- Neon Auth / JWKS — https://neon.tech/docs/neon-auth/
- GitHub: Security hardening for Actions; GITHUB_TOKEN permissions; pinning actions to a full-length SHA — https://docs.github.com/en/actions/security-guides/security-hardening-for-github-actions
- Python `secrets` module (token_urlsafe, compare_digest) — https://docs.python.org/3/library/secrets.html
- Repo evidence: `api/_beta.py`, `api/edge_api.py`, `viewer/template.html` (lines cited above),
  `db/pgconn.py`, `.github/workflows/*.yml`, `docs/live-edge/a-beta-gating.md`, `docs/HANDOFF.md`;
  live read-only checks against `https://faceoffcs.com` and the Neon project `FaceOffAnalytics`.
