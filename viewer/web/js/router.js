// The one page title every section page uses (Tournaments, Matches, Rankings, Simulate, Stats): same size,
// same place, so nothing jumps when moving between tabs. `right` is optional content at the far end.
const pageHead = (title, right = "", id = "") => `<header class="pg-hd"><h1${id ? ` id="${id}"` : ""}>${esc(title)}</h1>${right}</header>`;

/* ---------------- router + interactions ---------------- */
/* After every render, route() runs these with #view: `now` before the first paint, `frame` once the browser has laid
   the page out (the fits that size a view to the window, and a long list's next rows). In this order; a view adds
   its own with afterRender(fn, "now" | "frame"). */
const AFTER_RENDER = { now: [], frame: [] };
const afterRender = (fn, when = "frame") => { AFTER_RENDER[when].push(fn); };
afterRender(() => hoFitRes(), "now"); afterRender(() => anPaginate(), "now"); afterRender(() => h2Fit(), "now");
for (const f of [hoFitRes, anPaginate, h2Fit, mxFit, tmFit, recFit, rkFit]) afterRender(() => f());
afterRender(v => v.querySelectorAll("[data-more]").forEach(moreFill));
/* The route table: one row a page, [does it take the hash, the top-bar tab it lights ("" none), its view]; the
   first row that takes the hash wins (a page's own sections, #matches.results or #e-<slug>.maps, are its rows'). */
const sect = h => h.split(".")[1] || "";
const ROUTES = [
  [h => h === "" || h === "home" || h === "compare", "home", () => viewHome()],
  [h => h === "major" || h.startsWith("major."), "major", h => viewMajor(h.slice(6))],
  [h => h === "events", "events", () => viewEvents()],
  [h => h === "teams", "rankings", () => viewTeams()],
  [h => h === "simulate", "simulate", () => viewSimulate()],
  [h => h === "record" || h.startsWith("record."), "record", h => viewRecord(sect(h))],
  [h => h === "matches" || h.startsWith("matches."), "matches", h => viewMatches(sect(h))],
  [h => h === "rankings" || h.startsWith("rankings."), "rankings", () => viewRankings()],
  [h => h === "user", "", () => viewUser()],
  [h => h === "beta", "", () => viewBeta()],
  [h => h.startsWith("p-"), "rankings", h => viewPlayer(h.slice(2))],
  [h => h.startsWith("m-"), "events", h => viewMatch(h.slice(2))],
  [h => h.startsWith("t-"), "rankings", h => viewTeam(h.slice(2))],
  [h => h.startsWith("e-"), "events", h => { const [slug, sub = ""] = h.slice(2).split("."); return viewEvent(slug, sub); }],
];
function route() {
  // a malformed %-sequence (#%E0%A4%A) falls back to the raw hash and shows the not-found view, never a blank page
  const raw = (location.hash || "#home").slice(1);
  let h; try { h = decodeURIComponent(raw); } catch (e) { h = raw; }
  PAIR = null; MORE.clear();
  // the first row of the route table that takes the hash; a hash no row takes shows Home
  const r = ROUTES.find(([takes]) => takes(h));
  const html = r ? r[2](h) : viewHome(), tab = r ? r[1] : "home";
  $("#view").classList.toggle("wide", !h || h === "home" || h === "compare");
  const hubWide = tab === "major" || tab === "matches" || tab === "simulate" || h.startsWith("rankings") || h.startsWith("p-") || h === "user";
  $("#view").classList.toggle("rwide", tab === "record" || hubWide);
  // the top bar follows the page width so its edges line up with the content
  document.body.dataset.w = (tab === "record" || hubWide || !h || h === "home" || h === "compare") ? "wide" : "";
  // tournament pages use the home page's width and grid
  const evWide = h === "events" || h.startsWith("e-"); $("#view").classList.toggle("ewide", evWide); if (evWide) document.body.dataset.w = "wide";
  const v = $("#view");
  // a match page is the home dashboard for one series: same width and spacing as Home
  const homeLike = tab === "home" || h.startsWith("m-") || h.startsWith("t-");
  if (h.startsWith("m-") || h.startsWith("t-")) document.body.dataset.w = "wide";
  document.body.dataset.page = homeLike ? "home" : tab === "major" ? "major" : "";
  // the PGL artwork is requested only while the Major tab is open
  if (tab === "major" && IMG && IMG.site && IMG.site.major) document.documentElement.style.setProperty("--major-bg", `url("${IMG.site.major}")`);
  else document.documentElement.style.removeProperty("--major-bg");
  const bars = (location.hash || "#home") === lastBarHash ? barState(v) : null;   // only a same-page glide reads them
  v.innerHTML = html;
  skKeep(v);
  ddEnhance(v);
  const cu = v.querySelector("#hoCards");
  if (cu) { cu.scrollLeft = homeUi.cuScroll; hoPagerSync(cu); }
  applyPair(v);
  h2Page = 0; for (const f of AFTER_RENDER.now) f(v); requestAnimationFrame(() => { for (const f of AFTER_RENDER.frame) f(v); });
  document.querySelectorAll(".tabs a").forEach(a => a.dataset.tab === tab ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  animateBars(v, bars);
  return h;
}
// Analytics pages: group the tab's sections into pages that fit the fixed panel; arrows step through them
let h2Page = 0;
function h2Fit() {
  const list = document.querySelector(".h2h-tab .h2-list"), pg = document.querySelector(".h2h-tab .h2-pg");
  if (!list) return;
  const rows = [...list.children];
  rows.forEach(r => { r.hidden = false; });
  if (pg) pg.hidden = true;
  if (matchMedia("(max-width: 1100px)").matches) return;
  if (pg) { $("#h2Cnt").textContent = "00–00 of 00"; pg.hidden = false; }   // the pager takes header room: measure with it in place
  // stacked under the lineups (a narrow tab): the page scrolls, so every meeting shows
  const grid = list.closest(".h2h-grid");
  if (grid && getComputedStyle(grid).gridTemplateColumns.split(" ").length < 2) { if (pg) pg.hidden = true; return; }
  const body = document.getElementById("hoBody");
  if (!body || !rows.length) return;
  const hs = rows.map(r => r.offsetHeight);
  if (!hs[0]) return;
  // measure the room with the list collapsed to one row, so a long list cannot stretch the tab it is measured against
  rows.forEach((r, i) => { r.hidden = i > 0; });
  // the room under the header row: the tab body's bottom edge less the panel's own bottom padding
  const panel = list.closest(".h2h-p"), pcs = getComputedStyle(panel);
  const room = body.getBoundingClientRect().bottom - parseFloat(getComputedStyle(body).paddingBottom) - list.getBoundingClientRect().top - parseFloat(pcs.paddingBottom) - 2;
  // pages of whole rows (they differ in height when a long tournament name wraps)
  const pages = [];
  let cur = [], used = 0;
  hs.forEach((h, i) => {
    if (cur.length && used + h > room) { pages.push(cur); cur = []; used = 0; }
    cur.push(i); used += h;
  });
  pages.push(cur);
  if (pages.length < 2) { rows.forEach(r => { r.hidden = false; }); if (pg) pg.hidden = true; return; }
  h2Page = Math.min(Math.max(0, h2Page), pages.length - 1);
  rows.forEach((r, i) => { r.hidden = !pages[h2Page].includes(i); });
  if (pg) {
    pg.hidden = false;
    const pr = pages[h2Page];
    $("#h2Cnt").textContent = `${pr[0] + 1}\u2013${pr[pr.length - 1] + 1} of ${rows.length}`;
    pg.querySelector('[data-h2pg="-1"]').disabled = h2Page <= 0;
    pg.querySelector('[data-h2pg="1"]').disabled = h2Page >= pages.length - 1;
  }
}
document.addEventListener("click", e => {
  const b = e.target.closest && e.target.closest("[data-h2pg]");
  if (!b || b.disabled) return;
  h2Page += +b.dataset.h2pg; h2Fit();
});
addEventListener("resize", () => h2Fit());
function anPaginate() {
  const box = document.getElementById("anPages"), body = document.getElementById("hoBody");
  if (!box || !body) return;
  const kids = [...box.children];
  kids.forEach(k => { k.hidden = false; });
  const nav = body.querySelector(".an-nav");
  if (matchMedia("(max-width: 1100px)").matches) { if (nav) nav.hidden = true; return; }
  const cs = getComputedStyle(body), gap = parseFloat(getComputedStyle(box).rowGap) || 0;
  const room = body.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - (nav ? nav.offsetHeight + 8 : 0);
  const pages = [];
  let cur = [], h = 0;
  for (const k of kids) {
    const kh = k.offsetHeight;
    if (cur.length && h + gap + kh > room) { pages.push(cur); cur = []; h = 0; }
    cur.push(k); h += (cur.length > 1 ? gap : 0) + kh;
  }
  if (cur.length) pages.push(cur);
  desk.anPage = Math.min(Math.max(0, desk.anPage || 0), pages.length - 1);
  pages.forEach((pg, i) => pg.forEach(k => { k.hidden = i !== desk.anPage; }));
  if (nav) {
    nav.hidden = pages.length < 2;
    $("#anPgN").textContent = `Page ${desk.anPage + 1} of ${pages.length}`;
    nav.querySelector('[data-anpg="-1"]').disabled = desk.anPage <= 0;
    nav.querySelector('[data-anpg="1"]').disabled = desk.anPage >= pages.length - 1;
  }
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-anpg]");
  if (!b || b.disabled) return;
  desk.anPage = (desk.anPage || 0) + +b.dataset.anpg; anPaginate();
});
addEventListener("resize", () => anPaginate());
// Latest results on the home page runs exactly as tall as the tabs + tab panel beside it: rows that
// would not fit whole are hidden (re-checked on resize)
function hoFitRes() {
  const r = document.querySelector(".ho > .ho-res");
  if (!r) return;
  const rows = [...r.querySelectorAll(".ho-rr")];
  rows.forEach(x => { x.hidden = false; });
  if (matchMedia("(max-width: 1100px)").matches) {
    rows.slice(5).forEach(x => { x.hidden = true; });
    return;
  }
  const ft = r.querySelector(".ho-rf");
  const lim = r.getBoundingClientRect().bottom - parseFloat(getComputedStyle(r).paddingBottom || 0) - (ft ? ft.offsetHeight : 0);
  // One layout: read every box first, then hide. A hidden row (display: none in a grid panel with
  // align-content: start and one uniform gap) lifts every later row, in its panel and in any panel
  // below it (the event rail), by its own height plus one gap: the distance from the bottom of the box
  // before it to its own bottom. Simulating that from the measured boxes hides the same rows as
  // re-measuring each row after hiding the ones before it, without a layout per row.
  const box = rows.map(x => x.getBoundingClientRect());
  const prev = rows.map((x, i) => x.previousElementSibling ? x.previousElementSibling.getBoundingClientRect().bottom : box[i].top);
  let up = 0;
  const hide = rows.map((x, i) => {
    if (box[i].bottom - up <= lim + 1) return false;
    up += box[i].bottom - prev[i];
    return true;
  });
  rows.forEach((x, i) => { if (hide[i]) x.hidden = true; });
}
addEventListener("resize", () => { hoFitRes(); footFit(); });
// #view's min-height (CSS) reads the measured header and footer heights, so a short page ends exactly at the
// screen's foot whatever the footer wraps to; a long page simply scrolls to its footer
// Written only when a height changes, by a ResizeObserver: setting them on every page change restyled and re-laid out
// the whole page a second time on each click.
const FOOT_H = { "--headh": "", "--footh": "" };
function footSet(name, px) {
  const v = `${Math.round(px)}px`;
  if (FOOT_H[name] !== v) { FOOT_H[name] = v; document.documentElement.style.setProperty(name, v); }
}
function footFit() {
  const h = document.querySelector("header.top"), f = $("#siteFoot");
  if (h) footSet("--headh", h.offsetHeight);
  if (f) footSet("--footh", f.offsetHeight);
}
if (window.ResizeObserver) {
  const ro = new ResizeObserver(es => es.forEach(e => {
    const px = e.borderBoxSize && e.borderBoxSize[0] ? e.borderBoxSize[0].blockSize : e.target.offsetHeight;
    footSet(e.target.id === "siteFoot" ? "--footh" : "--headh", px);
  }));
  const watch = () => [document.querySelector("header.top"), $("#siteFoot")].forEach(el => el && ro.observe(el));
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch); else watch();
}
// Match Center / Simulate list: as many slots as fit between the list's top and the bottom of the
// window (less its pager and the site footer), so the panel ends at the screen's foot. Re-renders
// only when the count changes; the phone layout (rows sized by content) is left alone.
function mxFit() {
  const db = document.querySelector(".mc-db");
  if (!db) return;
  const slot = parseFloat(getComputedStyle(db).gridAutoRows);
  if (!(slot > 0)) return;
  const below = (db.parentElement.querySelector(".mc-ft")?.offsetHeight || 0) + ($("#siteFoot")?.offsetHeight || 0) + 24;
  const avail = window.innerHeight - (db.getBoundingClientRect().top + window.scrollY) - below;
  const rows = Math.max(MX_ROWS_MIN, Math.min(MX_ROWS_MAX, Math.floor(avail / slot)));
  if (rows === MX_ROWS) return;
  MX_ROWS = rows;
  // only the list and its pager depend on the slot count (nothing above it moves): rebuild those in place
  // instead of the whole page, which re-ran route() and a second full layout on the first visit
  const ft = db.nextElementSibling;
  if (MX_LAST && ft && ft.classList.contains("mc-ft")) { ft.remove(); db.outerHTML = mxPaged(...MX_LAST); }
  else rerender();
}
// Stats: the tab box reaches down to the site footer (desktop; 36rem is the CSS fallback), and the call log
// and team table take as many rows as fit it. Re-renders only when a page size changes; phones stack.
function recFit(depth = 0) {
  const box = document.querySelector(".rec-tab");
  if (!box) return;
  if (matchMedia("(max-width: 1100px)").matches) { box.style.height = ""; return; }
  const foot = ($("#siteFoot") || {}).offsetHeight || 0, pad = parseFloat(getComputedStyle($("#view")).paddingBottom) || 0;
  const want = `${Math.max(560, innerHeight - (box.getBoundingClientRect().top + scrollY) - foot - pad - 2)}px`;
  if (box.style.height !== want) box.style.height = want;
  let again = false;
  const t3 = !!document.querySelector(".rec-t3");   // the lists follow the team table there (below)
  const lim = { evPage: [3, 20], lb: [10, 20], cards: [10, 20], page: t3 ? [10, 20] : [5, 30] };
  for (const [id, key, sel] of [["rec-log", "logPage"], ["rec-teams", "page"], ["rec-tours", "evPage"], ...(t3 ? [] : [["rec-best", "lb", ".lb .row:not(.lh)"], ["rec-bc", "cards", ".bcl .row:not(.lh)"]])]) {
    const pnl = document.getElementById(id), rows = pnl ? pnl.querySelectorAll(sel || "tbody tr") : [];
    if (rows.length < 2 || rows.length < TRACK[key]) continue;   // a short last page says nothing about the fit
    const rh = rows[1].getBoundingClientRect().top - rows[0].getBoundingClientRect().top;
    const spare = pnl.getBoundingClientRect().bottom - parseFloat(getComputedStyle(pnl).paddingBottom || 0) - rows[rows.length - 1].getBoundingClientRect().bottom;
    const [lo, hi] = lim[key] || [5, 30], n = Math.max(lo, Math.min(hi, rows.length + Math.floor(spare / rh)));
    if (rh > 0 && n !== TRACK[key]) { TRACK[key] = n; again = true; }
  }
  // Teams & best calls: the three columns line up row for row, so they share the team table's page size (10-20)
  if (document.querySelector(".rec-t3")) {
    const n = Math.max(10, Math.min(20, TRACK.page));
    for (const k of ["page", "lb", "cards"]) if (TRACK[k] !== n) { TRACK[k] = n; again = true; }
  }
  if (!again) return;
  // only the tab box depends on the page sizes: rebuild its panels in place (the box keeps its height) instead
  // of the whole page, which re-ran route() and a second full layout on the first visit; then fit once more
  const t = document.createElement("template");
  t.innerHTML = viewRecord((location.hash.split(".")[1] || ""), true);
  const nb = t.content.firstElementChild;
  if (!nb || nb.className !== box.className) { rerender(); return; }
  box.replaceChildren(...nb.childNodes);
  ddEnhance(box);
  if (depth < 2) recFit(depth + 1);
}
let recFitT = 0;
addEventListener("resize", () => { clearTimeout(recFitT); recFitT = setTimeout(recFit, 150); });
// Rankings: as many rows a page as fit between the table's first row and the site footer (desktop), so the panel
// ends at the screen's foot like Stats; phones page 15 cards. Re-renders only when the page size changes.
function rkFit() {
  const p = document.querySelector(".rk-p");
  if (!p) return;
  const rows = p.querySelectorAll(".rk-tb tbody tr");
  let n = 15;
  if (matchMedia("(max-width: 760px)").matches) p.style.minHeight = "";
  else if (rows.length > 1) {
    const top = rows[0].getBoundingClientRect().top, rh = (rows[rows.length - 1].getBoundingClientRect().bottom - top) / rows.length;
    const foot = ($("#siteFoot") || {}).offsetHeight || 0, pad = parseFloat(getComputedStyle($("#view")).paddingBottom) || 0;
    const avail = innerHeight - (top + scrollY) - foot - pad - (parseFloat(getComputedStyle(p).paddingBottom) || 0) - 2;
    n = Math.max(8, Math.min(40, Math.floor(avail / rh)));
    p.style.minHeight = `${Math.max(0, innerHeight - (p.getBoundingClientRect().top + scrollY) - foot - pad - 2)}px`;   // the panel reaches the footer's gap, as Stats' box
  }
  if (n === rkUi.page) return;
  rkUi.off = Math.floor(rkUi.off / n) * n; rkUi.page = n; rerender();
}
let rkFitT = 0;
addEventListener("resize", () => { clearTimeout(rkFitT); rkFitT = setTimeout(rkFit, 150); });
let mxFitT = 0;
addEventListener("resize", () => { clearTimeout(mxFitT); mxFitT = setTimeout(mxFit, 150); });
// rows measure taller before the web font arrives: fit again once it has
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { hoFitRes(); anPaginate(); h2Fit(); rkFit(); });
// the first visit to Stats or Matches built the call tables (both cached for the visit) inside the click:
// build them once the browser is idle after first paint instead (no fetch, same values)
(window.requestIdleCallback || (f => setTimeout(f, 2000)))(() => { callLog(); mxRecord(); }, { timeout: 5000 });

let lastHash = null;
// Every screen sends its own page view: a second team, match, player or event
// counts, and so does a section inside a page (matches.live, a tournament tab).
function vaSeg(s) {
  const t = String(s).replace(/[^A-Za-z0-9._~-]+/g, "-").replace(/^-+|-+$/g, "");
  return t || "page";
}
function vaPage(h) {
  const page = h || "home";
  const dot = page.indexOf(".");
  const head = dot < 0 ? page : page.slice(0, dot);
  const sub = dot < 0 ? "" : page.slice(dot + 1);
  let path = "/home";
  if (head === "events") path = "/events";
  else if (head === "teams" || head === "rankings") path = "/rankings";
  else if (head === "simulate") path = "/simulate";
  else if (head === "major") path = "/major";
  else if (head === "record") path = "/stats";
  else if (head === "matches") path = "/matches";
  else if (head === "user") path = "/user";
  else if (head === "beta") path = "/beta";
  else if (head.startsWith("p-")) path = "/player/" + vaSeg(head.slice(2));
  else if (head.startsWith("m-")) path = "/match/" + vaSeg(head.slice(2));
  else if (head.startsWith("t-")) path = "/team/" + vaSeg(head.slice(2));
  else if (head.startsWith("e-")) path = "/event/" + vaSeg(head.slice(2));
  if (sub) path += "/" + vaSeg(sub);
  if (window.va) window.va("pageview", { path });
}
// Back / Forward returns to where the visitor was: each history entry keeps its scroll
// position in history.state (manual restoration: the page renders only after the hash changes).
// popstate fires before hashchange; a link click makes a new entry whose state is null.
let backY = null;
// a page change that should keep the visitor where they are (the court's arrows stepping to the next match)
let stayY = null;
if ("scrollRestoration" in history) history.scrollRestoration = "manual";
addEventListener("popstate", e => { backY = e.state && typeof e.state.y === "number" ? e.state.y : null; });
(() => {
  let t = 0;
  addEventListener("scroll", () => {
    clearTimeout(t);
    t = setTimeout(() => { try { history.replaceState(Object.assign({}, history.state, { y: window.scrollY }), ""); } catch (e) { /* rate-limited */ } }, 200);
  }, { passive: true });
})();
function go() {
  const page = s => String(s || "").split(".")[0];
  let next = (location.hash || "#home").slice(1);
  try { next = decodeURIComponent(next); } catch (e) { /* route() shows not-found */ }
  // a new page closes what was open over the old one: an iPhone swipe back would leave a dialog over it
  const newPage = page(next) !== page(lastHash);
  if (newPage) {
    desk.evOpen = rec.fOpen = false;
    for (const d of document.querySelectorAll("dialog[open]")) d.close();
  }
  // every page swaps at once: a View Transition cross-fade snapshotted the old page and held input for its
  // .18 s, which read as lag on every click
  show(page);
}
function show(page) {
  const h = route();
  const y = stayY != null ? stayY : backY; backY = stayY = null;
  // a new page starts at the top (or where Back left it); a section tab of the same page (#e-slug.matches, #t-slug.maps) keeps the scroll
  if (h !== lastHash) {
    if (page(h) !== page(lastHash)) {
      window.scrollTo(0, y || 0);
      // a page still fetching its file is too short to reach y: rerender() retries when it arrives
      wantY = y && window.scrollY < y - 2 ? y : null;
    }
    lastHash = h; vaPage(h);
  }
  panelWatch();
}
let wantY = null;
for (const ev of ["wheel", "touchstart", "keydown", "pointerdown"]) addEventListener(ev, () => { wantY = null; }, { passive: true });
// Android Back closes an open popover panel (Evidence, Record filters) as it closes a dialog:
// a CloseWatcher while one is open (Chrome family); Esc is handled by the keydown listeners
let panelCw = null;
function panelWatch() {
  const open = !!(desk.evOpen || rec.fOpen);
  if (!open && panelCw) { const w = panelCw; panelCw = null; w.destroy(); }
  else if (open && !panelCw && window.CloseWatcher) {
    try {
      panelCw = new CloseWatcher();
      panelCw.onclose = () => { panelCw = null; desk.evOpen = rec.fOpen = false; rerender(); };
    } catch (e) { panelCw = null; }
  }
}
// scrollbars show only while something scrolls (capture: scroll events do not bubble)
(() => {
  // one timer per scroller, re-armed lazily: a scroll event only stamps the time (no class
  // write or timer churn per event); the class comes off 900 ms after the last scroll
  const last = new WeakMap();
  const off = el => { const t = 900 - (performance.now() - last.get(el)); if (t > 0) setTimeout(off, t, el); else { el.classList.remove("sb-on"); last.delete(el); } };
  addEventListener("scroll", e => {
    const el = e.target === document ? document.documentElement : e.target;
    if (!el || !el.classList) return;
    const armed = last.has(el);
    last.set(el, performance.now());
    if (!armed) { el.classList.add("sb-on"); setTimeout(off, 900, el); }
  }, { capture: true, passive: true });
})();
window.addEventListener("hashchange", go);
document.addEventListener("scroll", e => { if (e.target && e.target.id === "hoCards") { homeUi.cuScroll = e.target.scrollLeft; hoPagerSync(e.target); } }, { capture: true, passive: true });
window.addEventListener("resize", () => { const c = $("#hoCards"); if (c) hoPagerSync(c); });

function rerender() {
  const y = window.scrollY;
  // Lazy Major data can arrive just after a pick closes its dialog. Preserve
  // focus through every redraw, including redraws after the close callback.
  const active = document.activeElement;
  const majorCard = active && active.closest && active.closest(".mj-pe [data-mjx]");
  const majorFocus = majorCard && !document.querySelector("#mjDlg[open]")
    ? { key: majorCard.dataset.mjx, stage: majorCard.closest(".mj-pe").dataset.mjk, hash: location.hash } : null;
  route();
  window.scrollTo(0, wantY != null ? wantY : y);
  if (wantY != null && window.scrollY >= wantY - 2) wantY = null;
  if (majorFocus && location.hash === majorFocus.hash && !document.querySelector("#mjDlg[open]")) {
    const card = [...document.querySelectorAll(".mj-pe [data-mjx]")].find(el =>
      el.dataset.mjx === majorFocus.key && el.closest(".mj-pe").dataset.mjk === majorFocus.stage);
    if (card) card.focus({ preventScroll: true });
  }
  panelWatch();
}
