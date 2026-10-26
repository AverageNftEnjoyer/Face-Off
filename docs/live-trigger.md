# Live trigger: live refreshes while a match is on

GitHub's own schedule on `live-refresh.yml` (every 15 minutes) is best effort: it ran about
6 times a day in October 2026. The live trigger is a Cloudflare Worker
(`scripts/live-trigger/worker.js`) that starts the live refresh through GitHub's API, which
runs reliably, but only while a tracked match can change on the page:

- **The windows** are the site's own: `status.json` (written by every site build,
  `viewer/write_status.py`) carries `watch`, the windows of every unfinished tracked match
  from `viewer/events.py` `watch_windows`, the rule the live refresh itself applies
  (`daily_refresh.match_window_active`): from 30 minutes before the scheduled start until
  the match is finished, up to 12 hours after it (24 hours once a map is on the page).
- **Cadence:** every 5 minutes from the window's start until 4 hours after the scheduled
  start, every 30 minutes in the rest of the window (a late or overdue result). Settings
  `HOT_GAP_MIN`, `COLD_GAP_MIN`, `HOT_HOURS` in `wrangler.toml`.
- **No stacking:** a live refresh already queued or running, or one started within the gap
  (GitHub's scheduled runs included), means no new run.
- **Fails safe:** an unreadable `status.json` or a GitHub error starts nothing; GitHub's
  schedule stays as the backup. Everything else (the daily refresh, B-tier collection,
  notes, validate) keeps its own schedule and is untouched.

What a result costs end to end: Liquipedia updates, the next tick within 5 minutes starts
the live refresh (about 30 s), it publishes to Neon and fires the Vercel deploy hook, the
site is rebuilt (a few minutes).

## Cost

- **Cloudflare:** free plan (one cron trigger, 288 ticks a day, two or three requests each).
- **GitHub Actions minutes** (the repository is private: every run bills at least one
  minute): one run per 5 minutes while a match is due or under way, so about 12 an hour of
  tournament play: a long tournament day about 100 to 150 minutes, a day without tracked
  matches none. Check Settings > Billing on GitHub before a busy month; `HOT_GAP_MIN = "10"`
  halves it.
- **Neon:** each live refresh that changes data publishes and starts a site build (about
  11 MB of transfer); the compute is capped at 0.25 CU.

## Setup (once)

1. **GitHub token.** github.com > Settings > Developer settings > Fine-grained tokens >
   Generate new token. Resource owner: AverageNftEnjoyer. Repository access: Only select
   repositories > Face-Off. Permissions > Repository permissions > **Actions: Read and
   write** (Metadata: read is added by itself). Expiration: the longest offered; note the
   date, the trigger stops (and GitHub's schedule carries on) when it expires.
2. **Cloudflare account** (free): dash.cloudflare.com.
3. **Deploy** from the repository root:
   ```
   cd scripts/live-trigger
   npx wrangler login
   npx wrangler deploy
   npx wrangler secret put GH_TOKEN      # paste the token from step 1
   ```
4. **Check:** open the Worker's address (printed by `wrangler deploy`). It shows what the
   next tick would decide and starts nothing. `npx wrangler tail` streams each tick's line
   (`dispatched`, or why not).

To stop it: `npx wrangler delete` in `scripts/live-trigger`, or remove the cron in the
Cloudflare dashboard. To change the cadence: edit `wrangler.toml` and `npx wrangler deploy`.
