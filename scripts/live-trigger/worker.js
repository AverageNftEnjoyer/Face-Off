// Live trigger (Cloudflare Worker, cron every 5 minutes): starts the GitHub live refresh
// (.github/workflows/live-refresh.yml) only while a tracked match can change on the page.
//
// The windows come from the site's own status.json ("watch": viewer/write_status.py from
// viewer/events.py watch_windows, the rule the live refresh itself applies), so this file holds
// no match logic of its own. Cadence inside a window:
//   HOT_GAP_MIN   minutes between runs from the window's start until HOT_HOURS after the
//                 match's scheduled start (when results land);
//   COLD_GAP_MIN  minutes between runs in the rest of the window (a late or overdue result).
// A run already queued or running, or one started within the gap (the GitHub schedule's own
// runs included), means no new run. Anything unexpected (status.json unreadable, GitHub
// refusing) does nothing: GitHub's schedule on live-refresh.yml stays the backup.
//
// Settings: wrangler.toml [vars]; secret GH_TOKEN (fine-grained token, this repository only,
// Actions: read and write). Setup: docs/live-trigger.md.

const ACTIVE = new Set(["queued", "in_progress", "requested", "waiting", "pending"]);
const SLACK_MS = 30 * 1000;   // cron ticks drift a few seconds: a run 4 min 31 s ago counts as 5 min

function gapFor(windows, now, env) {
  const hotMs = Number(env.HOT_HOURS || 4) * 3600 * 1000;
  let gap = null;
  for (const w of windows) {
    const start = w.start ? Date.parse(w.start) : null;
    const hot = start !== null && now <= start + hotMs;
    const g = Number(hot ? env.HOT_GAP_MIN || 5 : env.COLD_GAP_MIN || 30);
    gap = gap === null ? g : Math.min(gap, g);
  }
  return gap;
}

async function openWindows(env, now) {
  const r = await fetch(`${env.STATUS_URL}?t=${now}`, { headers: { "Cache-Control": "no-cache" } });
  if (!r.ok) throw new Error(`status.json: HTTP ${r.status}`);
  const status = await r.json();
  return (status.watch || []).filter(w => Date.parse(w.from) <= now && now <= Date.parse(w.to));
}

function gh(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.WORKFLOW}${path}`, {
    ...init,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${env.GH_TOKEN}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "faceoff-live-trigger",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
    },
  });
}

async function tick(env, now, dryRun) {
  const windows = await openWindows(env, now);
  if (!windows.length) return { action: "none", why: "no match window open" };
  const gap = gapFor(windows, now, env);
  const open = windows.map(w => `${w.match} (${w.event})`);
  if (dryRun) return { action: "would check GitHub", gap_minutes: gap, open };

  const lr = await gh(env, "/runs?per_page=10");
  if (!lr.ok) throw new Error(`GitHub runs: HTTP ${lr.status}`);
  const runs = (await lr.json()).workflow_runs || [];
  const busy = runs.find(r => ACTIVE.has(r.status));
  if (busy) return { action: "none", why: `run ${busy.id} is ${busy.status}`, open };
  const last = runs.length ? Date.parse(runs[0].created_at) : 0;
  if (now - last < gap * 60 * 1000 - SLACK_MS) {
    return { action: "none", why: `last run ${Math.round((now - last) / 60000)} min ago, gap ${gap} min`, open };
  }
  const d = await gh(env, "/dispatches", { method: "POST", body: JSON.stringify({ ref: env.REF || "main" }) });
  if (d.status !== 204) throw new Error(`GitHub dispatch: HTTP ${d.status} ${await d.text()}`);
  return { action: "dispatched", gap_minutes: gap, open };
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(
      tick(env, controller.scheduledTime, false)
        .then(r => console.log(JSON.stringify(r)))
        .catch(e => console.error(`live trigger: ${e.message}`)),
    );
  },
  // A browser visit shows what the next tick would decide; it never starts a run or calls GitHub.
  async fetch(request, env) {
    try {
      return Response.json(await tick(env, Date.now(), true));
    } catch (e) {
      return Response.json({ action: "error", why: e.message }, { status: 502 });
    }
  },
};
