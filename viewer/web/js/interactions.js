// the clicks the features registered with on("click", ...) (core.js), in load order: widgets (map cards), desk (veto
// tape), home-rail (team chooser), follow (star), home (dashboard, Evidence), events-list, event, event-follow, team,
// record (Stats, Filters), rankings
onListen("click");
// Tournaments list: a double click or Enter on a row opens the tournament (a click only selects it)
document.addEventListener("dblclick", e => { const r = e.target.closest && e.target.closest("[data-tzsel]"); if (r) location.hash = `e-${r.dataset.tzsel}`; });
document.addEventListener("keydown", e => {
  const r = e.key === "Enter" && e.target.closest && e.target.closest("[data-tzsel]");
  if (r) { e.preventDefault(); location.hash = `e-${r.dataset.tzsel}`; }
});
// a resize that changes how many rows fit keeps the selected event in view
let tzRz = 0;
addEventListener("resize", () => { clearTimeout(tzRz); tzRz = setTimeout(() => {
  if (!$("#tzList")) return;
  tzFitStrips(); tzFitTeams(); tzRefit();
}, 150); });
document.addEventListener("input", e => { if (e.target.id === "tzQ") { tzF.q = e.target.value; tzPage = 0; tzRefreshList(); } });
document.addEventListener("change", e => { if (e.target.id === "tzRg") { tzF.rg = e.target.value; tzPage = 0; tzRefreshList(); } });
document.addEventListener("keydown", e => {
  const tb = e.target.closest && e.target.closest(".ho-tl [role=tab]");
  if (!tb || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
  e.preventDefault();
  const ks = [...document.querySelectorAll(".ho-tl [role=tab][data-dtab]")].map(x => x.dataset.dtab), i = ks.indexOf(tb.dataset.dtab);
  desk.tab = ks[e.key === "Home" ? 0 : e.key === "End" ? ks.length - 1 : (i + (e.key === "ArrowRight" ? 1 : -1) + ks.length) % ks.length];
  rerender(); const n = $(`#hoTab-${desk.tab}`); if (n) n.focus();
});
document.addEventListener("change", e => {
  const t = e.target;
  if (t.dataset && t.dataset.rf) { rec[t.dataset.rf] = t.value; rec.limit = TRACK.page; rec.off = 0; rerender(); }
  if (t.dataset && t.dataset.tier) { tierOn[t.dataset.tier] = t.checked; saveTiers(); rerender(); const b = $(`[data-tier="${t.dataset.tier}"]`); if (b) b.focus({ preventScroll: true }); }
});
// Escape closes the Every call Filters popup (an open drop-down inside it closes first: it stops the key)
document.addEventListener("keydown", e => { if (e.key === "Escape" && desk.evOpen) { desk.evOpen = false; rerender(); } });
document.addEventListener("keydown", e => { if (e.key === "Escape" && rec.fOpen) { rec.fOpen = false; rerender(); const b = $(".rf-btn"); if (b) b.focus({ preventScroll: true }); } });
// Stats page search boxes: filter as you type, keeping the cursor in the box
document.addEventListener("input", e => {
  const el = e.target;
  if (!el.dataset || !el.dataset.rq) return;
  const k = el.dataset.rq, pos = el.selectionStart;
  rec[k] = el.value;
  if (k === "team") { rec.off = 0; rec.limit = TRACK.page; } else rec.toff = 0;
  rerender();
  const again = document.querySelector(`[data-rq="${k}"]`);
  if (again) { again.focus({ preventScroll: true }); try { again.setSelectionRange(pos, pos); } catch (_) { /* search inputs in some browsers */ } }
});
document.addEventListener("input", e => {
  if (e.target.id !== "dSearch") return;
  desk.q = e.target.value; // only the dialog's tile grid changes while typing
  const g = $("#dGrid");
  if (g) g.innerHTML = builderTiles();
});
// when the chooser closes (Escape, backdrop, its X), focus goes back to the button that opened it
document.addEventListener("close", e => {
  if (e.target.id !== "tDlg") return;
  const btn = $(`[data-chg="${dlgSide}"]`);
  if (btn && (document.activeElement === document.body || !document.activeElement || e.target.contains(document.activeElement))) btn.focus({ preventScroll: true });
}, true);

document.addEventListener("pointermove", e => {
  const svg = e.target.closest && e.target.closest("svg.spark");
  if (!svg) return;
  const tr = JSON.parse(svg.dataset.trace);
  const [L, R, Tp, B, lo, hi, W, H] = svg.dataset.geo.split(",").map(Number);
  const box = svg.getBoundingClientRect();
  const sx = (e.clientX - box.left) * W / box.width;
  const step = (W - L - R) / Math.max(1, tr.length - 1);
  const i = Math.max(0, Math.min(tr.length - 1, Math.round((sx - L) / step)));
  const x = L + i * step, y = Tp + (hi - tr[i][1]) * (H - Tp - B) / (hi - lo);
  const g = svg.querySelector(".hover");
  g.setAttribute("visibility", "visible");
  const ln = g.querySelector("line"); ln.setAttribute("x1", x); ln.setAttribute("x2", x);
  const c = g.querySelector("circle"); c.setAttribute("cx", x); c.setAttribute("cy", y);
  const tx = g.querySelector("text");
  tx.textContent = `${tr[i][1]} on ${fmtDate(tr[i][0])}${tr[i][2] ? ` (${tr[i][2]})` : ""}`;
  tx.setAttribute("x", x > W / 2 ? x - 8 : x + 8); tx.setAttribute("y", Math.max(Tp + 10, y - 8));
  tx.setAttribute("text-anchor", x > W / 2 ? "end" : "start");
});
document.addEventListener("pointerleave", e => {
  if (e.target.matches && e.target.matches("svg.spark")) e.target.querySelector(".hover").setAttribute("visibility", "hidden");
}, true);

// Stats: hover the season chart to read the nearest point (the team Elo chart's tooltip)
document.addEventListener("pointermove", e => {
  const svg = e.target.closest && e.target.closest("svg.rchart");
  if (!svg) return;
  const pts = JSON.parse(svg.dataset.pts), [W, H] = svg.dataset.geo.split(",").map(Number);
  const box = svg.getBoundingClientRect(), sc = box.width / W, sx = (e.clientX - box.left) / sc;
  let k = 0;
  for (let i = 1; i < pts.length; i++) if (Math.abs(pts[i][0] - sx) < Math.abs(pts[k][0] - sx)) k = i;
  const [px, py, day, v, what, hit] = pts[k], g = svg.querySelector(".hover"), tip = svg.parentElement.querySelector(".tm-tip");
  g.setAttribute("visibility", "visible");
  const ln = g.querySelector("line"); ln.setAttribute("x1", px); ln.setAttribute("x2", px);
  const c = g.querySelector("circle"); c.setAttribute("cx", px); c.setAttribute("cy", py);
  if (!tip) return;
  tip.innerHTML = `<b>${esc(fmtDate(day))}</b><span>Share right <strong>${v}%</strong></span><span class="tm-tg"><i class="${hit ? "win" : "loss"}">${hit ? "Right" : "Wrong"}</i> ${esc(what)}</span>`;
  tip.hidden = false;
  const X = px * sc, Y = py * (box.height / H), tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = `${Math.min(box.width - tw - 4, Math.max(4, X + 12 + tw > box.width ? X - tw - 12 : X + 12))}px`;
  tip.style.top = `${Math.max(4, Math.min(box.height - th - 4, Y - th / 2))}px`;
});
document.addEventListener("pointerleave", e => {
  if (!e.target.matches || !e.target.matches("svg.rchart")) return;
  e.target.querySelector(".hover").setAttribute("visibility", "hidden");
  const tip = e.target.parentElement.querySelector(".tm-tip"); if (tip) tip.hidden = true;
}, true);

