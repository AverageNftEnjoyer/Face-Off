# Security pass 2: the second hacker list (2026-10-28)

A second "hacker reviews a vibe-coded app" list, read from a screenshot of a chat. Each claim was
checked against Face-Off by its own research agent (read-only, at most a few single live requests),
then each real gap was fixed by a fixer agent and reviewed by a manager agent. Today the site has no
accounts, uploads, groups, invites or JWTs, so several claims only matter once the user system is
built; their rules are in [README.md](README.md), "Before the user system ships".

## The claims and the verdicts

| # | Claim (paraphrased) | Verdict for Face-Off | What was done |
|---|---|---|---|
| 1 | CORS is wide open; any origin can call as a logged-in user | Not exposed | `edge_api` sends one fixed origin, never echoed, no credentials; `notes_api` is public data (`*`, no cookies). `header_trust` now also fails a computed origin, `Allow-Credentials`, and `*` on a gated endpoint |
| 2-5 | Uploaded SVGs run script; the file type is trusted from the client and can be spoofed; the browser sniffs HTML out of an "image" | Partly exposed (no uploads, but Liquipedia SVG logos were served from our origin with no script-blocking policy) | `/img/` gets a sandbox CSP (`vercel.json`, `header_trust` rule 9); downloads are kept only when their bytes match their extension (`fetch_assets.image_problem`); `ImageWriter.svg_problem` refuses script, handlers, foreign elements, stylesheet hooks and outside links. Spoofing does not work here: Vercel types files by extension and sends `nosniff` |
| 6 | No rate limiting: brute force, enumeration, spam, DoS | Partly exposed | No visitor request costs Neon or OpenAI money and the beta key is 256-bit, but a flood can use up Vercel's monthly quota. Owner step: a Vercel Firewall rate-limit rule on `/api/` (below) |
| 7 | A missing JWT secret makes every token forgeable | Partly exposed (generalised to every secret) | The AI steps never got `DATABASE_URL`, so the item 08 / 11 spend rows and budget re-read never ran: fixed, and a live run in Actions without it now stops before any call. CI's fallback to the full-access login is closed by the owner's push-day step 2. Everything else fails closed |
| 8 | Any member can delete or invite; admins can remove admins | Not exposed | Only the owner's GitHub account can trigger a write (private repo, no issue-triggered workflow); beta keys are read-only; Neon logins are least-privilege |
| 9-10 | No input length limits; a 50 MB body limit | Partly exposed (our own downloaders) | The API already capped every input and reads no body. Polymarket and the Liquipedia fetcher bypassed `netsafe` and had no cap (a gzip bomb could exhaust a job): both now go through it; netsafe caps the total bytes of every response (16 MB default) and inflates gzip under a cap |
| 11-13 | A profile photo URL is never validated, so XSS | Not exposed (no profiles) | Every data string is escaped and every outside link goes through `extHref`. Hardened: the inlined page data is escaped for `<`, `>`, `&`, U+2028/2029 (`build_viewer.js_json`), markers are filled in one pass, and `page_smoke` parses script ends like a browser and checks image names and slugs |
| 14-15 | 8-character invite codes can be brute-forced | Not exposed | The only secret is the beta key (256-bit, stored hashed, compared in constant time); content-hash names guard public data only. Owner step: Vercel Deployment Protection for old deployment URLs |
| 16 | No pagination; everything loaded into memory | Live site fine; batch growth | `notes_api`'s `limit` is 1-24. The notes snapshot (831 KB, over the 500 KB file rule) is packed to 366 KB with every note identical; the AI logs keep 3 months; `prediction_history` filters in SQL. The ledger's full hash-chain check stays on purpose (it is the tamper check; ~0.1 s today, ~1.3 s at ten years) |
| 17 | A push token left in `auth.ts` lets anyone call the endpoint | Not exposed | Two endpoints only, no hard-coded tokens, no secret ever committed (full history scan). `header_trust` rule 8 now fails any unexpected file under `api/`, and a literal compared against a key or token |
| 18 | Verbose logs record IP addresses | Not exposed | Our code logs only crash tracebacks; they now leave out the exception message too. The Privacy Policy is accurate |
| 19 | Email validation is only an `@` check | Not applicable (no emails collected) | Rule for sign-up in README.md |

## Owner steps (dashboards, no code)

1. **Vercel Firewall, rate limit**: New Rule, path starts with `/api/`, fixed window 60 s, 60
   requests, keyed on IP (and JA4 if offered), action 429. Run it on Log for a day, then Deny.
   Keep Attack Challenge Mode as the incident switch, not always on (it blocks
   `checks/validate_freshness.py` from Actions).
2. **Vercel Deployment Protection** on, so old `*.vercel.app` deployment URLs need a Vercel log-in
   ([12-13-owner-steps.md](12-13-owner-steps.md), 6.2).
3. **Push-day login upgrades** ([README.md](README.md)): step 2 also removes CI's fallback to the
   full-access database login.
4. Optional: confirm in the Vercel dashboard that no Log Drain is set.

## Known limits, left on purpose

- The notes snapshot still grows about 85 KB a year (the notes rules read whole histories and the API
  takes any past date), so it passes 500 KB again in about 1.5 years; a real bound needs per-team
  aggregates in the engine.
- The fetch guardrail catches every normal way to open a connection, not deliberate evasion
  (`__import__`, string-built names). It is a guard against mistakes, not an adversary in the repo.
