/* ================= #simulate: pick'em, you against the model ================= */
// Pick a winner (1 point) and, for a Bo3/Bo5, the exact score (1 more). The model plays the same game
// with its favourite and its most likely scoreline. Picks lock when a match starts.
function mxModelScore(m) {
  const pb = m.pred ? decode(m.pred) : null;
  if (!pb) return null;
  const bo = boOf(m), sc = bo === 5 ? pb.score5 : bo === 3 ? pb.score : null;
  if (!sc) return null;
  const [k] = Object.entries(sc).sort((a, b) => b[1] - a[1])[0];
  const [a, b] = k.slice(2).split("_").map(Number);
  return { w: a > b ? m.t1 : m.t2, s: `${Math.max(a, b)}-${Math.min(a, b)}` };
}
const MX_SCORES = { 3: ["2-0", "2-1"], 5: ["3-0", "3-1", "3-2"] };
function viewSimulate() {
  const now = Date.now(), today = new Date().toLocaleDateString("en-CA");
  const open = mxUpcoming().filter(m => { const k = dayDiff(today, mxDay(m)); return k >= -1 && k <= 7; });
  const ids = Object.keys(PICKS);
  const settled = ids.map(id => MATCH[id]).filter(m => m && m.finished && m.w1 !== m.w2).sort((a, b) => mxT(a) - mxT(b));
  const pending = ids.filter(id => MATCH[id] && !MATCH[id].finished).length;
  const realScore = m => `${Math.max(m.w1, m.w2)}-${Math.min(m.w1, m.w2)}`;
  const pts = (w, s, m) => (w === winnerOf(m) ? 1 + (s && s === realScore(m) ? 1 : 0) : 0);
  let you = 0, fo = 0, youW = 0, foW = 0, fn = 0;
  for (const m of settled) {
    you += pts(PICKS[m.id], PSCORE[m.id], m); youW += PICKS[m.id] === winnerOf(m) ? 1 : 0;
    const ms = mxModelScore(m), c = callOf(m);
    if (c) { fn++; foW += c.hit ? 1 : 0; fo += pts(c.fav, ms && ms.w === c.fav ? ms.s : null, m); }
  }
  const okW = m => PICKS[m.id] === winnerOf(m);
  let streak = 0;
  for (let i = settled.length - 1; i >= 0 && okW(settled[i]) === okW(settled[settled.length - 1]); i--) streak++;
  const hideRes = MX.spoil && !MX.rev.has("pk");
  const tile = (l, v, cls = "") => `<div class="sm-t"><span>${l}</span><b class="${cls}">${v}</b></div>`;
  const board = hideRes ? `<div class="sm-tiles"><p class="dim">Spoiler-free mode is on: your score is hidden.</p><button type="button" class="btn" data-mxrev="pk">Show my results</button></div>`
    : `<div class="sm-tiles">${tile("Your points", you, you > fo ? "hit" : "")}${tile("Faceoff points", fo)}${tile("Winners right", `${youW}/${settled.length}`)}${tile("Faceoff winners", `${foW}/${fn}`)}
      ${tile("Streak", settled.length ? `${streak} ${okW(settled[settled.length - 1]) ? "right" : "wrong"}` : "–", settled.length ? okW(settled[settled.length - 1]) ? "hit" : "miss" : "")}${tile("Waiting", pending)}</div>`;
  const row = m => {
    const pb = mxPB(m), locked = isLive(m) || (whenDate(m.when) && whenDate(m.when).getTime() <= now), mine = PICKS[m.id], bo = boOf(m);
    const ms = mxModelScore(m), fav = pb ? (pb.p >= .5 ? m.t1 : m.t2) : null, fp = pb ? Math.round(Math.max(pb.p, 1 - pb.p) * 100) : null;
    const btn = t => `<button type="button" class="sm-pk${mine === t ? " on" : ""}" data-pk="${esc(m.id)}" data-pt="${esc(t)}" aria-pressed="${mine === t}"${locked ? " disabled" : ""}>${logo(t, "sm")}<b>${esc(shortName(t))}</b></button>`;
    const scs = MX_SCORES[bo] ? `<span class="sm-sc" role="group" aria-label="Your score call">${MX_SCORES[bo].map(x => `<button type="button" class="${PSCORE[m.id] === x ? "on" : ""}" data-psc="${esc(m.id)}" data-pv="${x}"${locked || !mine ? " disabled" : ""}>${x}</button>`).join("")}</span>` : `<span class="sm-sc dim">Bo1</span>`;
    return `<div class="sm-r"><span class="mc-s">${esc(clock(m.when) || "TBA")}${locked ? "<em>Locked</em>" : ""}</span>${btn(m.t1)}<span class="mc-vs">vs</span>${btn(m.t2)}${scs}
      <span class="sm-fo">${fav ? `${logo(fav, "sm")}<b>${fp}%</b>${ms ? `<span class="dim">${ms.s}</span>` : ""}` : `<span class="dim">No call</span>`}</span>${mxEvCell(m)}</div>`;
  };
  const days = [];
  for (const m of open) { const d = mxDay(m); let g = days.find(x => x[0] === d); if (!g) days.push(g = [d, []]); g[1].push(m); }
  const list = mxPaged(days, row, "pk", "sm-r");
  const tick = (h, fp = 0) => verdict(h, fp);
  const table = hideRes || !settled.length ? "" : `<section class="mc-p"><header class="mc-sh">${MC_I.chart}<div><h2>Settled picks</h2></div></header><div class="sm-tbw"><table class="mc-rt sm-tb"><thead><tr><th>Day</th><th>Match</th><th class="r">Score</th><th>Your pick</th><th class="r">Pts</th><th>Faceoff</th></tr></thead><tbody>
    ${settled.slice().reverse().map(m => { const c = callOf(m); return `<tr><td class="dim">${fmtDay(m.day)}</td><td><a href="#m-${m.id}">${esc(shortName(m.t1))} vs ${esc(shortName(m.t2))}</a></td><td class="r num">${m.w1}:${m.w2}</td>
      <td>${logo(PICKS[m.id], "sm")}${esc(shortName(PICKS[m.id]))}${PSCORE[m.id] ? ` <span class="dim">${PSCORE[m.id]}</span>` : ""} ${tick(okW(m))}</td><td class="r"><b>${pts(PICKS[m.id], PSCORE[m.id], m)}</b></td><td>${c ? `${logo(c.fav, "sm")}${Math.round(c.fp * 100)}% ${tick(c.hit, c.fp)}` : `<span class="dim">No call</span>`}</td></tr>`; }).join("")}</tbody></table></div></section>`;
  return `<div class="mc sm">
    ${pageHead("Simulate", `<nav class="crumb" aria-label="Breadcrumb"><a href="#user">Profile</a><span>/</span><span>Simulate</span></nav>`)}<div class="mc-one">
    <section class="mc-p sm-head"><header class="mc-sh">${MC_I.trophy}<div><h2>Pick'em: you against the model</h2><p>Pick each winner (1 point) and the exact score (1 more). A pick locks when the match starts.</p></div>
      <button type="button" class="btn mc-clr" data-mxclear="1"${ids.length ? "" : ` style="visibility:hidden" tabindex="-1" aria-hidden="true"`}>Clear picks</button></header>
      ${board}
      <p class="sm-note dim">Your picks are saved in this browser's own storage. Each visitor has their own; nothing is sent anywhere or shared with anyone else.</p></section>
    <section class="mc-p mc-tb sm-list"><div class="mc-hd sm" role="row"><span>Start</span><span>Team 1</span><span></span><span>Team 2</span><span>Score call</span><span>Faceoff</span><span>Event</span></div>
      ${open.length ? list : `<p class="empty">No matches in the next 7 days to pick.</p>`}</section>
    ${table}</div></div>`;
}

document.addEventListener("click", e => {
  const pk = e.target.closest("[data-pk]");
  if (pk && !pk.disabled) { const id = pk.dataset.pk; if (PICKS[id] === pk.dataset.pt) { delete PICKS[id]; delete PSCORE[id]; } else PICKS[id] = pk.dataset.pt; mxSave(); rerender(); return; }
  const ps = e.target.closest("[data-psc]");
  if (ps && !ps.disabled) { const id = ps.dataset.psc; if (PSCORE[id] === ps.dataset.pv) delete PSCORE[id]; else PSCORE[id] = ps.dataset.pv; mxSave(); rerender(); return; }
  const rv = e.target.closest("[data-mxrev]");
  if (rv) { e.preventDefault(); MX.rev.add(rv.dataset.mxrev); rerender(); return; }
  const mp = e.target.closest("[data-mxmaps]");
  if (mp) { e.preventDefault(); const id = mp.dataset.mxmaps; if (MX.open.has(id)) MX.open.delete(id); else MX.open.add(id); rerender(); return; }
  const pgb = e.target.closest("[data-mxpg]");
  if (pgb && !pgb.disabled) { const k = pgb.dataset.mxpg; MX.pg[k] = (MX.pg[k] || 0) + +pgb.dataset.dir; rerender(); return; }
  const dy = e.target.closest("[data-mxday]");
  if (dy) { MX.day = dy.dataset.mxday; MX.pg = {}; rerender(); return; }
  const wn = e.target.closest("[data-mxwin]");
  if (wn && !wn.disabled) { MX.win += +wn.dataset.mxwin * 3; rerender(); return; }
  const so = e.target.closest("[data-mxsort]");
  if (so) { MX.pg = {}; const k = so.dataset.mxsort; MX.sort = MX.sort.k === k ? { k, d: -MX.sort.d } : { k, d: k === "start" || k === "event" ? 1 : -1 }; rerender(); return; }
  const x = e.target.closest("[data-mxx]");
  if (x) { MX.pg = {}; const k = x.dataset.mxx; if (k === "day") MX.day = ""; else MX.f[k] = MX_F0[k]; mxSave(); rerender(); return; }
  if (e.target.closest("[data-mxmore]")) { MX.rlim += 60; rerender(); return; }
  if (e.target.closest("[data-mxclear]")) {
    // clear at once and offer Undo, instead of asking first
    const was = [{ ...PICKS }, { ...PSCORE }], n = Object.keys(PICKS).length;
    for (const k in PICKS) delete PICKS[k]; for (const k in PSCORE) delete PSCORE[k]; mxSave(); rerender();
    undoToast(`Cleared ${n} pick${n === 1 ? "" : "s"}.`, () => { Object.assign(PICKS, was[0]); Object.assign(PSCORE, was[1]); mxSave(); rerender(); });
    return;
  }
  if (e.target.closest("[data-mxreset]")) { Object.assign(MX.f, MX_F0); MX.day = ""; MX.pg = {}; mxSave(); rerender(); }
});
document.addEventListener("change", e => {
  const el = e.target.closest && e.target.closest("[data-mxf]");
  if (!el) return;
  const k = el.dataset.mxf;
  if (k === "spoil") { MX.spoil = el.checked; MX.rev.clear(); }
  else MX.f[k] = el.type === "checkbox" ? el.checked : k === "imp" ? +el.value : el.value;
  MX.rlim = 60; MX.pg = {}; mxSave(); rerender();
});
// Match Center filter drop-downs (mxBox): one open at a time; arrows / Home / End move, Enter or
// Space chooses, Escape closes back to the box, Tab or a click elsewhere just closes
const mxDd = (() => {
  const close = (back = false) => document.querySelectorAll(".mc-dw > .mc-box[aria-expanded='true']").forEach(b => {
    b.setAttribute("aria-expanded", "false"); b.nextElementSibling.hidden = true; if (back) b.focus();
  });
  const opts = dw => [...dw.querySelectorAll(".mc-opt")];
  const open = (dw, at = "sel") => {
    close();
    const b = dw.querySelector(".mc-box"), menu = b.nextElementSibling, os = opts(dw);
    b.setAttribute("aria-expanded", "true"); menu.hidden = false;
    const o = at === "last" ? os[os.length - 1] : os.find(x => x.getAttribute("aria-selected") === "true") || os[0];
    if (o) { o.focus({ preventScroll: true }); o.scrollIntoView({ block: "nearest" }); }
  };
  const choose = o => {
    const k = o.closest("[data-mxdd]").dataset.mxdd, v = o.dataset.mxv;
    close();
    MX.f[k] = k === "imp" ? +v : v;
    MX.rlim = 60; MX.pg = {}; mxSave(); rerender();
    const b = document.querySelector(`[data-mxdd="${k}"] > .mc-box`);
    if (b) b.focus({ preventScroll: true });
  };
  document.addEventListener("click", e => {
    const o = e.target.closest(".mc-dw .mc-opt");
    if (o) { choose(o); return; }
    const b = e.target.closest(".mc-dw > .mc-box");
    if (b) { if (b.getAttribute("aria-expanded") === "true") close(); else open(b.parentElement); return; }
    if (!e.target.closest(".mc-dw .mc-menu")) close();
  });
  document.addEventListener("keydown", e => {
    const dw = e.target.closest && e.target.closest(".mc-dw");
    if (!dw) return;
    const onBox = e.target.classList.contains("mc-box"), os = opts(dw), i = os.indexOf(e.target);
    if (onBox) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(dw, e.key === "ArrowUp" ? "last" : "sel"); }
      return;
    }
    if (i < 0) return;
    const to = j => { e.preventDefault(); const o = os[Math.max(0, Math.min(os.length - 1, j))]; o.focus({ preventScroll: true }); o.scrollIntoView({ block: "nearest" }); };
    if (e.key === "ArrowDown") to(i + 1);
    else if (e.key === "ArrowUp") to(i - 1);
    else if (e.key === "Home") to(0);
    else if (e.key === "End") to(os.length - 1);
    else if (e.key === "Escape") { e.preventDefault(); close(true); }
    else if (e.key === "Tab") close();
  });
  return { close };
})();
// Every other <select> on the site gets the same drop-down (ddEnhance): the native select stays in
// the page, hidden, as the value and the change event, so the code that reads .value or listens for
// "change" works unchanged; the list is rebuilt from its options each time it opens, and the button
// follows the select whenever its value changes (ddSync, also after code sets .value directly).
function ddLabel(s) {
  if (s.getAttribute("aria-label")) return s.getAttribute("aria-label");
  const l = (s.labels && s.labels[0]) || s.closest("label");   // the label now labels the button (its first control)
  return l ? [...l.childNodes].filter(n => !n.contains(s) && !(n.classList && n.classList.contains("dd"))).map(n => n.textContent).join(" ").trim() : "";
}
function ddEnhance(root = document) {
  root.querySelectorAll("select:not([data-dd])").forEach(s => {
    s.dataset.dd = "1"; s.classList.add("dd-native"); s.tabIndex = -1; s.setAttribute("aria-hidden", "true");
    const w = document.createElement("span");
    w.className = "dd";
    w.innerHTML = `<button type="button" class="dd-btn" aria-haspopup="listbox" aria-expanded="false"><span></span>${DD_CHEV}</button><div class="mc-menu" role="listbox" hidden></div>`;
    s.parentNode.insertBefore(w, s);
    w.appendChild(s);
    ddSync(s);
  });
}
function ddSync(s) {
  const w = s.closest(".dd"), b = w && w.querySelector(".dd-btn");
  if (!b) return;
  const o = s.options[s.selectedIndex], name = ddLabel(s), txt = o ? o.textContent : "";
  b.firstElementChild.textContent = txt;
  b.setAttribute("aria-label", name ? `${name}: ${txt}` : txt);
  b.disabled = s.disabled;
}
const ddSyncAll = (root = document) => root.querySelectorAll("select[data-dd]").forEach(ddSync);
(() => {
  const close = (back = false) => document.querySelectorAll(".dd-btn[aria-expanded='true']").forEach(b => {
    b.setAttribute("aria-expanded", "false"); b.nextElementSibling.hidden = true; if (back) b.focus();
  });
  const open = (w, at = "sel") => {
    close(); mxDd.close();
    const b = w.querySelector(".dd-btn"), menu = b.nextElementSibling, s = w.querySelector("select");
    menu.setAttribute("aria-label", ddLabel(s));
    menu.innerHTML = [...s.options].map((o, i) => `<button type="button" class="mc-opt" role="option" tabindex="-1" data-ddi="${i}" aria-selected="${i === s.selectedIndex}"${o.disabled ? " disabled" : ""}>${MC_CK}<span>${esc(o.textContent)}</span></button>`).join("");
    b.setAttribute("aria-expanded", "true"); menu.hidden = false;
    const os = [...menu.children], o = at === "last" ? os[os.length - 1] : os[s.selectedIndex] || os[0];
    if (o) { o.focus({ preventScroll: true }); o.scrollIntoView({ block: "nearest" }); }
  };
  const choose = o => {
    const w = o.closest(".dd"), s = w.querySelector("select"), i = +o.dataset.ddi, b = w.querySelector(".dd-btn");
    close();
    b.focus({ preventScroll: true });
    if (i === s.selectedIndex) return;
    s.selectedIndex = i; ddSync(s);
    s.dispatchEvent(new Event("input", { bubbles: true }));
    s.dispatchEvent(new Event("change", { bubbles: true }));
  };
  document.addEventListener("click", e => {
    const o = e.target.closest(".dd .mc-opt");
    if (o) { choose(o); return; }
    const b = e.target.closest(".dd-btn");
    if (b) { if (b.getAttribute("aria-expanded") === "true") close(); else open(b.parentElement); return; }
    if (!e.target.closest(".dd .mc-menu")) close();   // (a click on the field's label text clicks the button: it labels it)
  });
  document.addEventListener("keydown", e => {
    const w = e.target.closest && e.target.closest(".dd");
    if (!w) return;
    if (e.target.classList.contains("dd-btn")) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(w, e.key === "ArrowUp" ? "last" : "sel"); }
      return;
    }
    const os = [...w.querySelectorAll(".mc-opt:not([disabled])")], i = os.indexOf(e.target);
    if (i < 0) return;
    const to = j => { e.preventDefault(); const o = os[Math.max(0, Math.min(os.length - 1, j))]; o.focus({ preventScroll: true }); o.scrollIntoView({ block: "nearest" }); };
    if (e.key === "ArrowDown") to(i + 1);
    else if (e.key === "ArrowUp") to(i - 1);
    else if (e.key === "Home") to(0);
    else if (e.key === "End") to(os.length - 1);
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
    else if (e.key === "Tab") close();
  });
  // a value set by code (Settings fills its fields on open) or by the hidden select itself
  document.addEventListener("change", e => { if (e.target.matches && e.target.matches("select[data-dd]")) ddSync(e.target); }, true);
  ddEnhance();
})();
// team search: re-render as the user types, keeping the caret in the box
document.addEventListener("input", e => {
  const el = e.target.closest && e.target.closest("[data-mxq]");
  if (!el) return;
  MX.f.q = el.value; MX.pg = {}; mxSave(); rerender();
  const n = document.querySelector("[data-mxq]");
  if (n) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); }
});
/* ================= end FE-A ================= */

