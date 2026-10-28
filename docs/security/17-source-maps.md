# 17. Source maps (and what the shipped page reveals)

**Verdict:** Not exposed (but must stay that way). No source maps, no bundler, no secrets, no
tokens and no private endpoints are in the shipped page or the lazy files, checked on both the
local build and the live page. The page's JavaScript is fully readable, comments included,
because it is written by hand and inlined as-is. That is fine today: nothing in it is secret.

**Severity if exploited:** Low today. The readable code shows only how the site works, and the
real gates are on the server. It would be **High to Critical** if a server-side key (OpenAI,
Neon, a beta allowlist, a Polymarket or Discord credential) were ever written into
`viewer/template.html` or the data bundle, because every visitor downloads the whole page.

## In plain English

Big JavaScript apps are "minified" (squashed into unreadable code) before they ship. Many
build tools also publish a **source map**, a `.map` file that turns the squashed code back into
the original source, comments included. If that file goes public, anyone can read the original
code. Attackers look for:

- **hard-coded secrets**, such as API keys or database passwords a developer pasted into front-end code;
- **hidden endpoints**, such as admin URLs, debug switches and unreleased features;
- **developer notes**, such as TODOs that say "this check is not done yet".

Face-Off has no build tool and no minifier. `viewer/build_viewer.py` pastes the hand-written
`viewer/template.html` and the data into one `index.html`. So there is no source map to leak,
but there is also nothing to unscramble: the page *is* the source, comments and all. For a
static site that is normal and acceptable. The rule that matters is simple: **anything in the
page is public, forever, to everyone.** The page must never hold a secret, and it must never be
the only thing between a visitor and a paid or private feature.

## How the attack works

1. The attacker opens the page (View Source or DevTools) and lists every script.
2. For each script, they look for a `//# sourceMappingURL=...` comment or a `SourceMap` header,
   or they simply try `<script>.js.map`. If the map loads, DevTools rebuilds the original file tree.
3. They grep the code for key formats (`sk-`, `sk-ant-`, `AKIA`, `AIza`, `ghp_`, `eyJ` JWTs,
   `postgres://`), for internal hostnames, `/api/` and `/admin` paths, `debug`/`?flag=` switches,
   and for client-side checks such as `if (isBeta)` that unlock features with no server check behind them.
4. They use what they find: call the hidden endpoint, flip the flag, or spend the leaked key.

Real cases:
- **Claude Code npm package (March 2026).** Version 2.1.88 shipped a `.map` file that pointed to
  a zip of the original TypeScript (about 512k lines). This was a packaging mistake, not a hack.
  Reported scope: source code only, no credentials.
- **Apple App Store web front end (2025).** Production source maps exposed the original front-end
  source. Escape.tech's write-up says it finds the same problem in most organisations it scans
  (that figure comes from the vendor's own marketing).
- **GETTR.** Exposed source maps revealed an undocumented password-change endpoint and
  hard-coded API keys (cited in the Cyber Sierra write-up).
- OWASP WSTG-INFO-05 ("Review Webpage Content for Information Leakage") covers the same review:
  comments, metadata, JavaScript and source maps.

## Does it apply to Face-Off?

### How the page is built and served

- `vercel.json:6` `"outputDirectory": "public"`: Vercel serves only `public/`. `public/` is
  gitignored (`.gitignore:48`) and is produced by `scripts/vercel-build.sh:2`
  (`build_viewer.py`, `context_export.py`, `sim_build.py`, `write_status.py`). Source files
  (`viewer/`, `docs/`, `data/`, `api/*.py`) are never in the output folder. The data bundle
  (`viewer/data-bundle.json`) is gitignored (`.gitignore:53`) and not served.
- There is no bundler and no minifier. `build_viewer.py` fills placeholders in
  `viewer/template.html` and writes the result. No step strips comments.
- `viewer/build_viewer.py` and `viewer/build_bundle.py` read no secret environment variables.
  The only `os.environ` reads are `FACEOFF_GENERATED_AT` (`build_bundle.py:66`), the veto cache
  switches (`build_viewer.py:310,321`) and `GITHUB_ACTIONS` (`build_viewer.py:1145`). The Vercel
  build does have `DATABASE_URL` (for `db/datasync.py pull`), but nothing copies it into the output.
- The GitHub repo is **private** (`gh repo view`: `"visibility":"PRIVATE"`), so the page is the
  only public copy of the front-end source.

### Scan of the shipped output

I scanned `out/index.html` (built 2026-10-26 23:03, after the last template commit, 4.2 MB), all
1,207 text files under `out/` (`pairs/`, `notes/`, `ctx/`), `public/status.json`, and the
**live page**.

| Check | Result |
|---|---|
| `sourceMappingURL` / `sourceURL=` / any `.map` file | 0 / 0 / none in `out/` |
| Key formats: `sk-…`, `sk-ant-`, `AKIA…`, `AIza…`, `ghp_`/`github_pat_`, `xox?-`, JWT `eyJ…eyJ`, `-----BEGIN` | 0 |
| `postgres://`, `neon.tech`, `DATABASE_URL`, `FACEOFF_*`, `VERCEL_*`, `process.env` | 0 |
| A real Discord webhook URL (`discord.com/api/webhooks/<digits>`) | 0 (only the placeholder text) |
| `TODO` / `FIXME` / `XXX` / `HACK` / `console.log` / `debug` | 0 |
| Email addresses | one only: the public contact `faceoffanalytics@gmail.com` (Terms) |
| External script | one: `/_vercel/insights/script.js` (first-party Vercel Analytics) |
| Hosts named in code | `api.anthropic.com`, `api.openai.com`, `discord.com`, Google Fonts, `hltv.org`, `youtu.be`, `127.0.0.1` |
| Comments | 407 `//` lines + 101 `/* */` blocks in the main script (~49 KB), 285 CSS comments, 1 HTML comment |

### Live checks (www.faceoffcs.com; 28 requests in total)

- `GET https://faceoffcs.com/` returned `403`, `X-Vercel-Mitigated: challenge` (Vercel's bot
  challenge blocks curl on the apex domain).
- `GET https://www.faceoffcs.com/` returned `200`, `Content-Encoding: br`, `X-Vercel-Cache: HIT`,
  4,271,805 bytes. The same scan on it found the same result: no maps, no keys, no env names,
  the same 407/101 comment counts and the same host list.
- `/index.html.map` and `/index.js.map` returned 404. `/data-bundle.json`, `/.git/config` and
  `/vercel.json` also returned 404.
- `/viewer/template.html` returned `308` to `/viewer/template` (cleanUrls), which returned 404.
- `/api/_beta.py` returned `308` to `/api/_beta`, which returned 404. The underscore helper is not
  served, as `api/_beta.py:3-4` intends.
- `/_src` and `/_logs` returned `307` to `vercel.com/deployments/.../source`, which returned
  `302` to `vercel.com/login`. The deployment's source and build logs need a Vercel login.

### What the readable code reveals, and why each item is fine

1. **Internal file and doc names in comments.** 19 module names (for example `api/_beta.py`,
   `predictor.py`, `walkforward.py`, `collectors/notes_summarize.py`) and 3 doc paths
   (`docs/site/bundle-schema.md`, `docs/site/notes-contracts.md`,
   `docs/fixes/fix-map-data-provenance.md`). These give an attacker a rough map of a private
   repo, but no access to it. Minor.
2. **The beta endpoint** (`viewer/template.html:6011-6023`). The comment says "Nothing beta is
   in this page's data". The page sends `Authorization: Bearer <key>` to `/api/edge_api` and
   shows whatever comes back. The gate is on the server: `api/_beta.py:66-78` (SHA-256 with a
   constant-time compare against `FACEOFF_BETA_KEYS`) and `api/edge_api.py:31-35` (401 with no
   data). Knowing the URL gives nothing. The `#beta` page is also named in the Terms.
   **This is the right pattern.**
3. **Dev override `?notesapi=`** (`viewer/template.html:7312-7315`). It only accepts
   `http://127.0.0.1` or `http://localhost` (the regex is checked before use). It cannot point
   the page at an attacker's server. Safe.
4. **"Ask Faceoff" chat, dormant.** The button ships with `hidden`
   (`viewer/template.html:4068`) and no code ever un-hides it. A curious visitor can un-hide it
   in DevTools. It is bring-your-own-key: the visitor's own key goes straight from their browser
   to Anthropic or OpenAI (`viewer/template.html:9884-9911`, with
   `anthropic-dangerous-direct-browser-access`). That key is stored AES-GCM-sealed in their
   browser (`viewer/template.html:9626`, vault). No key of Jack's is involved, so un-hiding the
   chat costs Jack nothing. The Privacy Policy already describes this flow.
5. **Discord webhook alert settings** (`viewer/template.html:4159, 9633`). The page holds only a
   regex and a placeholder. A visitor's own webhook is stored sealed in their browser. Fine.
6. **Notes model name.** The inlined `NOTES` data names `"model":"gpt-5-mini"` (it comes from
   `collectors/notes_summarize.py:91`). The OpenAI key itself is used only in GitHub Actions and
   never reaches the page. Harmless.
7. **Model data** (`DATA.report.models`, `track`, `rflags`, calibration fields). This is the
   product, shown on purpose. No ledger internals, Polymarket research or edge figures are in
   the page ("Polymarket" appears only in the Terms text).
8. **Infrastructure-by-name comment** (`viewer/template.html:4020-4022`): "The script 404s
   until Web Analytics is enabled". Harmless.

What I could not verify: the Vercel project setting "Build Logs and Source Protection" directly
(it is a dashboard toggle). The `/_src` redirect to a login suggests it is on. I also did not
scan the git history; another item covers secrets in the repository.

Side finding for the item on headers and hosting: the apex `faceoffcs.com` serves a bot
challenge, while `www.faceoffcs.com` serves the page directly with a `200` and no redirect to
one canonical host. It does not affect this item.

## Fix plan

Nothing needs fixing today. These are the guardrails that keep it that way, in order of value:

1. **Scan the shipped output in the build, and fail on a leak.** Add a stdlib check, for
   example `checks/public_leak.py <dir>`, and run it in `scripts/vercel-build.sh` right after
   `write_status.py`, in `ci.yml`'s site build and in `.githooks/pre-push`. It walks every file
   in `public/` (or the temp out dir) and fails on:
   - any key pattern from the table above, `postgres(ql)://`, `sourceMappingURL`, or a file
     ending `.map`, `.py`, `.env`, `.md`, `.sql`, `.pem` or `.key`;
   - **the literal value of any secret environment variable present at build time.** Read
     `DATABASE_URL`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `FACEOFF_BETA_KEYS` and any other
     names in a fixed list. Skip values shorter than 12 characters. Search the output bytes for
     each value, and on a hit print only the variable *name* and the file, never the value.
     On Vercel, where `DATABASE_URL` exists during the build, this is the strongest possible
     test that no secret was copied into the page.

   Verify: run it on `out/` (it should pass). Then, in scratch only, plant a fake
   `sk-ant-xxxxxxxxxxxxxxxxxxxxxxxx` in a copy of the page and run it again (it should fail
   with the file name). Register the new script in `ARCHITECTURE.md` (module map and Automation).
2. **Write the rule down where it is enforced.** Add one line under Conventions in `CLAUDE.md`
   and in `ARCHITECTURE.md`:
   > Everything in `viewer/template.html` and the bundle is public. Server keys live only in
   > `api/` (Vercel env) or Actions secrets. A gated feature is gated by an `api/` check, never by
   > page code or hidden markup.

   Verify: review it.
3. **Leave the comments in.** Stripping comments with regex from 10k lines of hand-written JS
   risks breaking strings and regexes, and it hides nothing a determined reader cannot work out.
   The 49 KB is about 1% of the page (less after brotli). Optionally, when touching those lines
   anyway, drop the `docs/...` path and `*.py` name references from comments (cosmetic, low value).
4. **Keep the dev override pinned to localhost.** If more `?param=` switches are ever added, each
   must accept only localhost values, or must not exist in production. The proposed
   `public_leak.py` could also flag any new `URLSearchParams(...).get(` name that is not on an allowlist.
5. **Confirm in the Vercel dashboard** (Project, Settings, General/Security) that "Build Logs and
   Source Protection" is on. Verify: `curl -I https://www.faceoffcs.com/_src` ends at a Vercel login page.

## Future risk

- **Chatbot on Jack's key (the deferred plan, $5/mo cap).** This is the largest future risk for
  this item. The provider key must sit in an `api/` function's environment, and the page must
  call `/api/...`, never `api.openai.com` with Jack's key. Today's BYOK code path
  (`template.html:9884`) must never be "pre-filled" with an owner key. The cap, the rate limit
  and the system prompt must be enforced in the function, because anything in the page can be
  edited by the visitor.
- **Paid tier / accounts.** Premium data must not be in `DATA` or in an unguarded lazy file
  with `display:none` or an `if (paid)` check, since anyone can read it. Paid content must be
  served by an `api/` function after a session check. A lazy file under a hashed folder is
  unguessable only until someone reads the index in `DATA`, which is public. Auth client config
  (for example a publishable Neon Auth or Stripe key) is fine in the page. Secret or service
  keys never are.
- **Live Edge.** Keep the current pattern: the page holds no edge data, and `/api/edge_api`
  returns it only to a valid beta key. Never pre-render model-vs-market gaps into the page or a
  public lazy file "for speed".
- **Adding a bundler or framework later** (Vite, Next, esbuild). Turn production source maps off
  (`build.sourcemap: false`, `productionBrowserSourceMaps: false`), or upload them privately to an
  error tracker and delete them from the output. The check in step 1 catches a `.map` file that
  slips through.
- **Any `NEXT_PUBLIC_` / `VITE_` style variable** is compiled into the page by design. Only
  values meant to be public may use those prefixes.

## Sources

- OWASP WSTG-INFO-05, Review Webpage Content for Information Leakage: https://owasp.org/www-project-web-security-testing-guide/latest/4-Web_Application_Security_Testing/01-Information_Gathering/05-Review_Web_Page_Content_for_Information_Leakage
- OWASP Secrets Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
- MDN, Source map: https://developer.mozilla.org/en-US/docs/Glossary/Source_map
- Escape.tech, Apple's App Store Source Map Leak: https://escape.tech/blog/apple-app-store-source-map-leak/
- Cyber Sierra, Are You Leaking Secrets Through React Source Maps? (GETTR case): https://www.cybersierra.co/blog/secure-react-source-maps
- Claude Code source map leak analysis (March 2026): https://noqta.tn/en/blog/claude-code-source-map-leak-analysis-2026
- DevOps Daily, Claude Code source leaked via npm source maps: https://devops-daily.pages.dev/posts/claude-code-source-leak-what-devops-engineers-should-learn
- Vercel docs, Build Logs and Source Protection: https://vercel.com/docs/projects/overview

## Resolution (2026-10-28)

**Status: fixed (guardrail in place; nothing was exposed).**

What was already covered (item 2, `checks/public_files.py` + `checks/secret_scan.py`), which
runs at the end of the Vercel build, in `ci.yml` and in the pre-push hook:
- Fix plan step 1, files: only allowlisted site files may be published (`index.html`,
  `status.json`, images/fonts under `img/`, JSON under `pairs/`, `notes/`, `ctx/`, `sim/`), so a
  `.map`, `.py`, `.env`, `.md`, `.sql`, `.pem` or `.key` file already fails the build, as does any
  dot-file or dot-folder.
- Fix plan step 1, keys: `secret_scan.PATTERNS` (Postgres URL with password, Neon `npg_`,
  `sk-`/`sk-ant-`/`sk-proj-`, GitHub tokens, `AKIA`, private keys, Discord webhooks, Vercel
  deploy hooks) and the literal value of every secret env var present at build time
  (`DATABASE_URL` and its password alone, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `FACEOFF_BETA_KEYS`, ...), printing only the variable name.

What was added for this item (`checks/public_files.py`, new `page_leaks`, rule 5 in the
docstring), on every published `.html` and `.json` file:
- a `//# sourceMappingURL=` / `//# sourceURL=` (or `/*# ... */`, `//@`) reference fails;
- a `debugger;` statement in the page fails;
- browser-side key shapes the commit scan lacks (`PAGE_KEYS`): JWT (`eyJ..eyJ..`), Google API
  key (`AIza` + 35), Stripe secret/restricted key (`sk_live_`/`rk_live_`/`_test_`), Slack token
  (`xox?-`);
- every URL query switch the page reads (`URLSearchParams(...).get/has/getAll("name")`) must be
  in `QUERY_SWITCHES` (today only `notesapi`, the localhost-pinned dev override), so a new
  `?flag=` switch is reviewed before it ships (Fix plan step 4).

Verification (actual results):
- Rebuilt: `build_bundle.py`, `build_viewer.py out/index.html` (4,269,664 bytes, gzip -9
  899,365), `page_smoke.py`: OK. `python checks/public_files.py out`: OK, 1,739 files, 3.3 s.
- Planted, in a scratch copy only: a `sourceMappingURL`, a `sourceURL` inside a lazy JSON, an
  `app.js.map` file, `debugger;`, a `?admin` switch, a fake JWT, Google, Stripe, Slack and
  `sk-ant-` key. The check failed with 10 problems, one per plant, each with file and line;
  `?notesapi`, `el.debugger` and `my_debugger` were correctly not flagged. Scratch deleted.
- `python -m unittest discover -s tests`: 180 tests OK (6 skipped).
- Live page (`https://faceoffcs.com/`, 200, 4,259,768 bytes; 9 requests in total) and the new
  `out/index.html`, same scan: 0 `sourceMappingURL` / `sourceURL` / `.map` references, 0 key
  shapes (all `secret_scan` and `PAGE_KEYS` patterns), 0 `postgres://`, `neon.tech`,
  `DATABASE_URL`, `FACEOFF_*`, `VERCEL_*`, `process.env`, 0 `TODO`/`FIXME`/`XXX`/`HACK`,
  `console.log`, `debugger`, `debug`; no gated Live Edge field. `api.openai.com` /
  `api.anthropic.com` no longer appear (the BYOK chat was removed in b4bc9b0). Only external-looking
  script: `/_vercel/insights/script.js` (first party). Only email: the public contact. `/api/`
  paths named: `/api/edge_api` (gated by `_beta.check` on the server), `/api/notes_api`
  (public notes), and `discord.com/api/webhooks/...` as an input placeholder.
  `/index.html.map`, `/index.js.map`, `/status.json.map`: 404. `/_src`: 307 to
  `vercel.com/deployments/.../source` (Vercel login).

What a visitor can read today: the whole hand-written page script and CSS, comments included
(file and doc names such as `api/notes_api.py`, 5 `docs/...` paths), the public model data, the
`/api/edge_api` and `/api/notes_api` URLs and the `?notesapi=` localhost override. None of it is
a secret or a gate.

Deliberately not done:
- Comments are not stripped (Fix plan step 3: risky regex surgery on hand-written JS, hides
  nothing). No template edit was needed.
- No new script `checks/public_leak.py`: the existing `public_files.py` already runs in all three
  places, so the new checks went into it (no new workflow step, no extra Actions minutes).
- `PAGE_KEYS` stay in `public_files.py` rather than `secret_scan.PATTERNS`, since only the
  published-output check was in scope; moving them into `secret_scan` later would also cover commits.

For Jack: confirm in the Vercel dashboard (Project, Settings, Security) that "Build Logs and
Source Protection" is on (`/_src` redirects to a Vercel login, which suggests it is). The rule
"everything in the page is public; server keys only in `api/` env or Actions secrets; gates only
in `api/`" is proposed for CLAUDE.md / ARCHITECTURE.md (Fix plan step 2).
