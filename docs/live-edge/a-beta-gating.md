# Live Edge, Sub-prompt A: beta gating

Part of the Live Edge plan (model vs Polymarket, pre-match first, in-play later; the
ledger judges everything; nothing user-facing before its gate). This sub-prompt makes beta-only
enforcement real before anything exists to show, and drafts the Terms change
(`terms-draft.md`, not applied).

## Design

- **Who is beta:** whoever holds a beta key the owner issued. The site has no accounts, and
  this adds none: no email, name or login is collected.
- **The allowlist** is the host environment variable `FACEOFF_BETA_KEYS`, as
  `label:sha256-of-key` entries (comma or newline separated). The server never holds a key,
  only its hash; a key is 32 random bytes, so the hash cannot be guessed back. Owner-managed,
  per host: Vercel now, the live engine (Sub-prompt D) later, which imports the same module.
- **No database on the request path.** The plan bans a Neon query per request; the list is
  read from the environment. The cost of that choice: adding or revoking a key takes a
  redeploy (on Vercel, environment changes apply to new deployments).
- **The check** (`api/_beta.py check`): the key comes from `Authorization: Bearer <key>` only,
  never from a query string (access logs would keep it). Its hash is compared with every entry
  in constant time. A missing, malformed, wrong or revoked key, or an empty or missing
  allowlist, is refused: the gate fails closed.
- **The endpoint** `GET /api/oddslog_api` (`api/oddslog_api.py`) answers 401 with no data to anyone
  without a valid key, and the odds log's aggregate summary to a beta key (relayed from the live
  engine; 502 with an `UNAVAILABLE` body when the engine cannot be reached). Until 2026-11-16 the
  key was checked by a placeholder `GET /api/edge_api` that always answered an empty comparison;
  it was retired and the page now checks the key with this request. Responses are `private, no-store` with `Vary: Authorization`,
  so no browser or CDN cache can hand one person's answer to another; browsers may call it
  only from the site's origin (`FACEOFF_SITE_ORIGIN`). `api/_beta.py` starts with an
  underscore so Vercel never serves it as an endpoint.

## The beta page (`#beta`, added 2026-10-26)

`faceoffcs.com/#beta` is linked from nowhere. It shows a key form; the key is sent to
`/api/oddslog_api`, and only a 200 (or the endpoint's own 502 for an accepted key whose odds log
cannot be reached) shows anything ("Connected as a beta tester" and the Odds log panel). A valid key is kept in the browser (`faceoff.beta`, Privacy Policy Section 3)
so the device stays connected; a rejected key is cleared; "Forget this key" removes it. No beta
data is ever in the page's own data: someone who finds `#beta` without a key sees only the form.

## Owner operations

Mint a key for a tester (prints the key once and the allowlist entry):

    python api/_beta.py new alice

Add the printed entry to `FACEOFF_BETA_KEYS` in the Vercel project (Settings > Environment
Variables, Production, as a sensitive variable), then redeploy. Give the key to the tester
privately. To revoke: delete the entry and redeploy. To see which labels a shell's list holds:
`python api/_beta.py list`.

Rotating a tester's key is a revoke plus a new key. Keys do not expire on their own.

## Acceptance (run 2026-10-26, local server, throwaway keys)

| Request | Result |
|---|---|
| no Authorization header | 401, no data |
| a wrong key | 401 |
| a valid key in the query string | 401 |
| a valid key with the Basic scheme | 401 |
| a valid key, Bearer (either header case) | 200, `"edges": []` |
| the same key after its entry was removed | 401 |
| the same key with no allowlist set | 401 |

Headers checked: `Cache-Control: private, no-store`, `Vercel-CDN-Cache-Control: no-store`,
`Vary: Origin, Authorization`, `WWW-Authenticate: Bearer` on 401, preflight allowing only the
`Authorization` header from the site's origin.

## Not done here (later sub-prompts)

- Caller rate limiting: the live endpoint's own limiter belongs to the engine (Sub-prompt D);
  this endpoint returns no data, so it has nothing to protect yet.
- The Terms and Privacy Policy were applied on 2026-10-26 by the owner's decision, pending his lawyers' review (`terms-draft.md`).
