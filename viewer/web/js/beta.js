/* ---------------- beta (#beta): unlisted, invited testers only ----------------
   Nothing beta is in this page's data. A beta key (api/_beta.py) is checked by the server on every
   request to /api/oddslog_api, which returns nothing without a valid one; this page only keeps the key in
   this browser ("faceoff.beta", Privacy Policy Section 3) and shows what the server returns for it. */
const BETA = { key: null, state: "idle", data: null, why: "" };
try { BETA.key = localStorage.getItem("faceoff.beta"); } catch (_) { /* not kept */ }
/* Odds log panel: asked for only after the key is accepted, once per visit. /api/oddslog_api checks the key and relays an
   aggregate summary of the props odds log kept on our own server (props/props_oddslog.py); none of it is in this page.
   The key check (betaCheck) is the same request, so a key that is accepted already has its answer here. */
const ODD = { state: "idle", data: null };   // idle | loading | ok | empty | error
async function oddsLoad() {
  if (ODD.state === "loading" || !BETA.key) return;
  ODD.state = "loading";
  try {
    const r = await fetch("/api/oddslog_api", { headers: { Authorization: `Bearer ${BETA.key}` }, cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer" });
    if (r.status === 200) {
      const j = await r.json();
      ODD.data = j && j.summary && j.summary.v === 1 ? j.summary : null;
      ODD.state = ODD.data ? "ok" : "empty";
    } else ODD.state = "error";
  } catch (_) { ODD.state = "error"; }
  if (location.hash === "#beta") rerender();
}
const odP = (x, d = 1) => x == null ? "n/a" : `${x >= 0 ? "+" : "-"}${Math.abs(x * 100).toFixed(d)}%`;
const odI = (lo, hi) => lo == null || hi == null ? "interval needs 2 or more matches" : `[${odP(lo)}, ${odP(hi)}]`;
const odT = iso => iso ? String(iso).replace("T", " ").slice(0, 16) + " UTC" : "never";
function odChart(sm) {
  const b = sm.backtest, pts = [{ n: b.n, roi: b.roi, lo: b.lo, hi: b.hi }].concat(sm.spot.series || []);
  const W = Math.max(300, Math.min(720, innerWidth - 64)), H = 230, L = 46, R = 10, T = 12, B = 30;
  const nMax = Math.max(pts[pts.length - 1].n, b.n + 25);
  const yLo = Math.min(0, ...pts.map(p => p.lo)) - .02, yHi = Math.max(...pts.map(p => p.hi)) + .02;
  const X = n => L + (n - b.n) / (nMax - b.n) * (W - L - R), Y = v => T + (yHi - v) / (yHi - yLo) * (H - T - B);
  const band = pts.map(p => `${X(p.n).toFixed(1)},${Y(p.hi).toFixed(1)}`).concat(pts.slice().reverse().map(p => `${X(p.n).toFixed(1)},${Y(p.lo).toFixed(1)}`)).join(" ");
  const line = pts.map(p => `${X(p.n).toFixed(1)},${Y(p.roi).toFixed(1)}`).join(" ");
  const step = [.05, .1, .2].find(v => (yHi - yLo) / v <= 6) || .25, ys = [];
  for (let v = Math.ceil(yLo / step) * step; v <= yHi; v += step) ys.push(v);
  const last = pts[pts.length - 1];
  return `<svg class="od-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Running return per dollar with its 90 percent interval, from the backtest's ${b.n} plays through each forward play">
    ${ys.map(v => `<line x1="${L}" x2="${W - R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" stroke="${Math.abs(v) < 1e-9 ? "var(--dim)" : "var(--line)"}" stroke-width="1"/><text x="${L - 6}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${(v * 100).toFixed(0)}%</text>`).join("")}
    <polygon points="${band}" fill="var(--acc)" fill-opacity=".16" stroke="none"/>
    <polyline points="${line}" fill="none" stroke="var(--acc)" stroke-width="2" stroke-linejoin="round"/>
    <circle cx="${X(last.n).toFixed(1)}" cy="${Y(last.roi).toFixed(1)}" r="3.5" fill="var(--acc)"/>
    <text x="${L}" y="${H - 8}">${b.n} (backtest)</text><text x="${W - R}" y="${H - 8}" text-anchor="end">${last.n} plays</text></svg>`;
}
function oddsPanel() {
  if (ODD.state === "idle") setTimeout(oddsLoad, 0);
  const head = `<h3>Odds log</h3>`;
  if (ODD.state === "idle" || ODD.state === "loading") return `${head}<p class="bt-msg">Loading the odds log…</p>`;
  if (ODD.state === "error") return `${head}<p class="bt-msg err" role="alert">The odds log could not be reached. <button type="button" class="od-link" data-oddsretry="1">Try again</button></p>`;
  if (ODD.state === "empty") return `${head}<p>No summary yet: the logger writes one at the end of each daily run on our server, and it has not run since this was set up.</p>`;
  const sm = ODD.data, sp = sm.spot, c = sm.combined, b = sm.backtest, h = sm.health, r = sp.record;
  const fwd = c.forward_more_plays, ref = c.reference_plays;
  const need = [
    c.more_plays === 0 ? `The combined interval already excludes zero, but forward plays carry only ${(c.fwd_weight * 100).toFixed(0)}% of it: the rest is the backtest, whose rule was picked on the same data.`
      : c.more_plays == null ? `The combined return is at or below zero, so more plays would not make its interval exclude zero at this return.`
      : `About ${c.more_plays} more plays until the combined interval excludes zero, if the return stays where it is.`,
    fwd == null ? `Forward plays alone: too early to say (${r ? r.n : 0} settled so far).`
      : fwd === 0 ? `Forward plays alone: their own interval already excludes zero.`
      : `Forward plays alone: about ${fwd} more at the return seen so far (${odP(r.roi)}).`,
    `If the forward return matches the backtest's out-of-sample half (${odP(c.reference_roi)}), about ${ref} forward plays are needed for the forward interval alone to exclude zero${c.reference_days ? `, roughly ${Math.round(c.reference_days)} days at ${sp.per_day.toFixed(2)} plays a day` : " (a daily rate shows once a week of plays has settled)"}.`,
  ];
  const months = (sp.months || []).map(m => `<tr><td>${esc(m.m)}</td><td class="n">${m.n}</td><td class="n">${m.w}-${m.l}</td><td class="n">${odP(m.roi)}</td><td>${odI(m.lo, m.hi)}</td></tr>`).join("");
  const last = (sp.last || []).map(p => `<tr><td>${esc(p.d)}</td><td>${esc(p.m)}</td><td class="n">${p.price.toFixed(2)}</td><td class="n">${p.lim == null ? "n/a" : p.lim.toFixed(2)}</td><td class="${p.res === "won" ? "win" : p.res === "lost" ? "loss" : ""}">${esc(p.res)}</td></tr>`).join("");
  const mk = (sm.markets || []).map(m => `<tr><td>${esc(m.label)}</td><td class="n">${m.rows}</td><td class="n">${m.plays ? m.plays.n : 0}</td><td class="n">${m.plays ? odP(m.plays.roi) : m.priced_only ? "prices only" : "n/a"}</td><td>${m.plays ? odI(m.plays.lo, m.plays.hi) : ""}</td><td>${esc(m.verdict)}</td></tr>`).join("");
  const metered = h.metered >= h.cap ? `${h.metered} of ${h.cap} (at the cap: no more until next month)` : `${h.metered} of ${h.cap}`;
  return `<div class="od">${head}
    <p>One backtested gap in one market, tested forward on matches it never saw: Stake's under 2.5 maps in best-of-3 series, when its price is at or above our limit. It is unproven. The backtest chose the rule on the same data it measured, and its out-of-sample half (${odP(b.holdout_roi)} ${odI(b.holdout_lo, b.holdout_hi)}) includes zero. Gaps in markets, do your own research. This is information, not advice.</p>
    <div class="od-ev ${esc(c.label)}"><span class="od-lab">Evidence so far: ${esc(c.label)}</span>
      <span class="od-big">${c.n} plays, ${odP(c.roi)} per $1 ${odI(c.lo, c.hi)}</span>
      <span class="od-note">Backtest ${b.n} plays ${odP(b.roi)} ${odI(b.lo, b.hi)} (${esc(b.doc)}, ${esc(b.date)}) plus ${r ? r.n : 0} forward plays as one running total, 90% interval. The label reads the interval and how much of it the forward plays carry; it is not a play count.</span>
      ${need.map(t => `<span>${esc(t)}</span>`).join("")}</div>
    <h3>Forward record: BO3 under 2.5 at or above the limit</h3>
    <div class="od-kv">
      <div><span>Plays</span><b>${r ? r.n : 0}</b><small>${sp.open ? sp.open + " not settled; " : ""}${sp.logged} BO3s logged with a model chance</small></div>
      <div><span>Won-lost</span><b>${r ? r.w + "-" + r.l : "n/a"}</b><small>${r ? r.fixtures + " matches" : "no settled plays yet"}</small></div>
      <div><span>Return per $1</span><b>${r ? odP(r.roi) : "n/a"}</b><small>${r ? odI(r.lo, r.hi) + " (90%)" : ""}</small></div>
      <div><span>Every logged under</span><b>${sp.every ? odP(sp.every.roi) : "n/a"}</b><small>${sp.every ? sp.every.n + " BO3s, rated or not" : ""}</small></div></div>
    ${months ? `<div class="od-tw"><table><thead><tr><th>Month</th><th class="n">Plays</th><th class="n">W-L</th><th class="n">Return per $1</th><th>90% interval</th></tr></thead><tbody>${months}</tbody></table></div>` : ""}
    <h3>Running return and its interval</h3>
    ${odChart(sm)}
    <p class="od-note">The line is the combined return per $1 after each settled play, the band its 90% interval; it starts at the backtest (${b.n} plays) and narrows as plays are added.</p>
    <h3>Last plays</h3>
    ${last ? `<div class="od-tw"><table><thead><tr><th>Date</th><th>Match</th><th class="n">Price</th><th class="n">Limit</th><th>Result</th></tr></thead><tbody>${last}</tbody></table></div>` : `<p>No plays at or above the limit yet.</p>`}
    <h3>Logger</h3>
    <div class="od-kv">
      <div><span>Last run</span><b>${esc(odT(h.last_run))}</b><small>${h.stop ? esc(h.stop) : "daily, on our server"}</small></div>
      <div><span>Matches logged</span><b>${h.matches}</b><small>${h.settled} with a result${h.first_match ? ", since " + esc(h.first_match) : ""}</small></div>
      <div><span>Metered requests</span><b>${esc(metered)}</b><small>${esc(h.month)}, our own cap</small></div></div>
    <h3>Every market logged</h3>
    <div class="od-tw"><table><thead><tr><th>Market</th><th class="n">Rows</th><th class="n">Plays</th><th class="n">Return per $1</th><th>90% interval</th><th>Backtest verdict at Stake</th></tr></thead><tbody>${mk}</tbody></table></div>
    <p class="od-note">Rows are prices logged; plays are rows at or above the rule's limit. Pass means the backtest found no gap worth watching at Stake; Monitor means watch it, small. Updated ${esc(odT(sm.at))}.</p></div>`;
}
document.addEventListener("click", e => {
  if (!e.target.closest || !e.target.closest("[data-oddsretry]")) return;
  ODD.state = "idle"; rerender();
});
/* The key check is the odds log's own request: /api/oddslog_api answers 401 to a refused key before it asks our
   server for anything. 200 is an accepted key with its summary; a 502 with the endpoint's own UNAVAILABLE body is an
   accepted key whose odds log could not be reached (the panel offers a retry). Anything else is an error. */
async function betaCheck(key, remember) {
  BETA.state = "checking";
  try {
    const r = await fetch("/api/oddslog_api", { headers: { Authorization: `Bearer ${key}` }, cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer" });
    const j = r.status === 200 || r.status === 502 ? await r.json().catch(() => null) : null;
    if (r.status === 200 || (r.status === 502 && j && j.error && j.error.code === "UNAVAILABLE")) {
      Object.assign(BETA, { key, state: "ok", data: null, why: "" });
      if (r.status === 200) {
        ODD.data = j && j.summary && j.summary.v === 1 ? j.summary : null;
        ODD.state = ODD.data ? "ok" : "empty";
      } else ODD.state = "error";
      if (remember) try { localStorage.setItem("faceoff.beta", key); } catch (_) { /* this visit only */ }
    } else if (r.status === 401) {
      Object.assign(BETA, { key: null, state: "denied", data: null, why: "" });
      try { localStorage.removeItem("faceoff.beta"); } catch (_) { /* nothing kept */ }
    } else Object.assign(BETA, { state: "error", why: `the server answered ${r.status}` });
  } catch (_) {
    Object.assign(BETA, { state: "error", why: "the beta service could not be reached (it runs on the live site only)" });
  }
  if (location.hash === "#beta") rerender();
}
function viewBeta() {
  if (BETA.key && BETA.state === "idle") { BETA.state = "checking"; setTimeout(() => betaCheck(BETA.key, false), 0); }
  const terms = `Beta features are unfinished and only for people we invited. Anything shown here is information for review, not advice
    or a recommendation to trade or wager (Terms of Service, Sections 5 and 5A).`;
  let body;
  if (BETA.state === "checking") body = `<p class="bt-msg">Checking your beta key…</p>`;
  else if (BETA.state === "ok") {
    body = `<p class="bt-msg">Connected as a beta tester.</p>
      <p>No other beta features right now. Polymarket prices beside the model are open to everyone in a match's Market tab.</p>
      ${oddsPanel()}
      <div class="pbtns"><button type="button" class="btn" data-betaforget="1">Forget this key</button></div>`;
  } else {
    const msg = BETA.state === "denied" ? `<p class="bt-msg err" role="alert">That key was not accepted.</p>`
      : BETA.state === "error" ? `<p class="bt-msg err" role="alert">Could not check the key: ${esc(BETA.why)}.</p>` : "";
    body = `<form id="betaForm" class="bt-form" autocomplete="off">
        <label class="bt-f"><span>Beta key</span><input type="password" name="key" spellcheck="false" autocomplete="off" required></label>
        <button type="submit" class="btn acc">Unlock</button></form>${msg}
      <p>Beta access is by invitation. Without a key there is nothing here.</p>`;
  }
  return `<div class="rk us beta">${pageHead("Beta")}
    <section class="ho-p"><div class="ho-h">${HI.spark}<div><h2>Beta access</h2><p>${terms}</p></div></div>${body}</section></div>`;
}
document.addEventListener("submit", e => {
  if (!e.target || e.target.id !== "betaForm") return;
  e.preventDefault();
  const k = String(new FormData(e.target).get("key") || "").trim();
  if (k) { BETA.state = "checking"; rerender(); betaCheck(k, true); }
});
document.addEventListener("click", e => {
  if (!e.target.closest || !e.target.closest("[data-betaforget]")) return;
  try { localStorage.removeItem("faceoff.beta"); } catch (_) { /* nothing kept */ }
  Object.assign(BETA, { key: null, state: "idle", data: null, why: "" });
  Object.assign(ODD, { state: "idle", data: null });
  rerender();
});

