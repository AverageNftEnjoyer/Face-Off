# Live Edge, Sub-prompts D and E: the live engine

Part of the Live Edge plan (`plan.md`, amended 2026-11-02). One always-on process keeps Polymarket
prices for every mapped CS2 market fresh, records them in Neon, and serves them to the site's Market
tab (`g-market-tab.md`). Owner decisions (Jack, 2026-11-02): market prices are shown to every visitor
(not behind the beta key); the engine runs on **AWS Lightsail** in **us-east-2 (Ohio)**, Neon's region.

Code: `engine/live_engine.py` (the process), `engine/live_state.py` (in-memory state, pure),
`engine/live_http.py` (the endpoint). Deploy files: `engine/deploy/`.

## What it does

1. **Mapping, from Neon.** `market_map` is written by the refreshes (`edge/market_record.py`, B's rule
   version 2). The engine reads the mapped rows that start within 14 days or are in play
   (`queries.market_engine_targets`, one indexed read) every **10 minutes** while any market is within
   24 h of its start or in play, **hourly** otherwise. A market Polymarket lists ~2 weeks ahead (the
   next IEM event) is picked up by the first cycle after a refresh maps it.
2. **Books, from Polymarket.** CLOB `/books` through `edge/polymarket.py` (and so
   `collectors/netsafe.py`: https to the Gamma / CLOB hosts only, bodies capped). Every market that is
   due goes into **one** batched request (up to 500 tokens), by tier of its scheduled start T
   (Polymarket's, else Faceoff's):

   | Tier | Window | Poll every | Neon rows (per side) |
   |---|---|---|---|
   | hot | T-15 min to T+4 h (close and in play) | 5 s | a changed quote, at most one a minute |
   | warm | T-24 h to T-15 min | 5 min | every changed quote |
   | far | T-14 d to T-24 h | 30 min | a changed quote, at most one per 3 h |
   | (none) | otherwise | not polled, not served | |

   A market whose book has neither a bid nor an ask, or a started market `/books` has stopped answering
   for 3 polls in a row (Polymarket drops a decided map's book), is `closed` and asked again only every
   30 minutes.
3. **Writes.** A changed book becomes one `market_prices` row (`source = 'book'`, the same columns as
   the recorder's: best bid / ask, spread, USDC within 2 cents of each, tick), queued in memory and
   written in the next database cycle with the existing insert-only `queries.market_prices_insert`
   (500-row statements, `ON CONFLICT DO NOTHING`). Each cycle also writes one `market_record_runs` row
   (mode `engine`, migration `0013_engine_runs.sql`) with its counts or its error. The connection is
   opened per cycle and closed, so Neon's compute can suspend between cycles.
4. **Endpoint, from memory.** `https://live.faceoffcs.com` (Caddy on the instance, automatic HTTPS,
   reverse proxy to the engine on 127.0.0.1:8080):
   - `GET /v1/m/<match_key>`: one match: teams (`market_map` team_a / team_b), page match id, best-of,
     scheduled start, state (`pre`, `live` from the scheduled start to +4 h, `over`), the Polymarket
     event slug, and per market (`series`, `map1`..): per side `best_bid`, `best_ask`, `fee`
     (the market's `feeSchedule`: rate x p x (1 - p)), `ask_net` (ask + fee), `spread`,
     `ask_depth_usd` / `bid_depth_usd` (within 2 cents), `checked_at`, `age_s`, `stale`. ~1.5 KB.
   - `GET /v1/matches`: the held matches (at most 400), `GET /health`: counts, 503 when the poller
     has not run for 3 minutes.
   - No Neon read and no Polymarket call per request. `Cache-Control: public, max-age=2` for an
     in-play match, 30 s otherwise; `/health` `no-store`.
   - **Stale**: a side whose last successful check is older than its tier's cadence + 30 s, or every
     side while three polls in a row have failed. The page also ages each price by its own clock.

### Why polling, not the websocket

The plan prefers a subscription. Python's standard library has no websocket client; a hand-written
RFC 6455 client would need a raw TLS socket outside `collectors/netsafe.py` (forbidden by
`checks/header_trust.py` rule 6) plus framing, masking, ping / pong and reconnect code to keep safe.
Polling costs little here: one batched `/books` request covers every market at once (500 tokens a
request), so the in-play rate is **5 requests a minute however many matches are live**, and the book
gives exactly what the tab shows (bid, ask, depth), which the price stream would not without
rebuilding the book. A websocket can replace the hot tier later without changing the state, the
writes or the endpoint.

## Request budget (plan section 8)

Polymarket's documented limits: CLOB `/books` 500 requests per 10 s per IP, 500 tokens a request.
Requests are sequential; on a 429 or 5xx `polymarket.py` backs off with jitter (1, 2, 4 s) and gives
up after 3 tries; after three such failures in a row the engine waits 60 s, doubling to 10 minutes,
and serves every price marked stale.

| Situation | Requests |
|---|---|
| a market in play or within 15 min (any number of matches) | 1 per 5 s = **12 a minute**, 720 an hour (0.4% of the limit) |
| only markets within 24 h | 1 per 5 min = 12 an hour |
| only markets 1 to 14 days away | 1 per 30 min = 48 a day |
| nothing mapped near | **0** |
| per match | its hot window (4 h 15 min) is ~3,060 polls, shared with every match live at the same time |
| a tournament day (matches over ~10 h) | ~7,200 + ~150 + ~48 = **~7,400** |

Measured 2026-11-02 on IEM Beijing (8 BO3s, 24 markets, 48 tokens): one `/books` answer is ~100 KB
(about 2 KB a token), so in play ~72 MB an hour inbound (free on Lightsail).

## Neon

- **Reads**: one indexed mapping read per cycle (rows per upcoming mapped match, never history).
- **Writes**: the queued rows and one heartbeat per cycle; nothing per request.
- **Growth** (`market_prices`, per mapped market): at most ~2 x (255 hot minutes + 285 warm polls +
  104 far slots) = ~1.3k rows if every quote changed every time; ~0.5k in practice. At ~525 mapped
  markets a month (~150 tracked matches x ~3.5 markets): **~0.3M to 0.7M rows, ~100 to 230 MB a month**
  (~330 bytes a row with the key index), on top of the recorder's ~115 MB. Storage on Neon Launch is
  $0.35 per GB-month, so a year of it costs under $1 a month. `market_record_runs`: at most ~4.4k rows
  (~1.5 MB) a month.
- **Compute** (0.25 CU, scale-to-zero after 5 minutes): a 10-minute cycle keeps the compute awake
  about half the time while matches are near: **up to ~$10 a month** if that lasted all month
  (0.52 x 730 h x 0.25 CU x ~$0.106); `FACEOFF_ENGINE_DB_MINUTES=15` cuts that to ~$7, and idle (hourly
  cycles) costs ~$1.6 a month. The refreshes already wake it several times a day, so the real addition
  is smaller. Neon's $20 card limit stays the ceiling (HANDOFF section 4).
- **Outages**: a failed cycle keeps serving the last mapping, puts the rows back in the queue (capped at
  50,000; the oldest dropped and counted) and retries after 30 s, 1, 2 and 5 minutes. `pgconn.connect`
  gives a waking compute one retry. Errors are logged through `pgconn.redact`.

## Operations

- **Supervision**: two loops (database, polling) in threads; the main loop restarts a dead one with
  backoff and exits non-zero after 5 deaths in 10 minutes, so systemd (`Restart=always`) restarts the
  process. SIGTERM (systemctl stop / restart) writes the queue and a final heartbeat, then exits 0.
- **Health and alerting** (plan section 8; the channel is the owner's): `/health` is 503 when the poller
  stalls. Recommended: a Lightsail metric alarm on "Instance status check failures" (email), and an
  external uptime check of `https://live.faceoffcs.com/health` every 5 minutes (any free monitor) that
  emails on non-200. Logs: `journalctl -u faceoff-live` (counts per cycle, errors; never the database
  URL, never a visitor), kept 14 days.
- **Abuse limits** (`engine/live_http.py`): per caller 1 request a second with a burst of 20, globally
  200 a second, at most 64 requests at once, a 10 s socket timeout, GET / HEAD / OPTIONS only, no request
  body read, responses capped at 256 KB. The caller is the address Caddy accepted the connection from
  (`X-Faceoff-Client-IP`, written by our Caddy, read only from a loopback peer; `checks/header_trust.py`
  rule 10). No request header decides anything else, the CORS origin is fixed (`FACEOFF_SITE_ORIGIN`),
  and every response carries `X-Frame-Options: DENY`, `frame-ancestors 'none'` and `nosniff`.
- **Privacy**: no access log (the handler logs nothing about callers, the Caddyfile has no `log`);
  rate-limit buckets live in memory for two minutes at most. The Privacy Policy (Sections 1, 2, 6, 8,
  12) says exactly this; change it with the code.
- **Secrets**: only `DATABASE_URL` (the **writer** role's pooler URL), in `/etc/faceoff/engine.env`
  (root:root, mode 600), never in the repo, a prompt or a log.

## Owner steps to go live (AWS Lightsail)

**0. Before the instance.**
- Merge `claude/market-tab`. The next daily refresh's migrate step applies `0013_engine_runs.sql` as the
  owner (or run `python db/migrate.py` with the owner's `.env`). Until then prices are still written;
  only the heartbeat row is refused (logged once).
- The writer URL: the `faceoff_writer` login from `.env.writer` (`db/roles.py url writer`), with the
  **pooler** host (`...-pooler...neon.tech`). If that file is gone, running `python db/roles.py url
  writer --out .env.writer` sets a new password: then also update GitHub's `DATABASE_URL` secret, which
  holds the same login.
- **AWS billing alarm**: AWS console, Billing and Cost Management, Budgets, Create budget, "Monthly cost
  budget", amount $10, email alerts at 80% actual and 100% forecasted. (Optional, more exact: Billing
  preferences, turn on "Receive CloudWatch billing alerts", then a CloudWatch alarm on
  `EstimatedCharges` in us-east-1.)

**1. Create the instance.** Lightsail console, Create instance: region **Ohio (us-east-2)**, any zone;
Linux/Unix, "OS only", **Ubuntu 24.04 LTS**; SSH key: upload your own public key (or create one and keep
the private key safe); plan: the smallest with a public IPv4 address (512 MB RAM, about **$5 a month**,
1 TB transfer; the engine uses under 100 MB; check the current price on the page); name `faceoff-live`.

**2. Static IP.** Networking, Create static IP, attach it to `faceoff-live` (free while attached; an
unattached one is billed, so release it only after step 9's order).

**3. Firewall.** Instance, Networking, IPv4 firewall: keep **SSH 22 restricted to your own IP**
("Restrict to IP address"), add **HTTP 80** and **HTTPS 443** (Caddy needs 80 for the certificate and the
redirect), delete anything else. IPv6 firewall: the same, or turn IPv6 off for the instance (no AAAA
record is added below).

**4. DNS at Porkbun.** Add an **A** record: host `live`, answer = the static IP, TTL 600. No other
record. Check: `nslookup live.faceoffcs.com` answers the static IP. (docs/security/13: this record is
deleted **before** the instance or the static IP is ever released; step 9.)

**5. Set up the instance.** From your machine, in the repo:

    scp -i <key> engine/deploy/setup.sh ubuntu@<static IP>:
    ssh -i <key> ubuntu@<static IP>
    sudo bash setup.sh

It adds a 1 GB swap file (412 MB of the plan's 512 MB is usable), installs updates and unattended-upgrades (daily security updates, Caddy's repository included), git,
python3-venv and Caddy; turns off SSH passwords and root login; caps the journal at 14 days; turns on a
host firewall for 22, 80, 443; creates the `faceoff` user with a deploy key, and an empty root-only
`/etc/faceoff/engine.env`. It prints GitHub's host-key fingerprint (compare it with GitHub's published
`SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`) and the deploy key's public half.

**6. Code.** GitHub, the repository, Settings, Deploy keys, Add deploy key: paste the public key, leave
"Allow write access" **off**. Then on the instance:

    sudo -u faceoff -H git clone --depth 1 --single-branch --branch main git@github.com:AverageNftEnjoyer/Face-Off.git /opt/faceoff/app

(Shallow on purpose: a full clone failed on this instance with `fetch-pack: invalid index-pack output`,
before the swap file existed. A commit to deploy must be on `main`.)

**7. Secrets.** `sudo nano /etc/faceoff/engine.env` and fill in the keys from
`engine/deploy/engine.env.example`: `DATABASE_URL=<writer pooler URL>`,
`FACEOFF_SITE_ORIGIN=https://faceoffcs.com`. The file stays root:root, mode 600.

**8. First deploy and health check.** Take the merge commit's full sha from GitHub, then:

    sudo bash /opt/faceoff/app/engine/deploy/deploy.sh <40-character sha>

It checks out exactly that commit, installs `requirements.txt` into `/opt/faceoff/venv` with
`--require-hashes --only-binary=:all:`, installs the systemd unit and the Caddyfile, restarts both and
waits for `/health`. Then from anywhere:

    curl https://live.faceoffcs.com/health          (200, "ok": true, markets_mapped > 0 once a match is mapped)
    curl https://live.faceoffcs.com/v1/matches      (the mapped matches, e.g. the IEM event)

and in Neon: `SELECT run_at, ok, summary, error FROM market_record_runs WHERE mode = 'engine' ORDER BY
run_at DESC LIMIT 5`. Later deploys: the same command with the new sha.

**9. The site.** Vercel, the project, Settings, Environment Variables: add **`FACEOFF_LIVE_ORIGIN`** =
`https://live.faceoffcs.com` for **Production**, then redeploy (or wait for the next refresh's deploy
hook). The build log prints `market index: N matches with a mapped market ... engine origin
https://live.faceoffcs.com`. Open a mapped match: its Market tab shows prices. Without the variable (or
with the engine down) the tab shows "Market prices aren't available for this match yet". Any other
value fails the build (`build_viewer.live_origin`): a new host needs `LIVE_ORIGIN`,
`checks/page_smoke.ALLOWED_ORIGINS` and the Privacy Policy changed together.

**10. Alerts.** Lightsail, the instance, Metrics, "Status check failures", add an alarm with email
notification; and an uptime monitor on `/health` (step "Health and alerting" above).

**Retiring the engine (order matters, docs/security/13):** 1. remove `FACEOFF_LIVE_ORIGIN` in Vercel and
redeploy; 2. **delete the Porkbun `live` A record**; 3. detach and release the static IP; 4. delete the
instance; 5. remove the GitHub deploy key.

## Live results (the tournament refresh on the instance, 2026-11-03)

GitHub's 15-minute schedule for `live-refresh.yml` is best effort and ran only 3-4 times a day, so the
always-on instance now runs the same refresh itself: `faceoff-refresh.timer` starts
`faceoff-refresh.service` every 5 minutes, which runs `engine/deploy/live-refresh.sh` as the `faceoff` user:

1. the data working copy is `/opt/faceoff/app/data` (pulled from Neon once with the writer login, then kept);
2. `pipeline/daily_refresh.py --live`: 1 to 3 Liquipedia requests while a tracked match is due or on, and
   nothing at all otherwise (a quiet run touches neither Liquipedia nor Neon);
3. only when a data file changed: `checks/data_gates.py --old-store`, `db/pgsync.py`, `db/datasync.py push`
   (compare and set: a file another run changed meanwhile is skipped and the copy re-pulled, so this and the
   Actions refreshes never overwrite each other), then the Vercel deploy hook (`VERCEL_DEPLOY_HOOK`);
4. the stale-page check, as a log line.

No migrations (the owner login stays off the instance). The unit has `MemoryMax=350M`, `Nice=10` and idle I/O
so the price engine keeps priority, a read-only filesystem except the data folder, and a 9-minute limit; a
oneshot unit never overlaps itself. Logs: `journalctl -u faceoff-refresh`. `live-refresh.yml` stays as the
fallback (`validate.yml` dispatches it hourly when the site is behind).

Owner steps (once): add `VERCEL_DEPLOY_HOOK=<the hook URL>` to `/etc/faceoff/engine.env` (the same value as
the GitHub secret; Vercel, the project, Settings, Git, Deploy Hooks), then deploy the commit as usual
(`sudo bash /opt/faceoff/app/engine/deploy/deploy.sh <sha>`); it installs and starts the timer. Check:
`systemctl list-timers faceoff-refresh.timer` and `journalctl -u faceoff-refresh -n 50` (the first run pulls the
data from Neon). Once it has run through an event day, the Actions schedule of `live-refresh.yml` can go.

## Verified here (2026-11-02, sandbox: no Neon, no deploy)

- **Dry run against live Polymarket** with a fake mapping of the eight IEM Beijing group-stage BO3s
  (24 markets, tokens oriented with `market_map._orient`): one `/books` request answered all 48 tokens;
  the 02:00 UTC matches were served `live` / hot, the later ones `warm`; prices, fees (0.05 x p x (1 - p))
  and depth matched the books; polls ran every 12 s; the first poll queued 48 rows, the next ones none
  until a quote changed and a minute had passed.
- **Endpoint** on a local port: headers as above, 404 for an unknown key or path, 405 for PUT / POST,
  204 for OPTIONS, 429 after the burst, `max-age=5` live and 30 pre-match; SIGTERM wrote the queue and
  exited 0.
- **A throwaway local Postgres 16** (never Neon): migrations 0001 to 0013 applied; mode `engine`
  accepted and a junk mode refused; the engine as `faceoff_writer` read 24 seeded `market_map` rows,
  wrote 58 book rows in 4 cycles (48 first, then only changed quotes) and 4 heartbeats; with the
  database unreachable a cycle failed cleanly, kept the queue, and no password appeared in the log.
- Not verified here: the Lightsail instance, Caddy, systemd and the DNS record (no AWS account in the
  sandbox; `systemd-analyze verify` and `bash -n` pass on the files).

## Live (2026-11-02, systemd path; Docker not done)

Deployed on `faceoff-live` (3.149.46.200) with the steps above. Polymarket reads from the instance:
`/api/geoblock` 200 `{"blocked":true,"country":"US","region":"OH"}` (the order-placement rule), Gamma
`/events` 200, CLOB `/books` 200 with live books; no Cloudflare block. Measured: 412 MB of memory usable,
~190 MB available before the engine, the engine ~48 MB. The Market tab was opened in a real browser on
faceoffcs.com at 1600 px and 393 px with `FACEOFF_LIVE_ORIGIN` set.
