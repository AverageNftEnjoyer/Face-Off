/* ---------------- track record ----------------
   Built only from finished matches on this site that carry the model's
   pre-match call (each call uses results dated before the match day).
   Calls dated on or before the day the model's weights were last fitted
   (DATA.track.fit_end) are in-sample and are left out.

   The page's own track-record settings, in one place. Each is a display
   choice; the calibration buckets and their pass rule come from the
   evaluation code (DATA.track, from walkforward.py), not from here. */
const TRACK = {
  minTeamCalls: 8,   // best / worst lists skip teams with fewer calls: a share from a handful is noise
  page: 10,          // team table rows a page (sized to the Stats tab box)
  logPage: 10,       // call log rows a page (sized to the Stats tab box)
  streak: 20,        // calls in the "current run" strip
  cards: 15,         // best calls rows a page (10-20, fitted to the Stats tab box)
  lb: 15,            // most consistent rows a page (10-20, fitted to the Stats tab box)
  evPage: 6,         // By tournament rows a page, under the season chart (fitted to the Stats tab box)
  roll: [10, 40, 5], // season trend: share right over the previous w calls, w = n / 5 kept within 10..40
  z: 1.959964,       // 95% Wilson interval, the same z as backtest.wilson
  eps: 1e-15,        // log-loss probability clip, the same as backtest.log_loss
};
const TR = DATA.track;
const BUCKETS = TR.buckets.map(([lo, hi], i, all) => [lo, hi, i === all.length - 1 && hi >= 1 ? `${Math.round(lo * 100)}% and up` : `${Math.round(lo * 100)}-${Math.round(hi * 100)}%`]);
// a pick chance in bucket i (the top bucket includes its upper edge, so a 100% call still counts)
const inBucket = (p, i) => p >= BUCKETS[i][0] && (p < BUCKETS[i][1] || (i === BUCKETS.length - 1 && p <= BUCKETS[i][1]));
let CALLS = null, CALLS_INSAMPLE = 0;
function callLog() {
  if (CALLS) return CALLS;
  const out = [];
  CALLS_INSAMPLE = 0;
  for (const m of Object.values(MATCH)) {
    if (!m.finished || !m.pred || !m.t1 || !m.t2 || m.w1 === m.w2) continue;
    if (TR.fit_end && (m.day || "") <= TR.fit_end) { CALLS_INSAMPLE++; continue; }
    const bo = [1, 3, 5].includes(m.bo) ? m.bo : 3;
    const pr = decode(m.pred), w = winnerOf(m), pf = pFor(pr, bo).p;
    const pickA = pr.p >= .5, pick = pickA ? m.t1 : m.t2, opp = pickA ? m.t2 : m.t1;
    const set = scoreSet(pr, bo);
    const top = set[predictedIdx(set, pr.p)];
    const elo = m.pred.e || null, q = typeof m.pred.q === "number" ? m.pred.q : null;
    out.push({
      id: m.id, day: m.day || "", when: m.when || "", e: EV_BY[m.ev], stage: m.stage, a: m.t1, b: m.t2, w, bo,
      // for scoring: the stated chance for team a (format played), the Elo-only chance for team a, the outcome
      pA: pf, qA: q, y: w === m.t1 ? 1 : 0,
      qPick: q == null ? null : pickA ? q : 1 - q,
      // the stated chance is for the format actually played (BO1 calls are less sure, BO5 more)
      pick, opp, pickP: pickA ? pf : 1 - pf, pickShown: displayPercent([pf, 1 - pf])[pickA ? 0 : 1],
      predTeam: winOf(top) ? m.t1 : m.t2, predScore: scoreFrom(top, winOf(top)),
      score: `${Math.max(m.w1, m.w2)}-${Math.min(m.w1, m.w2)}`, hit: pick === w,
      // bonus: the predicted score (the pick's most likely winning score) also happened
      exact: (winOf(top) ? m.t1 : m.t2) === w && scoreFrom(top, winOf(top)) === `${Math.max(m.w1, m.w2)}-${Math.min(m.w1, m.w2)}`,
      pickElo: elo ? elo[pickA ? 0 : 1] : null, oppElo: elo ? elo[pickA ? 1 : 0] : null,
    });
  }
  out.sort((x, y) => (x.day + x.when).localeCompare(y.day + y.when) || String(x.id).localeCompare(String(y.id)));
  return CALLS = out;
}
function wilsonJS(k, n, z = TRACK.z) {
  if (!n) return [0, 1];
  const ph = k / n, den = 1 + z * z / n, c = (ph + z * z / (2 * n)) / den;
  const h = z * Math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den;
  return [Math.max(0, c - h), Math.min(1, c + h)];
}
const acc2 = (h, n) => n ? (h / n * 100).toFixed(2) : "-";
// Stats colour for a share of right calls (as shown, e.g. "63.51"): above 60 green, above 50 amber, 50 and under red
const pcc = s => { const v = parseFloat(s); return isNaN(v) ? "" : v > 60 ? "pc-hi" : v > 50 ? "pc-mid" : "pc-lo"; };
/* numeric ISO dates on this page: days are already "YYYY-MM-DD"; trim any time part */
const isoDate = s => String(s || "").slice(0, 10) || "-";
const rec = { kind: "", ev: "", team: "", res: "", exact: "", bo: "", band: "", from: "", to: "", limit: TRACK.page, tsort: "n", tlimit: TRACK.page };

/* Proper scores of a set of calls, on team a's stated chance for the format
   played (the same Brier and log loss as backtest.py), next to the Elo-only
   baseline on the same calls. Lower is better for both. */
const brierOf = (ps, ys) => ps.reduce((s, p, i) => s + (p - ys[i]) ** 2, 0) / ps.length;
const llOf = (ps, ys) => ps.reduce((s, p, i) => { const q = Math.min(1 - TRACK.eps, Math.max(TRACK.eps, p)); return s - (ys[i] ? Math.log(q) : Math.log(1 - q)); }, 0) / ps.length;
function scoreCalls(calls) {
  const n = calls.length, h = calls.filter(c => c.hit).length;
  const out = { n, h, ci: wilsonJS(h, n), said: n ? calls.reduce((s, c) => s + c.pickP, 0) / n : null };
  if (!n) return out;
  const ys = calls.map(c => c.y);
  out.brier = brierOf(calls.map(c => c.pA), ys);
  out.ll = llOf(calls.map(c => c.pA), ys);
  // the baseline is scored only when every call carries it, so both numbers cover the same calls
  if (calls.every(c => c.qA != null)) {
    const qs = calls.map(c => c.qA);
    out.brierE = brierOf(qs, ys); out.llE = llOf(qs, ys);
    out.hE = calls.filter(c => (c.qA >= .5) === (c.y === 1)).length;
  }
  return out;
}
const f3 = v => v == null ? "-" : v.toFixed(3);
// model minus baseline, signed, coloured: negative (lower) is better for the model
const edge = (m, e) => m == null || e == null ? "" : `<span class="${m < e ? "win" : m > e ? "loss" : "dim"}">${m - e > 0 ? "+" : ""}${(m - e).toFixed(3)}</span>`;
const pctRange = ci => `${(ci[0] * 100).toFixed(1)}-${(ci[1] * 100).toFixed(1)}%`;



const RANGES = [["7", "7D"], ["30", "30D"], ["90", "90D"], ["all", "Season"]];
const daysBefore = (day, n) => new Date(Date.parse(day + "T00:00:00Z") - n * 864e5).toISOString().slice(0, 10);
function timeChart(calls) {
  const n = calls.length, w = Math.max(TRACK.roll[0], Math.min(TRACK.roll[1], Math.floor(n / TRACK.roll[2])));
  if (n < w + 2) return `<p class="empty">Not enough finished calls to draw a trend yet.</p>`;
  const roll = [];
  let h = 0;
  for (let i = 0; i < n; i++) {
    h += calls[i].hit; if (i >= w) h -= calls[i - w].hit;
    if (i >= w - 1) roll.push({ v: h / w, c: calls[i] });
  }
  const r = rec.range || "all";
  const cut = r === "all" ? "" : daysBefore(calls[n - 1].day, +r);
  const pts = roll.filter(p => p.c.day > cut);
  const seg = `<div class="seg" role="group" aria-label="Time range">${RANGES.map(([k, l]) => `<button type="button" data-range="${k}" aria-pressed="${r === k}">${l}</button>`).join("")}</div>`;
  const label = r === "all" ? "Whole season" : `Last ${r} days`;
  if (pts.length < 2) return `<div class="chart-head">${seg}</div><p class="empty">Fewer than two calls in this range. Pick a longer range.</p>`;
  const W = 640, H = 210, L = 44, R = 58, Tp = 18, B = 30;
  const all = calls.filter(c => c.hit).length / n;
  const lo = Math.min(.4, Math.floor(Math.min(...pts.map(p => p.v)) * 10) / 10);
  const x = k => L + k / (pts.length - 1) * (W - L - R), y = v => Tp + (1 - v) / (1 - lo) * (H - Tp - B);
  let g = "";
  for (let v = lo; v <= 1.0001; v += .1) g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line2)" stroke-dasharray="2 5"/><text x="${L - 10}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="var(--dim)">${Math.round(v * 100)}%</text>`;
  g += `<line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="var(--line2)"/>`;
  // axis labels: days for short ranges, months for long ones, never closer than 56 units
  const long = r === "all" || r === "90", tickKey = d => long ? d.slice(0, 7) : d;
  // placed newest first, so the current month (often a few days at the right edge) always gets its label
  const ticks = [];
  let lastK = "";
  pts.forEach((p, k) => { const tk = tickKey(p.c.day); if (tk !== lastK) { lastK = tk; ticks.push([Math.min(x(k), W - R - 14), tk]); } });
  let nextX = 1e9;
  for (const [tx, tk] of ticks.reverse()) { if (nextX - tx < 56) continue; nextX = tx;
    g += `<text x="${tx.toFixed(1)}" y="${H - 9}" text-anchor="middle" font-size="11" fill="var(--dim)">${long ? MONTHS[+tk.slice(5, 7) - 1] : fmtDay(tk)}</text>`; }
  // the 50% line (a coin flip) and the season's share right, both faint
  g += `<line x1="${L}" x2="${W - R}" y1="${y(.5)}" y2="${y(.5)}" stroke="var(--loss)" stroke-opacity=".4"/>`;
  g += `<line x1="${L}" x2="${W - R}" y1="${y(all)}" y2="${y(all)}" stroke="var(--dim)" stroke-opacity=".7" stroke-dasharray="5 5"/>`;
  const P = pts.map((p, k) => [x(k), y(p.v)]), path = tmCurve(P), last = P[P.length - 1], lp = pts[pts.length - 1], good = lp.v >= .5;
  g += `<defs><linearGradient id="rcFill" x1="0" y1="${Tp}" x2="0" y2="${y(.5)}" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="var(--acc)" stop-opacity=".34"/><stop offset="1" stop-color="var(--acc)" stop-opacity=".04"/></linearGradient>
    <linearGradient id="rcStroke" x1="${L}" y1="0" x2="${W - R}" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="var(--acc)" stop-opacity=".55"/><stop offset="1" stop-color="var(--acc)"/></linearGradient>
    <linearGradient id="rcFillDn" x1="0" y1="${y(.5)}" x2="0" y2="${H - B}" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="var(--loss)" stop-opacity=".06"/><stop offset="1" stop-color="var(--loss)" stop-opacity=".34"/></linearGradient>
    <clipPath id="rcUp"><rect x="0" y="0" width="${W}" height="${y(.5).toFixed(1)}"/></clipPath><clipPath id="rcDn"><rect x="0" y="${y(.5).toFixed(1)}" width="${W}" height="${H}"/></clipPath></defs>`;
  // green above the 50% line, red below it: each part of the line and its fill clipped at 50%
  // the fill runs between the line and the 50% line, so it only shows red where the share is below 50%
  const area = `${path} L${last[0].toFixed(1)},${y(.5).toFixed(1)} L${P[0][0].toFixed(1)},${y(.5).toFixed(1)} Z`;
  g += `<path d="${area}" fill="url(#rcFill)" clip-path="url(#rcUp)"/><path d="${area}" fill="url(#rcFillDn)" clip-path="url(#rcDn)"/>`;
  g += `<path d="${path}" fill="none" stroke="url(#rcStroke)" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" clip-path="url(#rcUp)"/>`;
  g += `<path d="${path}" fill="none" stroke="var(--loss)" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" clip-path="url(#rcDn)"/>`;
  const lc = good ? "var(--acc)" : "var(--loss)";
  g += `<line x1="${last[0].toFixed(1)}" x2="${W - R + 6}" y1="${last[1].toFixed(1)}" y2="${last[1].toFixed(1)}" stroke="${lc}" stroke-opacity=".5" stroke-dasharray="2 3"/>`;
  g += `<circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3.6" fill="${lc}" stroke="var(--panel)" stroke-width="1.5"/>`;
  g += `<g transform="translate(${W - R + 8},${(last[1] - 11).toFixed(1)})"><rect width="${R - 12}" height="22" rx="4" fill="var(--bg)" stroke="${good ? "var(--acc)" : "var(--loss)"}" stroke-opacity=".7"/><text x="${(R - 12) / 2}" y="15" text-anchor="middle" font-size="11.5" font-weight="700" fill="${good ? "var(--acc)" : "var(--loss)"}">${(lp.v * 100).toFixed(1)}%</text></g>`;
  g += `<g class="hover" visibility="hidden"><line y1="${Tp}" y2="${H - B}" stroke="var(--text)" stroke-opacity=".35" stroke-dasharray="3 3"/><circle r="4" fill="var(--acc)" stroke="var(--panel)" stroke-width="2"/></g>`;
  const data = pts.map((p, k) => [+P[k][0].toFixed(1), +P[k][1].toFixed(1), p.c.day, (p.v * 100).toFixed(2), `${p.c.a} vs ${p.c.b}`, p.c.hit ? 1 : 0]);
  return `<div class="chart-head">${seg}</div>
    <div class="rc-wrap"><svg class="chart rchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${label}: share right over the previous ${w} calls, latest ${(lp.v * 100).toFixed(2)}%" data-pts="${esc(JSON.stringify(data))}" data-geo="${W},${H},${L},${R}">${g}</svg><div class="tm-tip" hidden></div></div>`;
}

// ‹ › for a list on the Stats page: key = rec field holding the offset
const recPager = (key, off, size, total, label) => total > size ? `<span class="ho-pg" role="group" aria-label="${esc(label)}"><button type="button" data-rpg="${key}" data-d="-1" aria-label="Previous"${off <= 0 ? " disabled" : ""}>${HI.prev}</button><button type="button" data-rpg="${key}" data-d="1" data-size="${size}" aria-label="Next"${off + size >= total ? " disabled" : ""}>${HI.next}</button></span>` : "";

function leaderboard(calls) {
  const by = {};
  for (const c of calls) for (const t of [c.a, c.b]) { const r = by[t] = by[t] || { t, n: 0, h: 0 }; r.n++; r.h += c.hit; }
  const rows = Object.values(by).filter(r => r.n >= TRACK.minTeamCalls && !(T[r.t] && T[r.t].inactive));
  const LB = TRACK.lb, ob = Math.min(rec.lbBest || 0, Math.max(0, rows.length - 1));
  const best = [...rows].sort((p, q) => q.h / q.n - p.h / p.n || q.n - p.n).slice(ob, ob + LB);
  const row = r => { const [lo, hi] = wilsonJS(r.h, r.n); return `<div class="row">${logo(r.t, "sm")}<a class="nm" href="${T[r.t] ? `#t-${T[r.t].slug}` : "#record"}">${esc(r.t)}</a>
    <span class="rec">${r.h} of ${r.n}</span><span class="v ${pcc(acc2(r.h, r.n))}">${acc2(r.h, r.n)}%</span>
    <span class="trk" title="Range consistent with ${r.n} calls: ${(lo * 100).toFixed(2)}% to ${(hi * 100).toFixed(2)}%"><span class="ci" style="left:${(lo * 100).toFixed(1)}%;width:${((hi - lo) * 100).toFixed(1)}%"></span><span class="pt" style="left:${(r.h / r.n * 100).toFixed(1)}%"></span></span></div>`; };
  return rows.length ? `
    <section class="panel" id="rec-best"><h2>Most consistent <span class="dim">${ob + 1}–${Math.min(ob + LB, rows.length)} of ${rows.length}</span>${recPager("lbBest", ob, LB, rows.length, "Page through the most consistent teams")}</h2>
      <p class="rbar">Teams with ${TRACK.minTeamCalls} or more calls, by the share the model called right</p>
      <div class="lb best"><div class="row lh" aria-hidden="true"><span></span><span>Team</span><span>95% range</span><span class="r">Record</span><span class="r">Share</span></div>${best.map(row).join("")}</div></section>`
    : `<section class="panel" id="rec-best"><h2>Most consistent</h2><p class="empty">No team has ${TRACK.minTeamCalls} calls yet.</p></section>`;
}

// Best calls: the model backed the lower-rated team and it won, biggest rating gap first; one line a call
function bestCalls(calls) {
  const all = calls.filter(c => c.hit && c.pickElo != null && c.pickElo < c.oppElo).sort((p, q) => (q.oppElo - q.pickElo) - (p.oppElo - p.pickElo));
  const off = Math.min(rec.bcOff || 0, Math.max(0, all.length - 1)), shown = all.slice(off, off + TRACK.cards);
  return `<section class="panel" id="rec-bc"><h2>Best calls <span class="dim">${all.length ? `${off + 1}–${Math.min(off + TRACK.cards, all.length)} of ${all.length}` : "none"}</span>${recPager("bcOff", off, TRACK.cards, all.length, "Page through the best calls")}</h2>
    <p class="rbar">The model backed the lower-rated team and it won, biggest rating gap first</p>
    ${all.length ? `<div class="bcl"><div class="row lh" aria-hidden="true"><span></span><span>Call</span><span>Gap</span><span class="r">Model</span><span class="r">Score</span></div>${shown.map(c => `<a class="row" href="#m-${c.id}" title="${esc(`${c.e.name}, ${c.stage}, ${isoDate(c.day)}. Model: ${c.pick} ${c.pickShown}%, rated ${c.pickElo} against ${c.oppElo}`)}">${logo(c.pick, "sm")}<span class="nm"><b>${esc(c.pick)}</b> <span class="dim">over</span> ${esc(c.opp)}</span>
      <span class="gap" title="Rating gap">−${c.oppElo - c.pickElo}</span><span class="dim">${c.pickShown}%</span><b class="sc">${c.score}</b></a>`).join("")}</div>`
    : `<p class="empty">The model hasn't backed a lower-rated team that went on to win yet.</p>`}</section>`;
}

// the call log's filters (rec), applied to the whole record; newest first
function filteredCalls(calls) {
  return calls.filter(c => (!rec.ev || c.e.slug === rec.ev) && (!rec.team || c.a.toLowerCase().includes(rec.team.trim().toLowerCase()) || c.b.toLowerCase().includes(rec.team.trim().toLowerCase()))
    && (!rec.bo || String(c.bo) === rec.bo) && (rec.band === "" || inBucket(c.pickP, +rec.band))
    && (!rec.from || c.day >= rec.from) && (!rec.to || c.day <= rec.to)
    && (!rec.res || (rec.res === "hit") === c.hit) && (!rec.exact || (rec.exact === "hit") === c.exact)).reverse();
}
const FILTER_KEYS = ["kind", "ev", "team", "bo", "band", "from", "to", "res", "exact"];

// every call in the current filter as CSV: the raw numbers anyone can re-score
function callsCsv(list) {
  const cell = v => { const s = v == null ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  const head = ["date", "tournament", "stage", "best_of", "team_a", "team_b", "model_p_a", "elo_only_p_a",
    "elo_a", "elo_b", "pick", "pick_p", "winner", "series_score", "pick_right", "match_id", "type"];
  const rows = list.map(c => [c.day, c.e.name, c.stage, c.bo, c.a, c.b, c.pA.toFixed(6), c.qA == null ? "" : c.qA.toFixed(6),
    c.pickElo == null ? "" : (c.pick === c.a ? c.pickElo : c.oppElo), c.pickElo == null ? "" : (c.pick === c.a ? c.oppElo : c.pickElo),
    c.pick, c.pickP.toFixed(6), c.w, c.score, c.hit ? 1 : 0, c.id, c.live ? "live" : "prior"]);
  return [head, ...rows].map(r => r.map(cell).join(",")).join("\n") + "\n";
}


/* Live calls: the live engine's graded plays (ledger/plays_record.py; one per match, market and side) as rows of the
   call log, read from plays/<v>/<month>.json when the Calls tab opens (never at first paint). -> {list (oldest first),
   state: "ok" | "loading" | "none"}; a missing or failed file just leaves the log with its prior calls. Only settled
   plays (won / lost). Growth: one small file a month, all fetched when this tab opens (~40 KB a month at 10x). */
function liveCalls() {
  const ix = DATA.playix;
  if (!ix || !ix.m || !ix.m.length) return { list: [], state: "none" };
  const out = [];
  let wait = false;
  for (const mo of ix.m) {
    const f = lazyFile(`plays/${ix.v}/${mo}.json`);
    if (f === undefined) { wait = true; continue; }
    if (!Array.isArray(f)) continue;
    for (const p of f) {
      if ((p.res !== "won" && p.res !== "lost") || !p.rating) continue;   // plays of the earlier, paused rules are not shown
      const m = MATCH[p.mid], hit = p.res === "won";
      const fin = m && m.finished && m.w1 !== m.w2;
      const a = m && m.t1 ? m.t1 : p.team, b = m && m.t2 ? m.t2 : p.opp;
      const pa = p.team === a ? p.px : 1 - p.px;
      out.push({ live: true, id: p.mid, day: (p.at || "").slice(0, 10), when: p.at || "", e: EV_BY[p.ev] || { slug: p.ev, name: p.evn || p.ev, start: "" },
        stage: (m && m.stage) || "", a, b, w: fin ? winnerOf(m) : hit ? p.team : p.opp, bo: p.bo || (m && m.bo) || 3, mk: p.mk || "series",
        pA: pa, qA: null, y: (hit ? p.team : p.opp) === a ? 1 : 0, qPick: null, pick: p.team, opp: p.opp, pickP: p.px,
        pickShown: Math.round(p.px * 1000) / 10, px: p.px, rating: p.rating, sit: p.sit, omp: p.omp, phase: p.phase,
        predTeam: p.team, predScore: "", score: fin ? `${Math.max(m.w1, m.w2)}-${Math.min(m.w1, m.w2)}` : "", hit, exact: false });
    }
  }
  out.sort((x, y) => x.when.localeCompare(y.when));
  return { list: out, state: out.length ? "ok" : wait ? "loading" : "none" };
}
const callTime = c => Date.parse(c.when) || Date.parse(`${c.day}T12:00:00Z`) || 0;
const callKind = c => c.live ? `<span class="kd" title="Live call" aria-label="Live call">${LIVE_I}</span>` : "";
const callMkt = c => c.live && c.mk && c.mk !== "series" ? `Map ${c.mk.slice(3)}` : `Bo${c.bo}`;
const callPickNote = c => c.live ? `${(c.px * 100).toFixed(1)}¢${callKind(c)}` : null;

// Call history: the latest calls at a glance; "Show more" grows it in place, "See every call" jumps to the filterable log
/* one team in a call row: logo + name, bold when it won (call history and the call log) */
const tl = (t, won) => `<span class="tl ${won ? "won" : ""}">${logo(t, "sm")}${esc(t)}</span>`;
function callHistory(calls) {
  const shown = Math.min(rec.hist || 8, calls.length), newest = calls.slice(-shown).reverse();
  return `<section class="panel chist"><h2>Call history <span class="dim">latest first, ${shown} of ${calls.length}</span></h2>
    <ul class="hlist">${newest.map(c => `<li><a href="#m-${c.id}" class="hmatch">${tl(c.a, c.w === c.a)}${tl(c.b, c.w === c.b)}</a>
      <span class="hpick"><span class="small dim">${isoDate(c.day)}</span><b>${esc(c.pick)}</b><span class="small dim">${c.pickShown}%</span></span>
      ${verdict(c.hit, c.pickShown / 100)}</li>`).join("")}</ul>
    <div class="fbtns">${shown < calls.length ? `<button type="button" class="btn" data-hmore="1">Show 8 more</button>` : ""}<button type="button" class="btn" data-golog="1">See every call</button></div>
  </section>`;
}

// Every team's columns and what each one means (shown when the header is hovered or focused)
const TEAM_COLS = [
  ["Calls", "Finished matches of this team's that the model called. Click a number to see those calls in the log."],
  ["Right", "How many of those calls picked the winner."],
  ["Share", "Right divided by Calls: how often the model picked the winner in this team's matches."],
  ["95% range", "Where the true share most likely sits, given this many calls (Wilson 95% interval). Fewer calls, wider range."],
  ["Brier", "Brier score: the average squared gap between the model's win chance and what happened (1 won, 0 lost). Lower is better; always saying 50% scores 0.250."],
  ["Elo only", "The Brier score a plain Elo rating gets on the same matches, for comparison."],
  ["Minus Elo", "The model's Brier minus Elo's. Below zero (green) means the model was more accurate than Elo alone on this team's matches."],
  ["Log loss", "Log loss: like Brier, but punishes confident misses much harder. Lower is better; always saying 50% scores 0.693."],
  ["Elo only", "The log loss a plain Elo rating gets on the same matches, for comparison."],
  ["Minus Elo", "The model's log loss minus Elo's. Below zero (green) means the model beat Elo alone."],
];
function teamTable(calls) {
  const by = new Map();
  for (const c of calls) for (const t of [c.a, c.b]) { if (!by.has(t)) by.set(t, []); by.get(t).push(c); }
  const rows = [...by].filter(([t]) => !(T[t] && T[t].inactive)).map(([t, cs]) => ({ t, ...scoreCalls(cs) }));
  const key = {
    n: (p, q) => q.n - p.n,
    share: (p, q) => q.h / q.n - p.h / p.n || q.n - p.n,
    brier: (p, q) => p.brier - q.brier || q.n - p.n,
    edge: (p, q) => ((p.brier - (p.brierE ?? p.brier)) - (q.brier - (q.brierE ?? q.brier))) || q.n - p.n,
  }[rec.tsort] || ((p, q) => q.n - p.n);
  rows.sort((p, q) => key(p, q) || p.t.localeCompare(q.t));
  const q = (rec.tq || "").trim().toLowerCase(), hit = q ? rows.filter(r => r.t.toLowerCase().includes(q)) : rows;
  const toff = Math.min(rec.toff || 0, Math.max(0, hit.length - 1)), shown = hit.slice(toff, toff + TRACK.page);
  const sorts = [["n", "Most calls"], ["share", "Share right"], ["brier", "Lowest Brier"], ["edge", "Most ahead of Elo"]];
  return `<section class="panel" id="rec-teams"><h2>Every team <span class="dim">${hit.length ? `${toff + 1}–${Math.min(toff + TRACK.page, hit.length)} of ${hit.length}` : "no match"}</span>${recPager("toff", toff, TRACK.page, hit.length, "Page through the teams")}</h2>
    <div class="filters rbar"><label>Team<input type="search" data-rq="tq" placeholder="Search teams" value="${esc(rec.tq || "")}" autocomplete="off"></label><label>Sort<select data-rf="tsort">${sorts.map(([v, l]) => `<option value="${v}" ${rec.tsort === v ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>
    <div class="tablewrap"><table class="tteam"><thead><tr><th>Team</th>${TEAM_COLS.map(([l, tip]) => `<th class="n" data-tip="${esc(tip)}" tabindex="0">${l}</th>`).join("")}</tr></thead><tbody>
      ${shown.map(r => `<tr><td><span class="tl">${logo(r.t, "sm")}${T[r.t] ? `<a href="#t-${T[r.t].slug}">${esc(r.t)}</a>` : esc(r.t)}</span></td>
        <td class="n"><button type="button" class="lnk" data-rteam="${esc(r.t)}" title="Show these calls in the log">${r.n}</button></td><td class="n">${r.h}</td>
        <td class="n ${pcc(acc2(r.h, r.n))}">${acc2(r.h, r.n)}%</td><td class="n dim">${pctRange(r.ci)}</td>
        <td class="n">${f3(r.brier)}</td><td class="n dim">${f3(r.brierE)}</td><td class="n">${edge(r.brier, r.brierE)}</td>
        <td class="n">${f3(r.ll)}</td><td class="n dim">${f3(r.llE)}</td><td class="n">${edge(r.ll, r.llE)}</td></tr>`).join("")}
    </tbody></table></div>
  </section>`;
}

function viewRecord(sub = "", tabOnly = false) {
  const calls = callLog();
  if (!calls.length) return `<div class="recpg">${pageHead("Stats")}<section class="panel"><h2>Stats</h2><p class="empty">No finished matches with a model call in this snapshot yet. Calls appear here as soon as results come in.</p></section></div>`;
  const n = calls.length, hits = calls.filter(c => c.hit).length;
  let k = n - 1, run = 0;
  const lastHit = calls[k].hit;
  while (k >= 0 && calls[k].hit === lastHit) { run++; k--; }
  const evs = [...new Map(calls.map(c => [c.e.slug, c.e])).values()].sort((p, q) => q.start.localeCompare(p.start));
  const fmts = [...new Set(calls.map(c => c.bo))].sort((p, q) => p - q);
  const tab = sub === "teams" ? sub : "calls";
  // the call type (Filters > Type: All / Prior / Live) picks the log's rows; live calls load with the Calls tab
  const kind = rec.kind, lv = tab === "calls" ? liveCalls() : { list: [], state: "none" };
  const merge = xs => xs.sort((x, y) => callTime(y) - callTime(x));
  const list = kind === "live" ? merge(filteredCalls(lv.list)) : kind === "prior" ? filteredCalls(calls) : merge([...filteredCalls(calls), ...filteredCalls(lv.list)]);
  const ex = calls.filter(c => c.exact).length;
  const all = scoreCalls(calls), ls = scoreCalls(list);
  const fav = calls.filter(c => c.pickElo != null && c.pickElo >= c.oppElo), dog = calls.filter(c => c.pickElo != null && c.pickElo < c.oppElo);
  const sel = (key, label, options) => `<label>${label}<select data-rf="${key}"><option value="">All</option>${options.map(([v, l]) => `<option value="${esc(v)}" ${rec[key] === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
  const dateIn = (key, label) => `<label>${label}<input type="date" data-rf="${key}" value="${esc(rec[key])}" min="${calls[0].day}" max="${calls[n - 1].day}"></label>`;
  const fh = fav.filter(c => c.hit).length, dh = dog.filter(c => c.hit).length;
  const anyFilter = FILTER_KEYS.some(f => rec[f]);
  const nOn = FILTER_KEYS.filter(f => f !== "team" && rec[f]).length;   // set in the Filters popup (the team box sits outside it)
  const eloPct = c => c.qPick == null ? "" : `<span class="elo"> · Elo ${(c.qPick * 100).toFixed(1)}%</span>`;
  // two tabs under the headline numbers, one fixed-height box (as the home page's tabs): the calls, the
  // season and the tournaments; the teams (every team, the most consistent, the best calls)
  const tabs = [["calls", "Calls", HI.bars], ["teams", "Teams & best calls", MC_I.trophy]];
  const tours = `<h2>By tournament <span class="dim">${evs.length ? `${(rec.evOff || 0) + 1}–${Math.min((rec.evOff || 0) + TRACK.evPage, evs.length)} of ${evs.length}` : "none"}</span>${evs.length > TRACK.evPage ? `<span class="ho-pg" role="group" aria-label="Page through the tournaments"><button type="button" data-evpg="-1" aria-label="More recent tournaments"${(rec.evOff || 0) <= 0 ? " disabled" : ""}>${HI.prev}</button><button type="button" data-evpg="1" aria-label="Older tournaments"${(rec.evOff || 0) + TRACK.evPage >= evs.length ? " disabled" : ""}>${HI.next}</button></span>` : ""}</h2><div class="tablewrap"><table><thead><tr><th>Tournament</th><th class="n">Calls</th><th class="n">Right</th><th class="n">Share</th></tr></thead><tbody>
        ${evs.slice(rec.evOff || 0, (rec.evOff || 0) + TRACK.evPage).map(e => { const cs = calls.filter(c => c.e.slug === e.slug), h = cs.filter(c => c.hit).length; return `<tr><td><a href="#e-${e.slug}">${esc(e.name)}</a></td><td class="n">${cs.length}</td><td class="n">${h}</td><td class="n ${pcc(acc2(h, cs.length))}">${acc2(h, cs.length)}%</td></tr>`; }).join("")}
      </tbody></table></div>`;
  const body = tab === "teams" ? `<div class="rec-tab rec-t3">
    ${teamTable(calls)}
    ${leaderboard(calls)}
    ${bestCalls(calls)}
  </div>` : `<div class="rec-tab rec-t2 rec-calls">
    <section class="panel" id="rec-log"><h2>Every call <span class="dim">${list.length ? `${Math.min(rec.off || 0, list.length - 1) + 1}–${Math.min((rec.off || 0) + TRACK.logPage, list.length)} of ${list.length}` : "none"}, ${ls.h} right</span><span class="ho-pg" role="group" aria-label="Page through the calls"><button type="button" data-logpg="-1" aria-label="Newer calls"${(rec.off || 0) <= 0 ? " disabled" : ""}>${HI.prev}</button><button type="button" data-logpg="1" aria-label="Older calls"${(rec.off || 0) + TRACK.logPage >= list.length ? " disabled" : ""}>${HI.next}</button></span></h2>
    <div class="filters rlf"><label>Team<input type="search" data-rq="team" placeholder="Search teams" value="${esc(rec.team || "")}" autocomplete="off"></label><div class="rfwrap"><span class="rflab" id="rfLab">Filters</span><span class="rfdd"><button type="button" class="rf-btn" data-rfopen="1" aria-haspopup="dialog" aria-expanded="${!!rec.fOpen}" aria-labelledby="rfLab rfVal"><span id="rfVal">${nOn ? `${nOn} on` : "All"}</span>${DD_CHEV}</button></span>${rec.fOpen ? `<div class="rfpop" role="dialog" aria-label="Filters"><div class="filters">${sel("kind", "Type", [["prior", "Prior"], ["live", "Live"]])}${sel("ev", "Tournament", evs.map(e => [e.slug, e.name]))}${fmts.length > 1 ? sel("bo", "Format", fmts.map(b => [String(b), `Best of ${b}`])) : ""}${sel("band", "Model said", BUCKETS.map((b, i) => [String(i), b[2]]))}${dateIn("from", "From")}${dateIn("to", "To")}${sel("res", "Winner", [["hit", "Right"], ["miss", "Wrong"]])}${sel("exact", "Exact score", [["hit", "Right"], ["miss", "Wrong"]])}<div class="fcsv">${anyFilter ? `<button type="button" class="btn" data-rclear="1">Clear</button>` : ""}<button type="button" class="btn" data-csv="1"${ls.n ? "" : " disabled"}>${HI.dl || ""}Download CSV</button><button type="button" class="btn" data-rfopen="1">Done</button></div></div></div>` : ""}</div></div>
    <div class="tablewrap"><table class="log"><thead><tr><th>Date</th><th class="xw">Tournament</th><th>Match</th><th>Model's pick</th><th>Predicted</th><th>Result</th><th>Series</th><th>Prediction</th></tr></thead><tbody>
      ${(rec.off >= list.length ? (rec.off = 0, list) : list).slice(rec.off || 0, (rec.off || 0) + TRACK.logPage).map(c => `<tr>
        <td class="dt">${isoDate(c.day)}<span class="ev bo-m">${callMkt(c).toUpperCase()}</span><span class="ev evd">${esc(c.e.name)}</span></td>
        <td class="xw"><a href="#e-${c.e.slug}">${esc(c.e.name)}</a><span class="ev">${esc(c.stage || "")}</span></td>
        <td><a href="#m-${c.id}" style="display:grid;gap:.15rem">${tl(c.a)}${tl(c.b)}</a></td>
        <td><a href="#m-${c.id}"><span class="tl won">${logo(c.pick, "sm")}${esc(c.pick)}</span></a><span class="ev">${c.live ? callPickNote(c) : `${c.predTeam === c.pick ? "" : `${esc(c.predTeam)} `}${c.predScore} · ${c.pickShown}%${eloPct(c)}`}</span></td>
        <td>${c.live ? esc(PL_SIT[c.sit] || c.sit || "") : `${esc(c.predTeam)} ${c.predScore}`}${c.exact ? ` <span class="chip hit" title="The exact score also happened">exact</span>` : ""}</td>
        <td>${esc(c.w)} ${c.score}</td>
        <td class="bo">${callMkt(c)}</td>
        <td>${verdict(c.hit, c.pickShown / 100)}</td></tr>`).join("") || `<tr><td colspan="8" class="empty">${kind === "live" && lv.state === "loading" ? "Loading the live calls…" : kind === "live" ? "No graded live calls yet." : "No calls match these filters. Clear one to see more."}</td></tr>`}
    </tbody></table></div>
  </section>
    <section class="panel rec-season" id="rec-tours"><h2>Through the season</h2>${timeChart(calls)}
      ${tours}</section>
  </div>`;
  if (tabOnly) return body;   // recFit rebuilds only the tab box when its page sizes change
  return `<div class="recpg">
  ${pageHead("Stats")}
  <section class="board" aria-label="Headline numbers">
    <div class="first"><div class="bstat"><span class="lbl">Winners called right</span><span class="num cond ${pcc(acc2(hits, n))}">${bigPct(acc2(hits, n))}</span></div></div>
    <div><span class="lbl">Matches tracked</span><span class="num cond">${n}</span><span class="lbl">finished matches the model called</span></div>
    <div><span class="lbl">Current run</span><span class="num cond ${lastHit ? "win" : "loss"}">${run}</span><span class="lbl">${lastHit ? "right" : "wrong"} in a row. The last ${Math.min(TRACK.streak, n)} calls, oldest first:</span>
      <span class="streak">${calls.slice(-TRACK.streak).map(c => `<i class="${c.hit ? "h" : "m"}" title="${esc(`${c.a} vs ${c.b}: ${c.hit ? "right" : "wrong"}`)}"></i>`).join("")}</span></div>
  </section>
  <div class="rec-box">
    <div class="ho-tabs"><nav class="ho-tl" aria-label="Stats sections">${tabs.map(([k, l, ic]) => `<a href="#record${k === "calls" ? "" : "." + k}"${k === tab ? ` aria-current="page"` : ""}>${ic}${l}</a>`).join("")}</nav></div>
    ${body}
  </div>
</div>`;
}

// the live engine's situations, as the call log names them
const PL_SIT = { pre: "Pre-match", model: "Pre-match (earlier rule)", B: "Map 2 dip (earlier rule)", A: "Won map 1 (earlier rule)",
  dog_won_m1: "Underdog won map 1", after_m1: "After map 1", map2: "Map 2 dip", decider: "Decider", decider_dip: "Decider dip", map1_dip: "Map 1 dip" };


// Stats: more rows, the pagers, the history, Filters (a click outside closes it), clear, a team's calls, the CSV, the range
// ([data-more] is also a team page's long list: the rows it adds are the call log's)
on("click", "[data-more]", () => { rec.limit += TRACK.page; rerender(); return true; });
on("click", "[data-rpg]", (e, rp) => {
  if (rp.disabled) return;
  const k = rp.dataset.rpg;
  rec[k] = Math.max(0, (rec[k] || 0) + +rp.dataset.d * TRACK[{ toff: "page", bcOff: "cards" }[k] || "lb"]); rerender(); return true;
});
on("click", "[data-logpg]", (e, lpg) => { if (lpg.disabled) return; rec.off = Math.max(0, (rec.off || 0) + +lpg.dataset.logpg * TRACK.logPage); rerender(); return true; });
on("click", "[data-evpg]", (e, evp) => { if (evp.disabled) return; rec.evOff = Math.max(0, (rec.evOff || 0) + +evp.dataset.evpg * TRACK.evPage); rerender(); return true; });
on("click", "[data-hmore]", () => { rec.hist = (rec.hist || 8) + 8; rerender(); return true; });
on("click", "[data-golog]", () => { const lg = document.getElementById("rec-log"); if (lg) lg.scrollIntoView({ block: "start" }); return true; });
on("click", "[data-tmore]", () => { rec.tlimit += TRACK.page; rerender(); return true; });
on("click", "[data-rfopen]", () => { rec.fOpen = !rec.fOpen; rerender(); const b = $(".rf-btn"); if (b) b.focus({ preventScroll: true }); return true; });
on("click", null, e => { if (rec.fOpen && !e.target.closest(".rfwrap")) { rec.fOpen = false; rerender(); } });
on("click", "[data-rclear]", () => { FILTER_KEYS.forEach(k => rec[k] = ""); rec.limit = TRACK.page; rec.off = 0; rerender(); return true; });
on("click", "[data-rteam]", (e, rt) => {
  FILTER_KEYS.forEach(k => rec[k] = ""); rec.team = rt.dataset.rteam; rec.limit = TRACK.page; rec.off = 0; rerender();
  const lg = document.getElementById("rec-log"); if (lg) lg.scrollIntoView({ block: "start" });
  return true;
});
on("click", "[data-csv]", () => {
  const blob = new Blob([callsCsv(filteredCalls(callLog()))], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `faceoff-calls-${META.data_through}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);   // after the browser has started the download
  return true;
});
on("click", "[data-range]", (e, rg) => { rec.range = rg.dataset.range; rerender(); return true; });
