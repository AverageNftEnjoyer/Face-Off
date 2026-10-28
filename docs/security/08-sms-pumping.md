# 08. SMS pumping (and "denial of wallet" in general)

**Verdict:** Partly exposed. There is no SMS, email or OTP today, so classic SMS pumping does not apply. The wider version of the attack does apply: a stranger makes requests and the owner pays per request or per run. Face-Off's paid services are OpenAI, Vercel, Neon and GitHub Actions. Its code-side caps are good. Behind them, the only hard ceiling confirmed on the provider side is Neon's (it comes from fixed compute size, not a spending limit). GitHub Actions has no spending limit (Jack's decision, 2026-10-26). I could not verify whether OpenAI or Vercel have a hard limit set.

**Severity if exploited:** Medium. No visitor-facing endpoint spends money on an LLM, SMS or email. The worst realistic cases are (a) a leaked `OPENAI_API_KEY` used outside our scripts, where only OpenAI's own limit could stop it, and (b) bandwidth or invocation floods on Vercel if the project is on Pro without "pause" spend management. Both cost money. Neither exposes data.

---

## In plain English

**SMS pumping.** A site sends a text message, for example a login code. The site pays a few cents per message. Attackers rent premium-rate phone numbers, or partner with a crooked phone carrier that pays them a share of each message it delivers. Then they make the site send thousands of codes to those numbers. Every request fails as a login, but the attacker is paid per message and the site gets the bill. Twitter/X said it lost about $60M a year this way.

**Denial of wallet** is the general version: any button or URL that costs the owner money each time it is used. Examples are an AI chat on your key, an email send, a paid API call, a serverless function run or a large download. If anyone can press it in a loop, they can run up your bill. They do not need to break in.

**For Face-Off today:**
- Visitors cannot make you pay for AI. The site's "Ask Faceoff" chat runs on the **visitor's own** API key, sent from their browser straight to OpenAI or Anthropic.
- Discord alerts go to the **visitor's own** webhook.
- Your OpenAI key is used only by your scheduled GitHub jobs, which have monthly budgets in code.

What remains:
1. Those budgets are estimates the code keeps for itself. If the key leaked, or the bookkeeping slipped, only OpenAI's own spend limit would stop the bill, and I could not confirm one is set.
2. Vercel bills, or blocks the site, for page downloads and function calls. Whether a flood costs money or just takes the site offline depends on the plan and spend settings, which I could not see.
3. GitHub Actions minutes have no spending limit. The site's own schedules already seem to use about twice the free allowance (numbers below).

---

## How the attack works

**SMS pumping / International Revenue Share Fraud (IRSF).**
1. The attacker obtains number ranges that earn termination fees. These are premium-rate or "revenue share" numbers, often in small-country ranges, sometimes through a complicit carrier.
2. The attacker finds an endpoint that sends an SMS to a number it is given and has no per-number, per-IP or per-country limit. Typical ones are sign-up OTP, "resend code", password reset, "text me the app link" and 2FA.
3. A script calls that endpoint thousands of times with those numbers. Each SMS costs the site $0.05 to $1 or more, and the carrier shares the fee with the attacker.
4. The site pays even though no account is ever created. OWASP API4:2023 uses exactly this case as its example: a reset-by-SMS flow scripted "tens of thousands of times" at $0.05 per message.

**Real cases.** Elon Musk said in December 2022 that Twitter lost about $60M a year to "dishonest telcos" pumping 2FA SMS (X never formally confirmed the figure). Twitter then limited SMS 2FA to paid accounts. Twilio built Verify Fraud Guard for this attack and Group-IB has documented it.

**The same mechanism with other meters (denial of wallet).** These are all OWASP API4:2023 "Unrestricted Resource Consumption":
- **LLM calls.** A public chat or summary endpoint on the owner's key. Each request costs tokens, and with web search a fixed fee per search on top. An exposed key is worse: attackers resell LLM access on stolen keys ("LLMjacking").
- **Serverless invocations and CPU.** Each request to a function is billed. Attackers bypass the CDN cache by adding a random query parameter to every URL, so each request runs the function.
- **Bandwidth.** Downloading a large page in a loop from many IPs.
- **Build or CI minutes.** A leaked deploy hook or CI trigger, or a schedule that runs too often.
- **Database compute and egress.** Each request wakes the database or reads a lot of data.

OWASP's mitigation list: rate-limit every metered operation; cap the size and cost of each operation; and "configure spending limits for all service providers and API integrations; when setting spending limits is not possible, billing alerts should be configured instead."

---

## Does it apply to Face-Off?

### 1. SMS, email, OTP: none exist
- A search of all code outside `data/`, `out/` and `public/` for SMS and email providers (Twilio, SendGrid, SES, Resend, `smtplib`) found nothing. There are no accounts, no sign-up and no password reset.
- Notifications are browser notifications and the visitor's own Discord webhook (below).
- **Not exposed today.**

### 2. LLM calls on the owner's key: only in scheduled jobs, with budgets in code

| Spender | Where | Who triggers it | Code caps |
|---|---|---|---|
| Fact fetch (gpt-5-nano + web_search) | `collectors/notes_fetch.py` (API URL at :116; key read at :621) | `notes-facts.yml` daily 06:47 UTC cron (`notes-facts.yml:31`), plus "Run workflow" | One call per team per 24 h (`TEAM_TTL_HOURS`, :121); `--max-calls 10` (:123); `max_tool_calls` 2 and `max_output_tokens` 6000 per call (:126-127); **monthly budget** `FACEOFF_NOTES_BUDGET_USD`, default $1.00 (:125). The worst case of the next call (`worst_call_usd`, :487) is reserved before each call (:513-525) |
| Match reads and recaps (gpt-5-mini, no tools) | `collectors/notes_summarize.py` | `notes-facts.yml:107`, `daily-refresh.yml:173` (`--missing-only --max-calls 8`, up to 5 runs a day), `matchup-reads.yml:86` (manual) | **Monthly budget** `FACEOFF_SUMMARY_BUDGET_USD`, default $10 (:87, :521). The worst call (16k in / 6k out, :88-89) is reserved before each call (:565). Max calls per run (:563) |

The key exists only as the GitHub secret `OPENAI_API_KEY`, used at `notes-facts.yml:86,101`, `matchup-reads.yml:78` and `daily-refresh.yml:170`. It is never in the page or in a Vercel function. The `vercel.json` functions do not get it, and `api/` has no LLM code.

These are good controls. What is not safe:

- **(a) The budget is only bookkeeping.** It sums `est_cost_usd` from `data/notes_manifest_log.jsonl` and `data/notes_summary_log.jsonl`, using hand-copied price constants (`notes_fetch.py:110-112`, `notes_summarize.py:92-93`). It cannot stop anyone using the key outside these scripts. A leaked key is limited only by OpenAI's own project or org hard limit. I could not see the OpenAI dashboard, so it is **unverified whether a hard limit is set**. OpenAI's "budget" in the UI used to be an email alert only. A real cap needs "Enforce a hard limit" under Project settings > Limits.
- **(b) A model override is priced as the default model.** `FACEOFF_SUMMARY_MODEL` / `FACEOFF_NOTES_MODEL` (`notes_summarize.py:525`, `notes_fetch.py:618`) can pick any model, but cost is always computed with the default model's prices. The docstring admits it (`notes_summarize.py:35`). Setting the repository variable to a model 5 to 10 times more expensive would make the $10 cap a real $50 to $100.
- **(c) Two workflows write the same ledger without a shared lock.** `daily-refresh.yml` (concurrency group `daily-refresh`) and `notes-facts.yml` (group `notes-facts`) both run `notes_summarize.py`, so both append to `notes_summary_log.jsonl` and can run at the same time. When both push, `datasync push` compare-and-set skips the losing file with a warning (exit 3, `notes-facts.yml:117-119`; `db/datasync.py` push docstring). That run's spend then never reaches the ledger, so the month's total undercounts. Today each call is about $0.008, so the error is cents, but the cap can be passed silently.
- **(d) The manual run can raise the cap.** The `matchup-reads.yml` "budget" input (:27, :80) raises it for one run. This is acceptable: only people with write access to the private repo can press "Run workflow".

### 3. The in-browser chat "Ask Faceoff": the visitor's key, not the owner's
- `viewer/template.html:9617-9623`: "The chat sends one request straight to the LLM provider the visitor chose, with their own key; this site has no server and sees neither."
- The key is entered in Settings (`template.html:4114-4117`). It is sealed with AES-GCM in the visitor's browser (:9647-9700) and sent only as `x-api-key` / `Authorization` in the visitor's own `fetch` to `api.anthropic.com/v1/messages` or `api.openai.com/v1/chat/completions` (:9886-9910). Replies are capped at 700 or 1600 tokens (:9891, :9910).
- Grep for `sk-`, `sk-ant-`, `OPENAI` and `ANTHROPIC` in the template found no owner key.
- **Not a denial-of-wallet risk to Jack.** A visitor can only spend their own money. Other agents cover the separate question of a malicious page stealing that key from the browser (XSS and storage items).

### 4. Discord webhooks: the visitor's own
- The URL is typed by the visitor (`template.html:4157-4159`), checked against `DISCORD_RE` (:9631), and posted from the visitor's browser (:10212). Discord webhooks are free.
- **No owner cost.** The only abuse would be a visitor spamming their own channel.

### 5. Polymarket: free, with bounded request counts
- No API key is needed (`edge/polymarket.py:7-8, :42-43`). Requests use 3 tries with backoff (:47, :64-78) and at most 5 event pages (:48). Closing windows are capped at 40 markets per pass (`edge/market_record.py:75`, worst case about 86 requests).
- The recorder runs only inside GitHub jobs (`live-refresh.yml:157-164` with a 4-minute step timeout, and `daily-refresh.yml:309-315`).
- **No per-request money.** Its only cost is Actions minutes and Neon writes.

### 6. Serverless functions anyone can call (Vercel)
- `api/notes_api.py` is public GET. It reads a JSON snapshot bundled with the function (`vercel.json` `includeFiles`). It makes **no database, LLM or paid API call** (whole file). It is bounded by `maxDuration: 10` (`vercel.json`), parameters of at most 80 characters (`notes_api.py:50, :102-110`), and a 512-entry in-instance LRU (:51).
  - Good: 200 responses are CDN-cached for a day (`CACHE_OK`, :57). Errors are cached for 5 minutes or not at all.
  - Gap: the CDN cache key is the full URL. Unknown parameters are ignored, not rejected (`_answer` reads only known keys, :120-156). So `...&a=X&b=Y&r=<random>` misses the cache every time and runs the function each time: classic cache busting. Each run costs one invocation plus a few ms of CPU.
  - `_load_remote` (:74-84) makes the function fetch its own deployment once per cold instance, and only when the bundled snapshot is missing. That is negligible.
- `api/edge_api.py` returns 401 without a beta key. It does no DB or network work (`edge_api.py:31-35`; `_beta.py:15-17`: "the plan bans a Neon query per request"). It is cheap per call but still an invocation, and responses are no-store (:49-50), so every call runs the function.
- **Neon is not reachable by visitors.** No function imports `pgconn` or `psycopg`, which confirms `docs/HANDOFF.md`: "Visitors never touch Neon".
- **Cost model.** These figures come from third-party summaries of 2026 Vercel pricing. Check them at vercel.com/pricing.
  - Hobby has hard caps: about 1M invocations, 4 h Active CPU and 100 GB transfer a month. A flood **takes the site offline until the month resets**. That is denial of service, not a bill.
  - Pro bills overage: about $0.60 per 1M invocations, $0.128 per CPU-hour and **$0.15/GB transfer over 1 TB**. It pauses only if Spend Management "pause production deployment" is on.
  - Function floods are cheap either way: 10M cache-busted calls cost about $6 plus CPU.
  - **Bandwidth is the bigger meter.** The page is 4,211,504 bytes, 914,118 gzipped (measured on `out/index.html`). The HTML is served `max-age=0, must-revalidate` (`vercel.json`), so a client that ignores caching re-downloads about 0.9 MB each time. 10M loads is about 9 TB, roughly $1,200 on Pro with no pause.
- **Not verified:** which Vercel plan the project is on, and whether Spend Management or a WAF rate limit is configured. Nothing in the repo says.

**Live check (read-only, 2026-10-28 00:09 UTC, 10 requests).** Every path returned a Vercel challenge, not content:
```
GET https://faceoffcs.com/api/edge_api            (curl UA and a browser UA)
GET https://faceoffcs.com/api/notes_api[?a=Vitality&b=MOUZ[&zz=8c1f]]
GET https://faceoffcs.com/  /status.json  /this-should-not-exist-08
-> HTTP/1.1 403 Forbidden
   X-Vercel-Mitigated: challenge
   X-Vercel-Challenge-Token: ...   Retry-After: 30
   Cache-Control: private, no-store, max-age=0
```
So at that moment the site was behind Vercel's challenge, either Attack Challenge Mode or a Firewall or Bot rule. Scripted clients without a browser are stopped before any function runs, and Vercel documents that challenged and blocked traffic is not billed. That is a strong mitigation for floods. However:
- I cannot tell whether Jack turned it on or Vercel enabled it automatically, possibly because of other agents' checks.
- Attack Challenge Mode is meant to be temporary. Its own docs warn it blocks legitimate automated clients.
- `checks/validate_freshness.py:45` reads `https://faceoffcs.com/`, so the hourly freshness check may fail while the challenge is on. Its last run, 2026-10-27 21:14 UTC, was a success, before this observation.

Check the Vercel dashboard (Firewall tab) to see which rule is active.

### 7. Neon: a real ceiling (fixed compute)
- `docs/HANDOFF.md` §4: Launch plan with compute **fixed at 0.25 CU** and scale-to-zero after 5 minutes. About $4 a month expected and about $19.75 a month worst case (awake all month). It includes 500 GB of transfer against about 15 to 30 GB used.
- Jack has a $15 notification and a $20/month card. "Neon's spending 'limit' only emails", so the **fixed CU is what makes $20 the ceiling**.
- Only jobs and builds use Neon. A Vercel build pulls about 11 MB (`ARCHITECTURE.md` change log 2026-10-26; `scripts/vercel-build.sh` runs `datasync pull --build`).
- The way a stranger could drive Neon cost is the **Vercel deploy hook**. It is an unauthenticated URL: anyone holding it can start builds, and each build wakes Neon and pulls about 11 MB. It is held only as the secret `VERCEL_DEPLOY_HOOK` (`daily-refresh.yml:284`, `live-refresh.yml:134`, `notes-facts.yml:127`, `matchup-reads.yml:102`, `roster-edit.yml:77`) and is not in the repo.
- Even 1,000 forced builds come to about 11 GB, well inside 500 GB, with compute still capped by the 0.25 CU. **Bounded.** The main harm would be build-minute use and redeploy churn on Vercel.

### 8. GitHub Actions minutes: no spending limit, and probably already over the free quota
- The repo is **private** (`gh repo view`: `"visibility":"PRIVATE"`). Private-repo minutes are 2,000 a month on Free and 3,000 on Pro, then $0.006/min for Linux 2-core x64 (GitHub billing docs, after the January 2026 price cut).
- `docs/HANDOFF.md` §4: "**Jack set no spending limit (2026-10-26)**, so workflows never stop for minutes; overage is billed."
- **Measured.** From `gh api repos/.../actions/runs?created=>=2026-10-20`, 263 runs from 2026-10-20 to 2026-10-27, summing each run's wall time rounded up per run:

  | Workflow | Runs | Minutes (about) |
  |---|---|---|
  | CI | 117 | 502 |
  | Daily data refresh | 46 | 492 |
  | Notes facts | 8 | 67 |
  | Live tournament refresh | 47 | 61 |
  | Validate freshness | 41 | 42 |
  | Other | 4 | 9 |
  | **Total** | | **about 1,170 in 8 days, about 4,400 a month** |

  Billing is per job, rounded up. CI and daily-refresh have 2 jobs each, so billed minutes are likely higher. That is about double HANDOFF's "about 2,000 a month" and over either free quota, so expect roughly $8 to $15 a month in overage.
  - I could not confirm the real billed figure. The billing API needs the `user` scope (`gh: This API operation needs the "user" scope`), and the per-run `timing` endpoint returned `billable: 0` for all 24 sampled runs.
  - CI's 117 runs (`ci.yml`, on every push and PR) are the largest share, not the schedules.
- **Who can trigger runs:** only collaborators with write access, because the repo is private. Outsiders cannot open PRs or press "Run workflow". The abuse path is a leaked PAT or a compromised collaborator (supply-chain items).
- **Runaway bounds that exist:** every job has `timeout-minutes` (all 10 jobs in 8 workflow files, checked), and concurrency groups queue rather than pile up (`cancel-in-progress: false`).
- **Theoretical ceiling if every scheduled run hit its timeout:**
  - live-refresh: 96 × 10 min;
  - validate: 24 × 30;
  - daily: 5 × 40, plus the 2-minute gate;
  - notes: 30;
  - total about 1,900 min a day, about 57k a month, **about $340 a month** with no limit.
  - Unlikely, but nothing stops it.

### Summary of controls

| Meter | Code cap | Provider hard stop | Status |
|---|---|---|---|
| OpenAI (owner key) | Yes, monthly estimate ledgers | **Unknown** (needs dashboard check) | Partly exposed |
| Browser chat LLM | n/a (visitor's key) | n/a | Not exposed |
| Discord | n/a (visitor's webhook) | n/a | Not exposed |
| Polymarket | Request counts bounded | Free | Not exposed |
| Vercel functions and bandwidth | maxDuration 10 s; CDN cache (bustable) | **Unknown** plan / Spend Mgmt; challenge observed | Partly exposed |
| Neon | Visitors never reach it | Fixed 0.25 CU (about $20 ceiling) | Bounded |
| GitHub Actions | Job timeouts, concurrency | **None (by decision)** | Exposed to runaway; likely already in overage |

---

## Fix plan

Ordered by value. Steps 1 to 4 are dashboard settings and need no code.

1. **OpenAI: make the provider the real cap.**
   - Put the Face-Off key in its own OpenAI project.
   - Set that project's monthly spend limit to about $15 (the code caps of $1 + $10 plus margin) and turn on **"Enforce a hard limit"** (Project settings > Limits > Spend).
   - Also set an org-level hard limit.
   - Restrict the key to the models used (gpt-5-nano, gpt-5-mini) and to the Responses / Chat endpoints if the project allows it.
   - Set per-model RPM/TPM limits low (the jobs make at most about 50 calls a day).
   - *Verify:* the Limits page shows the hard limit enforced. Consider rotating the key afterwards so only the restricted project key exists.
2. **Vercel: decide what a flood should do.**
   - Check the plan (Settings > Billing).
   - On **Pro**: turn on Spend Management with an amount (e.g. $20 to $30) and **"Pause production deployment"** ticked.
   - On **Hobby**: floods already cannot bill, but they take the site offline. The planned paid tier is commercial use, which Hobby's terms do not allow, so the move to Pro must come with step 2's pause.
   - In either case add a **Firewall rate-limit rule** on `/api/*`, e.g. 60 requests/min per IP, then deny or challenge.
   - Find out why the whole site was under challenge on 2026-10-28. If Attack Challenge Mode was left on, it will also block `checks/validate_freshness.py`. Prefer a targeted rule (rate limit on `/api/*`, bot protection) over site-wide challenge.
   - *Verify:* the Firewall tab lists the rule. A browser loads the site normally. A burst of about 70 requests to `/api/notes_api` from one IP shows the 429 or challenge starting. That is Jack's own test on his own site, kept small.
3. **GitHub Actions: put a ceiling on minutes.**
   - Billing > Budgets: add an Actions budget (e.g. $15/month) with **"Stop usage when budget limit is reached"**, plus alerts at 75% and 90%.
   - Trade-off to state to Jack: when the budget is hit, refreshes stop until the month resets. That is the same trade as Neon's fixed CU, which he accepted.
   - Then cut the biggest real consumer, CI: e.g. `paths-ignore` for `docs/**` and `*.md` in `ci.yml` so doc-only pushes, like most security-report commits, do not run it.
   - *Verify:* run `gh auth refresh -s user`, then `gh api users/AverageNftEnjoyer/settings/billing/usage` to read real minutes (I could not), and check the budget shows on the Billing page.
4. **Deploy hook hygiene.**
   - Keep `VERCEL_DEPLOY_HOOK` only in GitHub secrets (true today).
   - If it ever appears in a log or a paste, delete and recreate it in Vercel (Settings > Git > Deploy Hooks) and update the secret.
   - *Verify:* `git grep -n "api.vercel.com/v1/integrations/deploy"` finds nothing.
5. **Close the code-cap gaps (small changes in `collectors/`).**
   - (b) Replace the single `PRICE_*` constants with a per-model price table in `notes_fetch.py` and `notes_summarize.py`. **Refuse to run** (exit 1, clear message) when `FACEOFF_*_MODEL` names a model not in the table, so the budget is never computed with the wrong price.
   - (c) Remove the second writer. Either run `notes_summarize.py` in `daily-refresh.yml` under the `notes-facts` group, or record spend where concurrent writers cannot lose a line. An insert-only row per run in a small Neon table, read once at job start, fits the "no full-table reads" rule.
   - Optionally add one combined monthly OpenAI cap across both scripts (e.g. `FACEOFF_OPENAI_BUDGET_USD`) summed from both logs.
   - *Verify (throwaway script, per CLAUDE.md):* set `FACEOFF_SUMMARY_MODEL=gpt-5` and check the run exits 1. Simulate two runs appending to the same ledger and check both lines survive.
   - Architecture / Privacy updates: none, since there is no new data or service. Add a change-log line if a workflow step moves.
6. **Optional: reduce cache busting on `notes_api`.** Reject unknown query parameters with a 400 that is cached for 5 minutes. This does not stop invocations, but it keeps junk URLs out of the LRU and makes a flood obvious in logs. The real control is step 2's rate limit.
7. **Guardrail.** Per CLAUDE.md, Jack must approve any new test. If he agrees, add a check in `checks/page_smoke.py` that fails the build when the built page contains an owner secret or a key-shaped string (`sk-`, `sk-ant-`, `AKIA`, `postgres://`). That keeps "the page never carries the owner's key" enforced.

---

## Future risk

- **Accounts (planned paid tier).**
  - Do not use SMS for verification or 2FA. Use email magic links or passkeys, or an auth provider that includes abuse protection (Neon Auth / Better Auth, Clerk).
  - For any email send: per-IP, per-address and per-domain rate limits, a CAPTCHA or Vercel BotID on sign-up and "resend", a daily global send cap, and a provider account with a hard monthly quota.
  - If SMS is ever needed: an allow-list of countries, a provider with pumping protection (e.g. Twilio Verify Fraud Guard), and a per-number cooldown.
- **Payments (Stripe).** The related abuse is **card testing**: bots run stolen cards through your checkout, and you pay fees and get disputes. Create checkout sessions only on the server, after login, with rate limits, and turn on Stripe Radar rules.
- **Chatbot (Ask mode, server-side key, $5/mo hard cap per memory).** This becomes the biggest denial-of-wallet target the day it ships. From day one:
  - an OpenAI project hard limit of $5, which is the real kill switch;
  - a server-side global daily cap, e.g. $5 / 30 a day, plus per-IP and per-session caps checked **before** the LLM call;
  - `max_output_tokens` and input length caps;
  - web search only through the router and rate-limited separately (search fees are about 93% of the fact fetcher's bill, `notes_fetch.py:50`);
  - answers cached by question;
  - a Vercel Firewall rate limit on the endpoint;
  - an env-var kill switch (`FACEOFF_CHAT_OFF=1`) that answers "chat paused" without calling the model.
  
  The counters must not mean a Neon query per request. Keep them in the function instance plus a cheap shared store, or batch them.
- **Live Edge engine (always-on host, SSE endpoint).** A fixed-price host (about $5) is good because it has a ceiling. SSE or long-poll connections are billed by duration on Vercel functions, so serve them from the fixed host, not from Vercel. Beta-key gate every stream (`api/_beta.py`). Cap connections per key and per IP. Never let a viewer's request trigger a Polymarket or Neon read; the engine polls once and fans out.
- **Growth.** Bandwidth grows with visitors × page size. Keep the page under `MAX_BYTES` (`checks/page_smoke.py:37`) and lazy data immutable-cached (`vercel.json` `/pairs/`, `/notes/`). This is both a performance rule and a cost control.

---

## Sources

- OWASP API Security Top 10 2023, API4 Unrestricted Resource Consumption (SMS-reset scenario, "configure spending limits"): https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/ (scenario text confirmed in the French edition: https://owasp.org/API-Security/editions/2023/fr/0xa4-unrestricted-resource-consumption/)
- CybelAngel, "SMS Pumping Fraud: The $60M Telecom Attack Linked to OTP Bots": https://cybelangel.com/blog/sms-pumping-fraud-telecom-attack/
- Group-IB, "The SMS scam that's costing businesses millions": https://www.group-ib.com/blog/sms-pumping/
- Twilio, Verify Fraud Guard: https://www.twilio.com/en-us/blog/twilio-verify-fraud-guard-a-powerful-defense-against-sms-pumping-fraud
- The SMS Works, SMS toll fraud: https://thesmsworks.co.uk/blog/sms-pumping/
- Palo Alto Networks, unrestricted resource consumption / denial of wallet: https://www.paloaltonetworks.com/cyberpedia/unrestricted-resource-consumption
- Wallarm, API4 real-world scenarios (LLM / SMS metered abuse): https://lab.wallarm.com/exploiting-api4-real-world-unrestricted-resource-consumption-attack-scenarios-how-to-stop-them
- OpenAI, Spend limits (project / org hard limits, 429 on reaching them): https://developers.openai.com/api/docs/guides/spend-limits
- OpenAI community, "budget only sends emails": https://community.openai.com/t/how-to-set-organization-usage-limits/1332014
- GitHub, Actions billing (2,000 / 3,000 included minutes, $0.006/min Linux 2-core, budgets): https://docs.github.com/en/billing/concepts/product-billing/github-actions
- GitHub Actions 2026 pricing changes: https://theplatformengineering.substack.com/p/github-actions-2026-pricing-changes
- Vercel Spend Management (pause production deployment, Pro only): https://vercel.com/docs/spend-management ; hard-caps changelog: https://vercel.com/changelog/improved-hard-caps-for-spend-management
- Vercel cost summaries for 2026 (third-party; verify at vercel.com/pricing): https://makerkit.dev/blog/saas/vercel-cost
