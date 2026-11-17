/* ---------------- home: the desk plus the rail ---------------- */
// "live" on the home page also needs a recent date: an unfinished record from weeks ago is stale data
const recentLive = m => isLive(m) && m.day && m.day >= daysBefore(DATA.as_of, 1);
function featuredMatch() {
  const all = Object.values(MATCH).filter(m => m.t1 && m.t2 && m.pred && T[m.t1] && T[m.t2]);
  const live = all.filter(recentLive);
  if (live.length) return live[0];
  const key = m => (m.day || "") + (m.when || "");
  // as_of is the day after the last result; matches scheduled the day before it may still be unplayed
  const up = all.filter(m => !m.finished && m.day && m.day >= daysBefore(DATA.as_of, 1)).sort((x, y) => key(x).localeCompare(key(y)));
  return up[0] || null;
}
function ctxFor(m, e) {
  const ld = localDay(m.when) || m.day;   // the visitor's own date when a start time is known
  const when = ld ? `${wday(ld)} ${fmtDate(ld)}${m.when ? `, ${clock(m.when)} ${tz(m.when)}` : ""}` : "Date to be announced";
  return `<div class="ctx"><a class="ev" href="#e-${e.slug}">${IMG.events[e.slug] ? `<img src="${IMG.events[e.slug]}" alt="">` : ""}<span style="display:grid"><b>${esc(e.name)}</b><span>${esc(m.stage)}, best of ${m.bo}</span></span></a>
    <span class="small dim">${when}</span></div>`;
}
function centreFor(m, a, b) {
  // the centre of the court holds the score once maps are played (the same size and style as the predicted
  // score, labelled live or final) or "vs"; status lives under the court
  if (m.finished || isLive(m)) return `<span class="ho-psc" role="img" aria-label="${esc(`${m.finished ? "Final" : "Live"} scoreline: ${m.t1} ${m.w1}, ${m.t2} ${m.w2}`)}"><span><b><span class="sa">${m.w1}</span><i>–</i><span class="sb">${m.w2}</span></b><small>${m.finished ? "Final" : "Live"} scoreline</small></span></span>`;
  return `<span class="vsword cond">vs</span>`;
}
function statusFor(m) {
  if (isLive(m)) return `<span class="chip live">Live in this snapshot</span>`;
  if (m.finished) return `<span class="chip plain">Final</span>`;
  return `<span class="chip plain">${countdown(m.when) || "Time to be announced"}</span>`;
}
function verdictFor(m, pred) {
  if (!m.finished || !pred) return "";
  const p = pFor(pred, [1, 3, 5].includes(m.bo) ? m.bo : 3).p;
  const fav = p >= .5 ? m.t1 : m.t2, w = winnerOf(m);
  const pair = displayPercent([p, 1 - p]), fp = p >= .5 ? pair[0] : pair[1];
  return `<span class="vdl">${verdict(fav === w, Math.max(p, 1 - p))}<span class="dim">${fav === w ? "" : "model had "}${esc(fav)} at ${fp}%</span></span>`;
}

// the tournament whose Matchup tab is open (its chooser lists only that event's teams), else null
const chooseEv = () => { const m = location.hash.match(/^#e-([^.]+)\.matchup$/); return m && EV_BY[m[1]] ? m[1] : null; };
// the pair the chooser changes: the event's picked pair on its Matchup tab, else the home court's
const choosePair = () => { const ev = chooseEv(); return ev ? evPair(EV_BY[ev]) : desk; };
const builderTiles = () => {
  const q = desk.q.trim().toLowerCase(), ev = chooseEv(), P = choosePair();
  const all = ev ? evTeamsList(EV_BY[ev]).filter(t => T[t]) : [...CMP_NAMES, ...simOnly()];
  const list = all.filter(n => !q || n.toLowerCase().includes(q));
  return list.map(n => pickTile(n, `data-dpick="${esc(n)}" ${n === P.a ? 'data-slot="a"' : n === P.b ? 'data-slot="b"' : ""} aria-pressed="${n === P.a || n === P.b}"`,
    T[n] ? eloShort(n) : `B-tier · Elo ${simTeam(n).elo}`)).join("")
    || `<p class="empty">No team matches "${esc(desk.q)}".</p>`;
};
// the team chooser: a modal dialog opened from the "Change Team" buttons on the court
function builder() {
  return `<dialog class="tdlg" id="tDlg" aria-labelledby="tDlgT">
    <div class="tdlg-in">
      <div class="sheet-grab" aria-hidden="true"></div>
      <div class="tdlg-h"><h2 id="tDlgT">Choose Team 1</h2><button type="button" class="hbtn" data-dclose="1" aria-label="Close the team chooser">${ICON.close}</button></div>
      <input type="search" id="dSearch" placeholder="Filter teams" aria-label="Filter teams" autocomplete="off">
      <p class="small dim">Team 1 bans first in the simulated veto. Picking the other side's team swaps the two.</p>
      <div class="picker" id="dGrid"></div>
    </div>
  </dialog>`;
}
let dlgSide = "a";
function openChooser(side) {
  const d = $("#tDlg");
  if (!d) return;
  dlgSide = desk.next = side; desk.q = "";
  $("#tDlgT").textContent = `Choose Team ${side === "a" ? 1 : 2}`;
  const q = $("#dSearch"); q.value = "";
  $("#dGrid").innerHTML = builderTiles();
  if (d.showModal) d.showModal(); else d.setAttribute("open", "");
  // type-to-filter straight away with a mouse; on touch screens don't pop the
  // keyboard up over the logos (tap the filter box to search)
  if (matchMedia("(pointer: fine)").matches) q.focus();
  else { const t = $("#tDlgT"); t.setAttribute("tabindex", "-1"); t.focus({ preventScroll: true }); }
}
/* Phone bottom sheets (team chooser, Terms, Privacy): drag the header or grab bar down; let go past a
   quarter of the sheet, or flick, and it closes; otherwise it springs back. Buttons and fields in the
   header keep their own taps. Only below 640px wide, where the CSS makes them sheets. */
(() => {
  const SHEETS = "#tDlg, #tosDlg, #privDlg", phone = matchMedia("(max-width: 640px)");
  let drag = null;
  const settle = (d, close) => {
    d.style.transition = "transform .2s cubic-bezier(.2, .8, .2, 1)";
    d.style.transform = close ? "translateY(100%)" : "";
    setTimeout(() => { if (close) d.close(); d.style.transition = ""; d.style.transform = ""; }, 200);
  };
  document.addEventListener("pointerdown", e => {
    if (!phone.matches || e.button > 0) return;
    const d = e.target.closest(SHEETS), h = e.target.closest(".sheet-grab, .tdlg-h, .sdlg-h");
    if (!d || !h || !d.open || e.target.closest("button, input, a")) return;
    drag = { d, h, id: e.pointerId, y0: e.clientY, t0: e.timeStamp, dy: 0 };
    d.style.transition = "none";
    try { h.setPointerCapture(e.pointerId); } catch (_) { /* old browser: moves still reach the document */ }
  });
  document.addEventListener("pointermove", e => {
    if (!drag || e.pointerId !== drag.id) return;
    drag.dy = Math.max(0, e.clientY - drag.y0);
    drag.d.style.transform = `translateY(${drag.dy}px)`;
  });
  const end = e => {
    if (!drag || e.pointerId !== drag.id) return;
    const { d, dy, t0 } = drag, v = dy / Math.max(1, e.timeStamp - t0);
    drag = null;
    settle(d, e.type === "pointerup" && (dy > d.offsetHeight * .25 || (v > .5 && dy > 30)));
  };
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
})();
function closeChooser() {
  const d = $("#tDlg");
  if (d && d.open) { if (d.close) d.close(); else d.removeAttribute("open"); }
}


// the team chooser: Change opens it, its X or its backdrop (the dialog itself is only hit there) closes it, a tile picks
on("click", "[data-chg]", (e, chg) => { openChooser(chg.dataset.chg); return true; });
on("click", null, e => { if (e.target.closest("[data-dclose]") || e.target.id === "tDlg") { closeChooser(); return true; } });
on("click", ".pick[data-dpick]", (e, dp) => {
  const t = dp.dataset.dpick, side = dlgSide, P = choosePair();
  if (t === P[side]) { closeChooser(); return true; }
  if (side === "a") { if (t !== P.b) P.a = t; else if (t !== P.a) [P.a, P.b] = [P.b, P.a]; }
  else { if (t !== P.a) P.b = t; else if (t !== P.b) [P.a, P.b] = [P.b, P.a]; }
  if (P === desk) desk.feat = null;
  closeChooser(); rerender();
  const back = $(`[data-chg="${side}"]`); if (back) back.focus({ preventScroll: true });
  return true;
});
