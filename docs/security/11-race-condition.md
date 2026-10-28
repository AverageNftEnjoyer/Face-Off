# 11. Race condition

**Verdict:** Partly exposed. No attacker can trigger a race today because the site has no public endpoint that changes state. The owner's own pipelines are well guarded in most places (compare-and-set data files, an advisory-locked ledger, unique keys, `ON CONFLICT`). Three real check-then-act gaps remain. (1) The LLM monthly spend cap is a file that two workflow groups read and write at the same time. (2) The prediction ledger decides what to append before it takes its lock. (3) GitHub's concurrency group can silently drop a queued manual run.
**Severity if exploited:** Medium today. The worst plausible outcome is the ledger bricking itself: a duplicate score line in an append-only table that cannot be deleted, so every later ledger run fails. Overspend is cents to about a dollar per collision. This becomes **Critical** the day payments, credits, key redemption or alert quotas ship without atomic writes.

## In plain English

A race condition happens when a program checks something ("does this coupon still have uses left?", "is there budget left?") and then acts on it ("redeem it", "spend it"), and something else gets in between the check and the act. An attacker sends 20 to 30 copies of the same request so they arrive in the same millisecond. Every copy passes the check before any of them records the action, so a single-use coupon is redeemed 20 times, or a $10 credit is spent 20 times.

Face-Off has no coupons, credits, accounts or paid features yet, and both API endpoints only read. So nobody on the internet can race anything today. The same bug can still happen between your own robots. When two GitHub Actions runs, or a run plus you on your laptop, touch the same budget, file or table at once, one can overwrite or double-count the other. In this repo that can mean:
- the AI-read budget goes slightly over its cap and forgets some of what it spent;
- the track-record ledger gets a duplicate line that it can never delete, and refuses to run after that;
- a roster edit you queued by hand is quietly cancelled.

The good news is that most of the data plumbing was built with this in mind.

## How the attack works

- **Limit overrun / TOCTOU (time-of-check to time-of-use, CWE-367).** Code reads a value (balance, use count, budget spent), decides, then writes. Two requests that interleave both read the old value. The fix is to make the check and the write one atomic step: a conditional `UPDATE ... WHERE remaining > 0 RETURNING`, a unique constraint, or a lock held across both.
- **The single-packet attack** (James Kettle, PortSwigger, "Smashing the state machine", 2023). HTTP/2 lets an attacker hold back the last byte of 20 to 30 requests and release them in one TCP packet, so they reach the server within about 1 ms of each other. Network jitter no longer protects a sloppy check, and tools like Burp Repeater's "send group in parallel" and Turbo Intruder make this a point-and-click attack.
- **Real incidents.** Egor Homakov transferred Starbucks gift card balance between two cards in parallel and created money from nothing (2015). HackerOne and other bounty programs have paid for race-condition reports on coupon redemption, invite/2FA code reuse and rate-limit bypass. PortSwigger's research shows the same flaw in email-verification and password-reset flows.
- **Serverless makes it worse.** Vercel runs many instances of a function (and, with Fluid compute, several requests per instance). A counter in memory or in a file is therefore never a lock. Only the database can serialize.
- **Data races in pipelines** are the same bug without an attacker: two writers do read-modify-write on one record. The usual guards are optimistic concurrency (compare-and-set on a version or hash), pessimistic locks (`SELECT ... FOR UPDATE`, `pg_advisory_xact_lock`), and constraints that make the bad state impossible to store.

## Does it apply to Face-Off?

### A. Public API functions: no state changes (safe)

- `api/notes_api.py`: `do_GET` / `do_HEAD` only (178-182); `do_POST` returns 405 (191-192). Its only state is a process-local, read-only cache of the notes snapshot (`_state`, `_lru`, 61-62), loaded once and guarded by `_lock` (63, 113-117). A stale instance answers `STALE_VERSION` 409 (96-98) and never writes anything. Nothing can be raced.
- `api/edge_api.py`: `answer()` (31-35) checks the Bearer key and returns a constant body; POST returns 405 (73-74). It writes nothing.
- `api/_beta.py`: keys are a static allowlist from the env var `FACEOFF_BETA_KEYS` (hashed, `allowlist` 46, `check` 68). There is no redemption, no use count and no quota, so there is no check-then-act.
- Browser chat (`viewer/template.html` 9883-9910, `aiAsk`): the visitor's own provider key goes straight from the browser to api.anthropic.com / api.openai.com. Face-Off has no server-side spend and no counter, so nothing to race.
- Live check: `OPTIONS /api/notes_api` and `GET /api/edge_api` (curl, plain and with a browser User-Agent) both got `HTTP/1.1 403 Forbidden` with `X-Vercel-Mitigated: challenge` and a "Vercel Security Checkpoint" page, so Vercel's bot challenge is active in front of the site. I stopped there (4 requests). The code review above is the evidence that no endpoint writes.

### B. Data files in Neon (`db/datasync.py`): compare-and-set, correct

- `db/queries.py:662-689` `data_put`: `UPDATE data_files ... WHERE path = %s AND sha256 = %s` (expected = the sha this copy last synced), and `INSERT ... ON CONFLICT (path) DO NOTHING` for new files. Any `rowcount != 1` raises `DataConflict` and the whole push rolls back (`db/datasync.py:149-157`). `data_delete` (707-722) works the same way.
- Under Postgres READ COMMITTED, a second concurrent `UPDATE` on the same row waits, then re-checks its `WHERE` against the committed new row. The sha no longer matches, so it updates 0 rows and raises `DataConflict`. Two concurrent first-time `INSERT`s: the loser's `DO NOTHING` gives `rowcount` 0, which is also a conflict. This is textbook optimistic concurrency and has no lost-update window.
- `plan()` (`datasync.py:100-124`) skips files whose remote sha differs from the synced one (exit 3, named in a warning). `pull()` never overwrites a locally edited file without `--reset` (60-69).
- Small gaps (Low):
  - `datasync.py import` / `archive` (229-249, 257-266) call `data_force`, an unconditional `ON CONFLICT DO UPDATE` (`queries.py:692-704`). It is a one-time cut-over tool, but it is still runnable from the laptop (`.env` holds `DATABASE_URL`) and would blindly overwrite whatever a refresh just published.
  - Exit 3 is a partial publish: the non-conflicting files are written, so for one cycle Neon can hold a mixed set (e.g. a bundle input from run A next to a notes file from run B). Today only `notes_*` files are written by two groups, so the impact is cosmetic.
  - `pull` (`datasync.py:60-90`) reads the index and then the bodies in separate statements on separate connections (`conn=None`; `queries._session` opens one per call, `queries.py:49-61`). It is not one snapshot. A Vercel build (`scripts/vercel-build.sh:2`) that overlaps a push can read a few files from before the push and the rest from after. Every push fires the deploy hook again afterwards, so the next build corrects it. Low.

### C. Workflows: concurrency groups set, with two holes

| Workflow | Group | Writes |
|---|---|---|
| `daily-refresh.yml:23-25` | `daily-refresh` | everything (`datasync push`), ledger table, pgsync tables, market tables, **AI reads (notes_summarize, line 173)** |
| `live-refresh.yml:36-38` | `daily-refresh` | changed data files, pgsync, market tables |
| `roster-edit.yml:35-37` | `daily-refresh` | `roster_events.json` |
| `ledger-bootstrap.yml:21-23` | `daily-refresh` | ledger table, `ledger_*` files |
| `notes-facts.yml:42-44` | `notes-facts` | `notes_*` files, **AI facts + AI reads (lines 91, 107)** |
| `matchup-reads.yml:36-38` | `notes-facts` | `notes_*` files, **AI reads (line 86)** |
| `validate.yml:26-29` | `validate` | nothing; **dispatches a live refresh** (around line 76) |
| `ci.yml:16-18` | `ci-<ref>` | nothing in Neon (its Postgres job is a throwaway service, `ci.yml:64-83`) |

Everything that writes the ledger, the pgsync tables and the market tables shares one group, so those writers are serialized. Daily and live refresh cannot overlap (the question asked). Two holes:

1. **One pending run per group (Medium, availability).** GitHub's documented default (`queue: single`): when a run is queued while another in the group is running, "any existing pending job or workflow in the same concurrency group will be canceled" and the new one takes its place.
   - `live-refresh` fires every 15 minutes (`live-refresh.yml:23`), and `validate` can dispatch one too.
   - A daily refresh may run up to 40 minutes (`daily-refresh.yml:56`).
   - So a hand-started `roster-edit`, a `ledger-bootstrap` or a manual daily run that queues behind a running daily refresh is cancelled by the next live cron. It shows up as "cancelled" with no issue opened.
   - The repo already knows about this: `notes-facts.yml:38-39` moved the notes workflows to their own group for this exact reason.
   - Observed: in the last 115 daily runs (`gh run list`) there is one cancelled run (2026-10-22, a dispatch that ran 23 min, so cancelled while in progress, most likely by hand), and the roster-edit run succeeded. No loss observed yet; it is a latent risk.
2. **The LLM budget spans two groups.** See D.

### D. LLM monthly spend cap: check-then-act across runs (Medium-Low)

- `collectors/notes_summarize.py:527` reads `spent = month_spent(data/notes_summary_log.jsonl)` (path line 81) once at the start.
- Before each call it checks `spent + run_cost + worst > limit` (563-566), and it appends its own line to the log at the end (611-613). The log is a data file synced through Neon.
- `daily-refresh` (group `daily-refresh`, line 173, `--max-calls 8`) and `notes-facts` / `matchup-reads` (group `notes-facts`, lines 107 / 86, max-calls 40 / default 60) are in **different groups**, so they can run at the same time. The 06:17 daily (up to 40 min) and the 06:47 notes-facts cron overlap by design. Each run reads the same `spent`, so together they can pass the cap by up to one run's spend.
- Worst case per call is $0.016 (16k in x $0.25/M + 6k out x $2/M, lines 88-93). That puts the overshoot at most about $0.13 (daily), $0.64 (notes-facts) or $0.96 (matchup-reads default) per collision.
- Then the spend is lost. Both runs change `notes_summary_log.jsonl` and `notes_summaries.json`, and the second `datasync push` hits a conflict on them. The daily run (`daily-refresh.yml:261-262`) and the notes runs (`notes-facts.yml:121-122`, `matchup-reads.yml:96-97`) all treat exit 3 as a warning and drop those files. The losing run's log line, the record of money already spent, never reaches Neon, and its paid-for reads are thrown away and bought again later. Every collision therefore leaves the cap undercounting permanently for the month.
- Within one run, `notes_fetch.Budget` (`collectors/notes_fetch.py:510-537`) is thread-safe and reserves in-flight calls correctly. Its file ledger is only written by the `notes-facts` group, so it is exposed only to a run started by hand on the laptop.
- `matchup-reads.yml:28-30, 80` lets whoever presses "Run workflow" raise the cap for that run. That person is only the repo owner or a collaborator with write access, so it is not an attacker path, but the cap is not a hard ceiling.
- Dollar risk is small today. The pattern (budget in a file, read once, written at the end) is exactly the one that would fail badly for the planned $5/month chatbot cap.

### E. Prediction ledger: lock taken after the decision (Medium: low likelihood, high impact)

What is solid:
- **Lock.** `queries.ledger_begin_append` (527-539) switches to the INSERT/SELECT-only role and takes `pg_advisory_xact_lock(LEDGER_LOCK)` before reading the head.
- **Chain trigger.** `prediction_ledger_extend` (`db/migrations/0002_prediction_ledger.sql:91-108`) refuses any row that does not extend the head. `seq` is the PRIMARY KEY and `entry_hash` is UNIQUE (29-31).
- **Duplicate entries refused.** Unique indexes stop the same prediction being entered twice: the idempotency key, and `prediction_id WHERE kind = 'entry'` (82-84).
- **No rewrites.** UPDATE, DELETE and TRUNCATE are refused by triggers (110-119).

So two concurrent appenders can never fork or reorder the chain.

The gap:
- **Decided before the lock.** `pipeline/ledger_refresh.py:101-106` reads the ledger (`LS.read`) and computes the records to add: new entries, then score lines (`LSC.score(LS.read(ledger), ...)`). `ledger_cc.py:572-573` does the same for shadow entries. Only after that does `ledger_store.append` (139-158) take the lock. It re-reads only the head seq/hash, not whether the records are still valid.
- **Nothing stops a second score line.** The database has no unique constraint on score or status lines (the unique indexes are `WHERE kind = 'entry'` only).
- **What two concurrent scorers would do.** They would both append a `score` line for the same prediction, and the chain trigger accepts both.
- **Why that is permanent.** From then on, `materialize` (`ledger_store.py:239-262`) raises `LedgerCorrupt: cannot go scored -> scored` (`TRANSITIONS = {"open": (...)}`, `ledger/ledger_contract.py:78`) on every read. The rows cannot be deleted (append-only triggers), so every later ledger run and `checks/ledger_verify.py` would fail until someone drops the triggers as the owner role.
- **Likelihood.** All CI writers share the `daily-refresh` group, so this needs an uncoordinated writer: a local run of `ledger_refresh.py` / `ledger_cc.py` / `ledger_backfill.py` (the laptop's `.env` has `DATABASE_URL`) while a refresh runs, or a future workflow put in the wrong group. Unlikely, but the damage cannot be undone.

### F. market_prices, market_map, pgsync tables: idempotent (safe)

- **`market_prices`.** Primary key `(match_key, market_kind, side, source, observed_at)` (`0006_market_prices.sql:42`). Inserts use `ON CONFLICT DO NOTHING` (`queries.py:777-794`), and `observed_at` is the book's own timestamp (`edge/market_record.py:137, 149`). Concurrent recorders insert the same keys, so the second write is a no-op.
- **`market_map`.** Upsert, gated by a content hash (`queries.py:737-744`), last writer wins with the same content. Fine.
- **`edge_alerts`.** `UNIQUE (match_key, market_kind, side, rule, alert_at)` (0006:64). Nothing writes it yet (`grep edge_alerts` finds only the table list). Because `alert_at` is part of the key, two writers deciding at different instants would create two alerts. That matters once alerts are sent (see Future risk).
- **pgsync tables.** `series`, `maps` and `predictions` (`queries.py:203-258, 385-400`) are snapshot upserts inside the refresh group. `ledger_audit_steps` (DELETE then INSERT, 576-583) has a primary key on `(from_id, to_id)`, so a concurrent duplicate insert fails and rolls back instead of doubling.

### G. Other

- **Image commit.** The refresh bot uses `git pull --rebase` then `git push` (`daily-refresh.yml:276-278`). A push race with Jack fails the step loudly; nothing is lost.
- **Concurrent Vercel builds** from two deploy hooks: I could not verify whether Vercel can promote an older build that finishes after a newer one. Both builds read Neon at build time, so the later build carries data at least as new. Low, not verified.

## Fix plan

Order: 1 and 2 protect integrity (do them first), 3 protects money, 4 protects your manual runs, 5 and 6 are guardrails.

1. **Make a duplicate score/status line impossible in the database.**
   - Add `db/migrations/0007_ledger_one_transition.sql`: `CREATE UNIQUE INDEX prediction_ledger_one_transition ON prediction_ledger (prediction_id) WHERE kind IN ('score', 'status');`. The contract allows exactly one transition out of `open`, so this index encodes the contract.
   - Run `db/migrate.py` and update `db/schema.sql`, `db/DATA_DICTIONARY.md` and the ARCHITECTURE change log.
   - Verify:
     - a throwaway script against the CI Postgres service appends a score line for one prediction twice, and the second append raises a unique violation and rolls back;
     - `python checks/ledger_verify.py` still passes on the live ledger (first check there are no existing duplicates: `SELECT prediction_id, count(*) FROM prediction_ledger WHERE kind <> 'entry' GROUP BY 1 HAVING count(*) > 1` returns nothing).
2. **Validate the records under the lock.**
   - In `ledger/ledger_store.py append()`, accept `expected_head=(seq, hash)` as read by the caller. After `ledger_begin_append` returns the locked head, raise `LedgerConflict` (no write) if it differs.
   - `pipeline/ledger_refresh.py` and `ledger/ledger_cc.py` pass the head they read and retry once from a fresh read on conflict.
   - Verify: a scratch test runs two appenders with a barrier. One commits, the other gets `LedgerConflict` and the retry adds nothing new.
3. **Move the LLM budget into Neon with an atomic reservation.**
   - Add a table `llm_budget(month text, purpose text, limit_usd, spent_usd, reserved_usd, PRIMARY KEY (month, purpose))`. Size: one row per month per purpose, a few rows a year.
   - Reserve before each call with one statement: `UPDATE llm_budget SET reserved_usd = reserved_usd + %(w)s WHERE month = %(m)s AND purpose = %(p)s AND spent_usd + reserved_usd + %(w)s <= limit_usd RETURNING ...`. No row returned means no call. Settle after the call: `reserved -= w, spent += actual`.
   - Settle at the start of each run (or on a timeout) so a run that crashed does not leave reserved money stuck.
   - Use it from `notes_summarize.py` and `notes_fetch.py` (keep the jsonl as the readable log only).
   - Also set a monthly budget and alert on the OpenAI project dashboard, and check whether it is a hard stop for your account, as the outer cap.
   - Verify: a scratch script runs 10 threads reserving against a $0.05 limit; total reserved never exceeds $0.05.
   - Cheaper interim fix: run notes_summarize in daily-refresh only when no `notes-facts` run is in progress, or move the daily step's 8 calls into a dispatched `matchup-reads` run so all AI spend sits in one group. Make a conflicting push of `notes_summary_log.jsonl` a hard error instead of a warning.
4. **Stop queued manual runs being silently dropped.**
   - Add `queue: max` under `concurrency:` in `daily-refresh.yml`, `live-refresh.yml`, `roster-edit.yml` and `ledger-bootstrap.yml`. This is a documented GitHub option: up to 100 pending runs, not allowed together with `cancel-in-progress: true`, which is already `false` here.
   - Live runs then queue behind a long daily run instead of displacing it. Each one is about 1 min, so a 40-min daily leaves at most about 3 waiting.
   - Verify: during a daily run, dispatch `roster-edit`, then wait past the next :00/:15/:30/:45. The roster run must still run (Actions tab shows it "queued", then "success").
   - If `queue` turns out not to be available on the account, move `roster-edit` and `ledger-bootstrap` to a group of their own and have them take a database lock instead (next step).
5. **One lock for any uncoordinated writer.**
   - Wrap the write phase of `pipeline/ledger_refresh.py`, `ledger/ledger_cc.py`, `ledger/ledger_backfill.py`, `ledger/ledger_import.py` and `db/datasync.py import|archive` in a session advisory lock (`pg_try_advisory_lock(REFRESH_LOCK)`). A laptop run during a refresh then stops with "a refresh is running" instead of racing.
   - Make `datasync import` refuse when `data_files` is not empty unless `--force-overwrite` is passed.
   - Verify: start a local `ledger_refresh.py` while a workflow holds the lock; it exits at once with the message.
6. **Guardrail.** Extend `checks/ledger_verify.py` (already run by the daily refresh) to assert the new unique index exists and is valid (it already checks the guard triggers via `queries.ledger_guards`, 556-). The protection then cannot be dropped silently.

## Future risk

Every planned feature that counts, spends or redeems is a race target the day it ships. Vercel runs functions on many instances at once and the single-packet attack synchronizes 20 to 30 requests, so these rules apply from day one:

- **Payments / paid tier.**
  - Treat Stripe webhooks as the source of truth. Store `event.id` under a UNIQUE constraint and process an event only if the insert succeeds; Stripe retries and can deliver an event more than once.
  - Send an `Idempotency-Key` on every Stripe write.
  - Grant entitlement with `INSERT ... ON CONFLICT DO NOTHING` keyed by the subscription.
  - Never "read is_paid, then grant" in two steps.
- **Credits / quotas / alert limits** (Live Edge alerts, chatbot messages):
  - Decrement with one conditional statement: `UPDATE quotas SET used = used + 1 WHERE user_id = $1 AND period = $2 AND used < cap RETURNING used`. No row means refuse.
  - Never use an in-memory counter, a file, or a `SELECT` followed by an `UPDATE`.
  - Rate limits belong in the database or in a shared store, not per instance.
- **Beta key / invite redemption / email or 2FA codes.**
  - Make them single-use with `UPDATE keys SET redeemed_at = now(), redeemed_by = $u WHERE key_hash = $h AND redeemed_at IS NULL RETURNING id`, so only one request can win.
  - Add UNIQUE on `redeemed_by` if a person may redeem only one key.
  - Expire codes, and lock out after N attempts using the same atomic counter.
  - Today's `FACEOFF_BETA_KEYS` allowlist has no redemption step and is not affected.
- **Chatbot $5/month cap** (planned): use the `llm_budget` reservation from fix 3. A request reserves its worst-case cost before calling the provider and settles after. Concurrent chat requests then cannot push the month past $5.
- **Edge alerts.** When alerts are sent (email, push, Discord), dedupe on a key without the timestamp, e.g. `UNIQUE (match_key, market_kind, side, rule)` per closing window. Send only when the insert succeeds, so two recorders, or a retry, never send twice.
- **Accounts.** Make sign-up's "is this email taken?" a UNIQUE index on the lower-cased email, not a lookup followed by an insert.
- **Test it.** Before launch, fire 20 to 30 parallel requests at each limit using Burp Repeater's "send group in parallel" or a small Python script with a barrier, and confirm exactly the allowed number succeed.

## Sources

- PortSwigger Research, James Kettle, "Smashing the state machine: the true potential of web race conditions" (2023): https://portswigger.net/research/smashing-the-state-machine
- PortSwigger Web Security Academy, Race conditions: https://portswigger.net/web-security/race-conditions
- MITRE CWE-367, Time-of-check Time-of-use (TOCTOU) Race Condition: https://cwe.mitre.org/data/definitions/367.html
- MITRE CWE-362, Concurrent Execution using Shared Resource with Improper Synchronization: https://cwe.mitre.org/data/definitions/362.html
- Egor Homakov, "Hacking Starbucks for unlimited coffee" (race on gift card transfers, 2015): https://sakurity.com/blog/2015/05/21/starbucks.html
- OWASP Web Security Testing Guide, Testing for Business Logic (limits, workflow circumvention): https://owasp.org/www-project-web-security-testing-guide/latest/4-Web_Application_Security_Testing/10-Business_Logic_Testing/
- GitHub Docs, workflow syntax `concurrency` (one pending run, `queue: single|max`): https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
- PostgreSQL docs, Transaction isolation (READ COMMITTED re-check of concurrent UPDATE): https://www.postgresql.org/docs/current/transaction-iso.html
- PostgreSQL docs, Advisory locks: https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS
- PostgreSQL docs, INSERT ... ON CONFLICT: https://www.postgresql.org/docs/current/sql-insert.html#SQL-ON-CONFLICT
- Stripe docs, Idempotent requests: https://docs.stripe.com/api/idempotent_requests ; webhooks, handle duplicate events: https://docs.stripe.com/webhooks#handle-duplicate-events
- Vercel docs, Fluid compute (concurrent requests per instance): https://vercel.com/docs/fluid-compute
