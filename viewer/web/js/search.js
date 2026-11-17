/* ---------------- header search: teams, players and matches ----------------
   A combobox: typing lists matches from three groups; arrow keys move, Enter opens,
   Escape closes. Below 900px the box folds into an icon that opens a full-width row. */
const fold = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
let QIDX = null;
function searchIndex() {
  if (QIDX) return QIDX;
  const teams = NAMES.map(n => ({ n, k: fold(n) }));
  // every other team with a page (the context index: unrated teams, B-tier only teams)
  const ix = ctxIdx();
  if (ix) for (const n in ix.byName) if (!NAMES.includes(n)) teams.push({ n, k: fold(n) });
  // players: current rosters first, then the latest event lineup for anyone not on a roster now
  const players = new Map();
  const person = (id, team, extra) => { const d = DATA.players[id.toLowerCase()] || {}; return { id: d.id || id, name: d.name || "", team, ...extra }; };
  for (const n of NAMES) for (const p of T[n].roster || []) if (!players.has(p.id.toLowerCase())) players.set(p.id.toLowerCase(), person(p.id, n, { coach: !!p.coach }));
  for (const e of [...EV].sort((x, y) => y.start.localeCompare(x.start)))
    for (const pt of e.participants) if (T[pt.team]) for (const id of pt.players)
      if (!players.has(id.toLowerCase())) players.set(id.toLowerCase(), person(id, pt.team, { past: e.name }));
  const keyOf = m => (m.day || "") + (m.when || "");
  const matches = Object.values(MATCH).filter(m => m.t1 && m.t2).map(m => ({ m, tk: fold(`${m.t1} ${m.t2}`), k: fold(`${m.t1} ${m.t2} ${EV_BY[m.ev].name}`), key: keyOf(m) }));
  const events = EV.map(e => ({ e, k: fold(`${e.name} ${shortEv(e.name)}`) }));
  return QIDX = { teams, players: [...players.values()].map(p => ({ ...p, k: fold(p.id), kn: fold(p.name) })), matches, events };
}
// Go to: the site's pages and actions, found by their name or a common word for them. A href starting
// with "!" runs an action (goSearch) instead of opening a page.
const QGO = [
  ["Matches", "#matches", "matches schedule upcoming results today live"],
  ["Tournaments", "#events", "tournaments events majors leagues"],
  ["Rankings", "#rankings", "rankings elo ranking teams table"],
  ["Stats", "#record", "stats record track model accuracy calls"],
  ["Pick'em", "#simulate", "pickem pick em picks game predict"],
  ["Alert settings", "!settings", "settings alerts notifications discord follow remind"],
  ["Privacy Policy", "!privacy", "privacy policy data cookies storage"],
  ["Terms of Service", "!terms", "terms of service tos legal conditions"],
].map(([n, href, w]) => ({ n, href, k: fold(`${n} ${w}`) }));
// live first, then upcoming (soonest first), then finished (latest first)
const evOrder = e => e.status === "live" ? 0 : e.status === "upcoming" ? 1 : 2;
const evSort = (x, y) => evOrder(x) - evOrder(y) || (evOrder(x) === 1 ? x.start.localeCompare(y.start) : y.start.localeCompare(x.start));
// 0: starts with the query, 1: a word starts with it, 2: contains it, -1: no match
const qRank = (k, q) => k.startsWith(q) ? 0 : (" " + k).includes(" " + q) ? 1 : k.includes(q) ? 2 : -1;
function hl(txt, q) {
  const f = fold(txt), i = q ? f.indexOf(q) : -1;
  if (i < 0 || f.length !== txt.length) return esc(txt);
  return esc(txt.slice(0, i)) + "<mark>" + esc(txt.slice(i, i + q.length)) + "</mark>" + esc(txt.slice(i + q.length));
}
function searchResults(raw) {
  const q = fold(raw).trim().replace(/\s+/g, " ");
  const X = searchIndex();
  // an empty box (Ctrl+K, a click into search): the pages and the tournaments on now or next
  if (!q) return { q, empty: true, teams: [], players: [], matches: [], go: QGO.filter(g => g.href[0] === "#"),
    events: X.events.map(x => x.e).filter(e => e.status !== "finished").sort(evSort).slice(0, 4) };
  const go = QGO.map(g => ({ g, r: qRank(g.k, q) })).filter(x => x.r >= 0).sort((x, y) => x.r - y.r).slice(0, 3).map(x => x.g);
  const events = X.events.filter(x => qRank(x.k, q) >= 0).map(x => x.e).sort(evSort).slice(0, 4);
  const teams = X.teams.map(t => ({ t, r: (v => v < 0 ? 9 : v)(qRank(t.k, q)) }))
    .filter(x => x.r < 9).sort((x, y) => x.r - y.r || eloRank(x.t.n) - eloRank(y.t.n)).slice(0, 5).map(x => x.t.n);
  const nameRank = p => { const r = qRank(p.kn, q); return r < 0 ? 9 : r + 1; };   // a real-name hit ranks under a nickname hit
  const players = X.players.map(p => ({ p, r: Math.min(qRank(p.k, q) < 0 ? 9 : qRank(p.k, q), nameRank(p)) }))
    .filter(x => x.r < 9).sort((x, y) => x.r - y.r || (x.p.past ? 1 : 0) - (y.p.past ? 1 : 0) || eloRank(x.p.team) - eloRank(y.p.team)).slice(0, 5).map(x => x.p);
  // matches: every word must appear in the two team names or the event ("falcons spirit", "navi major")
  const words = q.split(" ").filter(w => w && w !== "vs" && w !== "v");
  const soon = daysBefore(DATA.as_of, 1);
  const band = m => recentLive(m) ? 0 : !m.finished && m.day && m.day >= soon ? 1 : 2;   // live, upcoming, played
  const matches = words.length ? X.matches.filter(x => words.every(w => x.k.includes(w)))
    // matches found by team name come before matches found only by event name
    .sort((x, y) => (words.every(w => y.tk.includes(w)) - words.every(w => x.tk.includes(w))) || band(x.m) - band(y.m) || (band(x.m) === 1 ? x.key.localeCompare(y.key) : y.key.localeCompare(x.key))).slice(0, 6).map(x => x.m) : [];
  return { q, teams, players, matches, events, go };
}
let qSel = -1;
function renderSearch() {
  const inp = $("#q"), list = $("#qList");
  const R = searchResults(inp.value);
  const opt = (href, label, body) => ({ href, label, body });
  const evRow = e => opt(`#e-${e.slug}`, `${e.name}, tournament`, `<span class="qev">${IMG.events[e.slug] ? `<img src="${IMG.events[e.slug]}" alt="">` : ""}</span><span class="qm"><b>${hl(e.name, R.q)}</b><span>${esc(tzDates(e))}</span></span><span class="qr">${e.status === "live" ? `<span class="loss">Live</span>` : e.status === "upcoming" ? "Upcoming" : "Finished"}</span>`);
  const goRow = g => opt(g.href, g.n, `<span class="qpl">${HI.arrow || ""}</span><span class="qm"><b>${hl(g.n, R.q)}</b></span><span class="qr">${g.href[0] === "!" ? "Open" : "Page"}</span>`);
  const groups = [
    ["Go to", R.go.map(goRow)],
    ["Tournaments", R.events.map(evRow)],
    ["Teams", R.teams.map(n => opt(`#t-${teamSlug(n)}`, `${n}, team`, `${logo(n)}<span class="qm"><b>${hl(n, R.q)}</b><span>${esc(T[n] ? eloLine(n) : ctxLine(n))}</span></span><span class="qr">Team</span>`))],
    ["Players", R.players.map(p => opt(phref(p.id), `${p.id}, ${p.team} (opens HLTV)`, `<span class="qpl">${ICON.user}</span><span class="qm"><b>${hl(p.id, R.q)}${p.coach ? ` <span class="dim">(coach)</span>` : ""}</b><span>${p.name ? `${hl(p.name, R.q)}, ` : ""}${esc(p.past ? `with ${p.team} at ${p.past}` : p.team)}</span></span>${logo(p.team, "sm")}`))],
    ["Matches", R.matches.map(m => {
      const st = recentLive(m) ? `<span class="loss">Live</span>` : m.finished ? `${m.w1}:${m.w2}` : m.day ? fmtDay(m.day) : "To be announced";
      return opt(`#m-${m.id}`, `${m.t1} vs ${m.t2}, ${EV_BY[m.ev].name}`, `<span class="qvs">${logo(m.t1, "sm")}${logo(m.t2, "sm")}</span><span class="qm"><b>${hl(m.t1, R.q)} vs ${hl(m.t2, R.q)}</b><span>${esc(EV_BY[m.ev].name)}, ${esc(m.stage)}</span></span><span class="qr">${st}</span>`);
    })],
  ].filter(([, xs]) => xs.length);
  let k = 0;
  list.innerHTML = groups.length ? groups.map(([h, xs], gi) => `<div class="qgrp" role="group" aria-labelledby="qg${gi}"><div class="qgh" id="qg${gi}" role="presentation">${h}</div>${xs.map(x =>
      `<div class="qopt" role="option" id="qo${k++}" data-href="${esc(x.href)}" aria-selected="false" aria-label="${esc(x.label)}">${x.body}</div>`).join("")}</div>`).join("")
    : R.empty ? "" : `<p class="qempty" role="presentation">Nothing matches "${esc(inp.value.trim())}". Try a team, a player's nickname or an event.</p>`;
  list.hidden = false;
  inp.setAttribute("aria-expanded", "true");
  qSel = -1; inp.removeAttribute("aria-activedescendant");
}
function moveSel(d) {
  const opts = [...document.querySelectorAll("#qList .qopt")];
  if (!opts.length) return;
  qSel = qSel < 0 ? (d > 0 ? 0 : opts.length - 1) : (qSel + d + opts.length) % opts.length;
  opts.forEach((o, i) => o.setAttribute("aria-selected", i === qSel ? "true" : "false"));
  opts[qSel].scrollIntoView({ block: "nearest" });
  $("#q").setAttribute("aria-activedescendant", opts[qSel].id);
}
function closeList() {
  const list = $("#qList"), inp = $("#q");
  list.hidden = true; list.innerHTML = ""; qSel = -1;
  inp.setAttribute("aria-expanded", "false"); inp.removeAttribute("aria-activedescendant");
}
function openSearch() {
  $("#top").classList.add("qon"); $("#qOpen").setAttribute("aria-expanded", "true");
  $("#q").focus();
  renderSearch();
}
function closeSearch(clear) {
  closeList();
  if (clear) $("#q").value = "";
  const wasOpen = $("#top").classList.contains("qon");
  $("#top").classList.remove("qon"); $("#qOpen").setAttribute("aria-expanded", "false");
  return wasOpen;
}
function goSearch(opt) {
  const href = opt.dataset.href;
  closeSearch(true); $("#q").blur();
  if (href === "!settings") { if (window.FO_ALERTS) window.FO_ALERTS.open(); return; }
  if (href === "!privacy" || href === "!terms") { const a = document.querySelector(href === "!privacy" ? "[data-privacy]" : "[data-tos]"); if (a) a.click(); return; }
  if (/^https?:/i.test(href)) { const u = extHref(href, "hltv"); if (u) window.open(u, "_blank", "noopener"); return; }   // a player: HLTV only
  if (!href || href[0] !== "#") return;
  if (location.hash === href) route(); else location.hash = href.slice(1);
}
$("#q").addEventListener("input", renderSearch);
$("#q").addEventListener("focus", renderSearch);   // an empty box lists the pages and the tournaments on now
$("#q").addEventListener("keydown", e => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if ($("#qList").hidden) renderSearch(); moveSel(e.key === "ArrowDown" ? 1 : -1); }
  else if (e.key === "Enter") {
    const opts = document.querySelectorAll("#qList .qopt");
    const o = opts[qSel >= 0 ? qSel : 0];
    if (o) { e.preventDefault(); goSearch(o); }
  } else if (e.key === "Escape") {
    e.preventDefault();
    if (!$("#qList").hidden) closeList();
    else if (closeSearch(false)) $("#qOpen").focus();
    else { $("#q").value = ""; $("#q").blur(); }
  }
});
// a click on a result must not blur the input first
$("#qList").addEventListener("mousedown", e => e.preventDefault());
$("#qList").addEventListener("click", e => { const o = e.target.closest(".qopt"); if (o) goSearch(o); });
$("#q").addEventListener("blur", () => setTimeout(() => {
  if (document.activeElement === $("#q")) return;
  closeList();
  // the phone search row stays open only while it has focus or text
  if (!$("#q").value.trim() && !$("#qClose").matches(":focus")) closeSearch(false);
}, 120));
$("#qOpen").addEventListener("click", openSearch);
$("#qClose").addEventListener("click", () => { closeSearch(true); $("#qOpen").focus(); });
document.addEventListener("keydown", e => {
  if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target;
  if (t.closest && t.closest("input, textarea, select, [contenteditable], dialog[open]")) return;
  e.preventDefault(); openSearch();
});
// Ctrl K (Cmd K on a Mac) opens search too; the hint in the box shows the right one
const IS_MAC = /Mac|iPhone|iPad|iPod/.test((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || navigator.userAgent);
$("#qKey").textContent = IS_MAC ? "⌘ K" : "Ctrl K";
$("#qKey").title = `Press ${IS_MAC ? "⌘ K" : "Ctrl K"} or / to search`;
// screen readers announce the shortcut from the controls themselves, not only the hint's title
for (const id of ["#q", "#qOpen"]) { const n = $(id); if (n) n.setAttribute("aria-keyshortcuts", `${IS_MAC ? "Meta+K" : "Control+K"} /`); }
document.addEventListener("keydown", e => {
  if (!(IS_MAC ? e.metaKey : e.ctrlKey) || e.altKey || e.shiftKey || String(e.key).toLowerCase() !== "k") return;
  if (document.querySelector("dialog[open]")) return;
  e.preventDefault(); openSearch();
});
document.addEventListener("pointerdown", e => { if (!e.target.closest("#qwrap")) { closeList(); if (!$("#q").value.trim()) closeSearch(false); } });
window.addEventListener("hashchange", () => closeSearch(true));

