/* ---- the playoffs: QF / SF / Grand final, click the winner ---- */
function mjPoOdds(e) {
  const es = mjEvSim(e), pf = mjStageFile(e, "playoffs"), ps = pf && pf.sim && Array.isArray(pf.sim.teams) ? pf.sim.teams : null;
  const rows = ps ? ps.map(x => [x.team, { a3: 1, sf: x.sf, final: x.final, win: x.win }]).sort((a, b) => b[1].win - a[1].win)
    : es ? Object.entries(es.teams).filter(([, x]) => (x.a3 || 0) > .0005 || (x.win || 0) > 0).sort((a, b) => b[1].win - a[1].win || b[1].final - a[1].final || (b[1].a3 || 0) - (a[1].a3 || 0)) : [];
  if (!rows.length) return evSec(HI.bars, "Chances", "", `<p class="empty">${es === undefined ? "Loading the simulation…" : "No simulation of the playoffs yet."}</p>`, "mj-odds");
  return evSec(HI.bars, "Chances", "reach each round, from the simulation", `<div class="tablewrap"><table class="mj-tb"><thead><tr><th>Team</th><th class="n">Playoffs</th><th class="n">Semifinal</th><th class="n">Final</th><th class="n">Champion</th></tr></thead><tbody>${rows.slice(0, 12).map(([t, x]) => `<tr><td>${mjTLink(t)}</td>${[x.a3, x.sf, x.final, x.win].map(v => `<td class="n">${mjPct(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div><p class="mj-note">Statistics, not advice: do your own research.</p>`, "mj-odds");
}
function mjbPoView(e) {
  const md = mjbPo(e);
  if (md === undefined) return `<div class="mj-stage">${evSec(TZI.bracket, "Playoffs predictor", "", linesSk("Loading the bracket…", 6))}</div>`;
  if (STALE.on && MJ.fail && Object.keys(MJ.fail).length) return mjStaleNote(TZI.bracket, "Playoffs predictor", "");
  if (!md) return mjStaleNote(TZI.bracket, "Playoffs predictor", "");
  const ck = `${e.slug}|playoffs`, sel = MJ.sel[ck] && md.byKey[MJ.sel[ck]] ? MJ.sel[ck] : null;
  const any = Object.keys(mjbGet(e, "playoffs")).length;
  const open = c => md.rounds.find(R => R.c === c).list.some(x => !x.win && x.a && x.b);
  const team = (x, t, o) => {
    if (!t) return `<span class="mj-pt2 ph">${MJ_Q}<span>To be decided</span></span>`;
    const st = x.win ? (x.win === t ? " won" : " lost") : "", sd = md.seedOf(t);
    const body = `${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span>${sd ? `<small>${sd}</small>` : ""}`;
    return `<span class="mj-pt2${st}" title="${esc(mjFull(t))}">${body}</span>`;
  };
  const to = (c, i) => c === "q" ? `s${i >> 1}` : c === "s" ? "f0" : "ch";
  const col = R => `<div class="mj-poc"><h4>${esc(R.name === "Grand final" ? "Grand final" : R.name + "s")} <small>Bo${R.list[0].bo}</small></h4><div class="mj-pcg">${R.list.map(x => {
    const real = x.fx && x.fx.m, sc = x.lock && real ? `<span class="mj-psc">${real.t1 === x.a ? `${real.w1}-${real.w2}` : `${real.w2}-${real.w1}`}</span>` : "";
    return `<div class="mj-pm${x.lock ? " real" : ""}${sel === x.key ? " sel" : ""}" data-mjid="${x.c}${x.i}" data-mjto="${to(x.c, x.i)}," data-mjx="${esc(x.key)}" role="button" tabindex="0" aria-haspopup="dialog" aria-label="${esc(`Review ${x.a ? mjFull(x.a) : "To be decided"} versus ${x.b ? mjFull(x.b) : "To be decided"}${x.lock ? ", played result" : ", then choose the winner"}`)}">${team(x, x.a, x.b)}${team(x, x.b, x.a)}${sc}</div>`;
  }).join("")}</div></div>`;
  const ch = md.champ;
  const champ = `<div class="mj-poc mj-pch"><h4>Champion</h4><div class="mj-pcg"><div class="mj-pcb" data-mjid="ch">${ch ? `${mjLogo(ch, "lg")}<b>${esc(mjName(ch))}</b>` : `${MJ_Q}<span class="dim">To be decided</span>`}</div></div></div>`;
  const acts = `<span class="mj-ha"><button type="button" class="mj-btn" data-mjact="seed" data-mjr="all"${md.qf ? "" : " disabled"}>Higher seeds</button><button type="button" class="mj-btn" data-mjact="rand" data-mjr="all"${md.qf ? "" : " disabled"}>${MJ_SHUF}Shuffle all</button><button type="button" class="mj-btn" data-mjact="reset" data-mjr="all"${any ? "" : " disabled"}>Reset</button></span>`;
  const ctl = c => `<div class="mj-cc" role="group"><button type="button" class="mj-btn" data-mjact="reset" data-mjr="${c}"${any ? "" : " disabled"}>Reset</button><i aria-hidden="true">|</i><button type="button" class="mj-btn" data-mjact="rand" data-mjr="${c}"${open(c) ? "" : " disabled"} aria-label="Shuffle, weighted by the model">${MJ_SHUF}</button><i aria-hidden="true">|</i><button type="button" class="mj-btn" data-mjact="seed" data-mjr="${c}"${open(c) ? "" : " disabled"}>Higher seed</button></div>`;
  const cols = md.rounds.map(R => `<div class="mj-c on">${ctl(R.c)}${col(R)}</div>`).join("") + `<div class="mj-c on"><div class="mj-cc"></div>${champ}</div>`;
  const body = `<div class="mj-sx mj-po2" data-mjk="playoffs"><svg class="mj-ln" aria-hidden="true"></svg>${cols}</div>`;
  MJ.shown = sel;
  requestAnimationFrame(mjbAfter);
  return `<div class="mj-pe" data-mjk="playoffs">${evSec(TZI.bracket, "Playoffs predictor", "", body, "mj-pb", acts)}</div>`;
}

/* ---- after a draw: the dashed lines from each group to where its winners (green) and losers (red) go ---- */
function mjbLinks() {
  for (const box of document.querySelectorAll(".mj-sx")) {
    const svg = box.querySelector(".mj-ln");
    if (!svg || getComputedStyle(svg).display === "none") continue;
    const R = box.getBoundingClientRect(), d = { w: "", l: "" }, f = v => v.toFixed(1);
    for (const s of box.querySelectorAll("[data-mjto]")) {
      const a = s.getBoundingClientRect();
      if (!a.width) continue;
      s.dataset.mjto.split(",").forEach((id, j) => {
        const el = id && box.querySelector(`[data-mjid="${id}"]`), b = el && el.getBoundingClientRect();
        if (!b || !b.width) return;
        const y1 = a.top - R.top + a.height * (j ? .64 : .36), y2 = b.top - R.top + Math.min(b.height / 2, 30);
        if (b.left >= a.right - 2) {   // the next column
          const x1 = a.right - R.left, x2 = b.left - R.left, mx = x1 + (x2 - x1) / 2;
          d[j ? "l" : "w"] += `M${f(x1)} ${f(y1)}H${f(mx)}V${f(y2)}H${f(x2)}`;
        } else {   // the same column (2-2 to 3-2 / 2-3): round the right edge
          const x1 = a.right - R.left, x2 = b.right - R.left, ex = Math.max(x1, x2) + 9;
          d[j ? "l" : "w"] += `M${f(x1)} ${f(y1)}H${f(ex)}V${f(y2)}H${f(x2)}`;
        }
      });
    }
    svg.setAttribute("viewBox", `0 0 ${f(R.width)} ${f(R.height)}`);
    svg.innerHTML = `<path class="w" d="${d.w}"/><path class="l" d="${d.l}"/>`;
  }
}
function mjbAfter() {
  mjbLinks();
  const d = document.getElementById("mjDlg"), e = mjEvent();
  if (d && d.open && e && e.slug === MJ_DIALOG.slug) mjInfoPaint(e, MJ_DIALOG.stage, MJ_DIALOG.key);
}
// a phone shows one round at a time: arrows (and a swipe) move between them without a redraw
function mjbColGo(k, step) {
  const e = mjEvent(), md = e && MJ.mdl[`${e.slug}|${k}`];
  if (!md || k === "playoffs") return;
  const ck = `${e.slug}|${k}`, cur = MJ.col[ck] != null ? MJ.col[ck] : mjbColNow(md), on = Math.min(4, Math.max(0, cur + step));
  MJ.col[ck] = on;
  document.querySelectorAll(`.mj-sx[data-mjk="${k}"] .mj-c`).forEach(c => c.classList.toggle("on", +c.dataset.mjc === on));
  const sw = document.querySelector(".mj-rsw");
  if (sw) {
    sw.querySelector("span").innerHTML = `<b>Round ${on + 1}</b><small>${MJ_COLNAME[on]}</small>`;
    sw.querySelector('[data-mjcol="-1"]').disabled = !on;
    sw.querySelector('[data-mjcol="1"]').disabled = on >= 4;
  }
}
document.addEventListener("click", ev => {
  if (ev.target.closest && ev.target.closest("#mjDlg [data-mjreload]")) { location.reload(); return; }
  const pick = ev.target.closest && ev.target.closest("#mjDlg [data-mjdlg-pick]");
  if (pick) { ev.preventDefault(); mjDialogPick(pick.dataset.mjdlgPick); return; }
  const reset = ev.target.closest && ev.target.closest("[data-mjreset]");
  if (reset && !reset.disabled && /^#major(\.|$)/.test(location.hash)) {
    const pe = reset.closest(".mj-shell") && reset.closest(".mj-shell").querySelector(".mj-pe");
    const re = mjEvent(), rk = pe && pe.dataset.mjk;
    if (re && rk) mjbAct(re, rk, "reset", "all");
    return;
  }
  const t = ev.target.closest && ev.target.closest(".mj-pe [data-mjact], .mj-pe [data-mjx], .mj-pe [data-mjcol]");
  if (!t || !/^#major(\.|$)/.test(location.hash)) return;
  const pe = t.closest(".mj-pe"), k = pe && pe.dataset.mjk, e = mjEvent();
  if (!k || !e) return;
  const ck = `${e.slug}|${k}`;
  if (t.dataset.mjcol) { mjbColGo(k, +t.dataset.mjcol); return; }
  if (t.dataset.mjact) { mjbAct(e, k, t.dataset.mjact, t.dataset.mjr); return; }
  const xe = t.closest("[data-mjx]");
  if (!xe) return;
  ev.preventDefault();
  MJ.sel[ck] = xe.dataset.mjx;
  document.querySelectorAll(".mj-pe .sel").forEach(x => x.classList.remove("sel"));
  xe.classList.add("sel");
  mjDialogOpen(e, k, xe.dataset.mjx, xe);
});
document.addEventListener("keydown", ev => {
  if (ev.repeat || !["Enter", " "].includes(ev.key) || !/^#major(\.|$)/.test(location.hash)) return;
  const card = ev.target.closest && ev.target.closest(".mj-pe [data-mjx]");
  if (!card || ev.target !== card) return;
  ev.preventDefault();
  card.click();
});
let MJ_TOUCH = null;
document.addEventListener("touchstart", ev => { const s = ev.target.closest && ev.target.closest(".mj-sx"); MJ_TOUCH = s && ev.touches.length === 1 ? [ev.touches[0].clientX, ev.touches[0].clientY, s.dataset.mjk] : null; }, { passive: true });
document.addEventListener("touchend", ev => {
  if (!MJ_TOUCH || !ev.changedTouches.length) return;
  const dx = ev.changedTouches[0].clientX - MJ_TOUCH[0], dy = ev.changedTouches[0].clientY - MJ_TOUCH[1], k = MJ_TOUCH[2];
  MJ_TOUCH = null;
  if (Math.abs(dx) > 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) mjbColGo(k, dx < 0 ? 1 : -1);
}, { passive: true });
let MJ_RZ = 0;
window.addEventListener("resize", () => { cancelAnimationFrame(MJ_RZ); MJ_RZ = requestAnimationFrame(mjbLinks); });

// the stage shell: crest, stage title, switcher, the flowchart, this bracket's Pick'Em summary,
// and the same upcoming matches Home shows. #major with no stage opens on the stage in play.
function mjKicker(e) {
  const nm = String(e.name || "").trim(), m = nm.match(/^(.*?major)\s+(.+)$/i);
  return (m ? `${m[1]} / ${m[2]}` : nm).toUpperCase();
}
function mjStageWord(sub) {
  if (sub === "playoffs") return "Playoffs";
  return `Stage ${String(sub || "").replace(/\D/g, "").padStart(2, "0") || "01"}`;
}
function mjDeskMeta(e, st, sub) {
  if (sub === "playoffs") {
    const md = MJ.mdl[`${e.slug}|playoffs`];
    if (md && md.rounds && md.rounds.length) return md.rounds.map(R => `${R.name} Bo${R.list[0].bo}`).join(" · ");
    return "Single elimination · 8 teams";
  }
  const n = (st && st.teams.length) || 16, bos = new Set();
  for (const r of (st && st.rounds) || []) for (const g of r.groups || []) for (const b of (Array.isArray(g.bo) ? g.bo : [g.bo])) if (b) bos.add(b);
  const bo = bos.size ? `Bo${[...bos].sort((a, b) => a - b).join(" and Bo")} matches` : "Swiss matches";
  return `Swiss format · ${bo} · ${n} teams`;
}
function mjOutlook(sim, picks, kind) {
  if (sim === undefined) return `<p class="mj-ynote">Loading the model…</p>`;
  if (!sim || !sim.teams || !sim.teams.length) return `<p class="mj-ynote">${kind === "playoffs" ? "The playoff chances appear once the eight teams are set." : "The model scores this set once the stage is simulated."}</p>`;
  const filled = sim.rules.slots.reduce((n, sl) => n + ((picks[sl.k] || []).length), 0);
  if (!filled) return `<p class="mj-ynote">Choose winners on the bracket. This scores the 3-0, advance and 0-3 set that bracket makes.</p>`;
  const sc = mjScore(sim, picks), full = sc.total === sc.max;
  const row = (dt, dd) => `<div><dt>${dt}</dt><dd>${dd}</dd></div>`;
  return `<dl class="mj-ol">${row(`Chance of ${sc.need}+ correct`, full ? mjPct(sc.atLeast(sc.need), 0) : "—")}${row("Expected correct picks", `${sc.exp.toFixed(1)} / ${sc.max}`)}${row("Chance of a perfect Pick'Em", full ? mjPct(sc.atLeast(sc.max), 1) : "—")}</dl>${full ? "" : `<p class="mj-ynote">${sc.total} of ${sc.max} picks are in the bracket. The ${sc.need}+ and perfect chances appear once every slot is filled.</p>`}`;
}
function mjWatchCard(list) {
  if (!list || !list.rows || !list.rows.length) return "";
  const rows = list.rows.filter(w => w && w.t && T[w.t]).map(w => {
    const tt = T[w.t], meta = [tt.rank ? `#${tt.rank}` : "", tt.elo ? `${tt.elo} Elo` : ""].filter(Boolean).join(" · ");
    const inner = `${mjLogo(w.t, "sm")}<span><b>${esc(mjName(w.t))}</b>${meta ? `<small>${esc(meta)}</small>` : ""}</span><span><b>${mjPct(w.p)}</b></span>`;
    const slug = teamSlug(w.t);
    return slug
      ? `<a class="mj-watch" href="#t-${slug}" aria-label="${esc(`${mjName(w.t)} team page`)}">${inner}</a>`
      : `<div class="mj-watch">${inner}</div>`;
  }).join("");
  return rows ? `<section class="mj-yw"><h3>Teams to watch <small>${esc(list.label)}</small></h3><div class="mj-ywlist">${rows}</div></section>` : "";
}
function mjSwissWatch(sim, k) {
  if (!sim || !sim.teams || !sim.teams.length) return null;
  const n = +(String(k || "").replace(/\D/g, "") || 0);
  const next = n === 3 ? "Playoffs" : n ? `Stage ${n + 1}` : "the next stage";
  const adv = t => MJ_FINAL.slice(0, 3).reduce((s, r) => s + ((sim.p[t] || {})[r] || 0), 0);
  const rows = [...sim.teams].sort((a, b) => adv(b) - adv(a) || ((T[b] || {}).elo || 0) - ((T[a] || {}).elo || 0))
    .slice(0, 5).map(t => ({ t, p: adv(t) }));
  return rows.length ? { label: `Best odds to reach ${next}`, rows } : null;
}
function mjPoWatch(e, md) {
  const ps = md && md.pf && md.pf.sim && Array.isArray(md.pf.sim.teams) ? md.pf.sim.teams : null;
  if (ps && ps.length) {
    const rows = [...ps].sort((a, b) => (b.win || 0) - (a.win || 0)).slice(0, 5).filter(x => x && x.team).map(x => ({ t: x.team, p: x.win || 0 }));
    return rows.length ? { label: "Best odds to win the Major", rows } : null;
  }
  const es = mjEvSim(e);
  if (!es || !es.teams) return null;
  const rows = Object.entries(es.teams).sort((a, b) => (b[1].win || 0) - (a[1].win || 0)).slice(0, 5).map(([t, x]) => ({ t, p: x.win || 0 }));
  return rows.length ? { label: "Best odds to win the Major", rows } : null;
}
function mjSlotGroup(sl, teams) {
  const adv = sl.k === "adv" || sl.label === "Advances";
  const lab = adv ? "Advance" : sl.label;
  const cells = Array.from({ length: sl.n }, (_, i) => teams[i] || "");
  const body = cells.map(t => t ? `<a class="mj-ypi" href="#t-${esc(teamSlug(t))}" title="${esc(mjFull(t))}" aria-label="${esc(mjFull(t))} team profile">${mjLogo(t, "sm")}</a>` : `<span class="mj-ypi dim">Open</span>`).join("");
  return `<div class="mj-ypg"><span class="mj-ypl">${esc(lab)}</span><div class="mj-ypv mj-logos${adv ? " mj-advance-slots" : ""}">${body}</div></div>`;
}
function mjYours(e, sub) {
  const k = sub === "playoffs" ? "playoffs" : sub;
  const any = Object.keys(mjbGet(e, k)).length;
  const clear = `<button type="button" class="mj-yclear" data-mjreset${any ? "" : " disabled"}>Clear all</button>`;
  const head = `<header class="mj-yh"><h2>Your Pick'Em</h2>${clear}</header>`;
  if (k === "playoffs") {
    const md = MJ.mdl[`${e.slug}|playoffs`];
    if (!md) return `<aside class="mj-yours">${head}<p class="mj-ynote">${mjbPo(e) === undefined ? "Loading the bracket…" : "The quarterfinals appear once Stage 3 has a final standing."}</p></aside>`;
    const line = (label, teams) => `<div class="mj-ypg"><span class="mj-ypl">${esc(label)}</span><div class="mj-ypv${teams.length > 1 ? " mj-logos" : ""}">${teams.length ? teams.map(t => `<span class="mj-ypi"${teams.length > 1 ? ` title="${esc(mjFull(t))}"` : ""}>${mjLogo(t, "sm")}${teams.length > 1 ? "" : `<b>${esc(mjName(t))}</b>`}</span>`).join("") : `<span class="mj-ypi dim">Open</span>`}</div></div>`;
    const wins = R => (R ? R.list.map(x => x.win).filter(Boolean) : []);
    const q = md.rounds.find(R => R.c === "q"), s = md.rounds.find(R => R.c === "s");
    const ps = md.pf && md.pf.sim && Array.isArray(md.pf.sim.teams) ? md.pf.sim.teams.find(t => t.team === md.champ) : null;
    const es = !ps && md.champ ? mjEvSim(e) : null;
    const mine = ps && ps.win != null ? ps.win : es && es.teams && es.teams[md.champ] ? es.teams[md.champ].win : null;
    const outlook = md.champ && mine != null ? `<dl class="mj-ol"><div><dt>Your champion's chance</dt><dd>${mjPct(mine)}</dd></div></dl>` : `<p class="mj-ynote">${md.champ ? "That team's championship chance appears once the playoff simulation is in." : "Pick the bracket through to a champion to see that team's chance."}</p>`;
    return `<aside class="mj-yours">${head}<div class="mj-yp">${line("Champion", md.champ ? [md.champ] : [])}${line("Semifinals", wins(s))}${line("Quarterfinals", wins(q))}</div><section class="mj-yo"><h3>Model outlook <i class="mj-yi" title="The model's championship chance for the team your bracket crowns. Statistics, not advice: do your own research.">i</i></h3>${outlook}</section>${mjWatchCard(mjPoWatch(e, md))}</aside>`;
  }
  const md = MJ.mdl[`${e.slug}|${k}`];
  if (!md || !md.fin) return `<aside class="mj-yours">${head}<p class="mj-ynote">${mjStageFile(e, k) === undefined ? "Loading the stage…" : "Your 3-0, advance and 0-3 picks appear here as you choose winners."}</p></aside>`;
  const set = mjbSet(e, md);
  const slots = [...set.rules.slots].sort((a, b) => (a.k === "adv" ? 1 : 0) - (b.k === "adv" ? 1 : 0) || (a.k === "0-3" || a.k === "03" ? 1 : 0) - (b.k === "0-3" || b.k === "03" ? 1 : 0));
  return `<aside class="mj-yours">${head}<div class="mj-yp">${slots.map(sl => mjSlotGroup(sl, set.picks[sl.k] || [])).join("")}</div><section class="mj-yo"><h3>Model outlook <i class="mj-yi" title="Scored on the model's simulation of this stage. Statistics, not advice: do your own research.">i</i></h3>${mjOutlook(set.sim, set.picks, "swiss")}</section>${mjWatchCard(mjSwissWatch(set.sim, k))}</aside>`;
}
function mjUpcoming(e) {
  // Filter the complete fixture store before limiting; Home's list spans all events.
  const next = Object.values(MATCH).filter(m => m.ev === e.slug && !m.finished && isTeamSlot(m.t1) && isTeamSlot(m.t2) && (pendingNow(m) || (!m.day && e.status !== "finished")))
    .sort((a, b) => ((a.day || "9999") + (a.when || "")).localeCompare((b.day || "9999") + (b.when || ""))).slice(0, 8);
  const bos = [...new Set(next.map(m => [1, 3, 5].includes(m.bo) ? m.bo : 0).filter(Boolean))];
  const tag = bos.length === 1 ? ` — Bo${bos[0]}` : "";
  return `<section class="mj-up"><header class="mj-uh"><h2><i class="mj-slash" aria-hidden="true"></i>Upcoming matches${tag ? `<span>${esc(tag)}</span>` : ""}</h2><a href="#matches.upcoming">Full schedule →</a></header>${next.length ? `<div class="ho-cards mj-ug">${next.map(m => hoFxCard(m, false, MJ_SHOW)).join("")}</div>` : `<p class="empty">No matches coming up.</p>`}</section>`;
}
function viewMajor(rest) {
  const e = mjEvent();
  if (!e) return `<div class="mjpg">${pageHead("Major")}<section class="panel"><p class="empty">No Major in the data yet.</p></section></div>`;
  const [sub0 = "", sub2 = ""] = String(rest || "").split(".");
  const stages = mjStages(e), cur = mjCurrent(stages, e);
  const keys = [...stages.map(s => `stage${s.n}`), "playoffs"];
  let sub = keys.includes(sub0) ? sub0 : (sub0 === "pickem" && keys.includes(sub2) ? sub2 : "");
  if (!sub) sub = keys.includes(cur) ? cur : (keys[0] || "playoffs");
  keys.forEach(k => mjStageFile(e, k, true));
  const st = stages.find(s => `stage${s.n}` === sub) || null;
  const flow = sub === "playoffs" ? (mjbPoView(e) || mjPlayoffs(e)) : (st ? mjStageView(e, st) : `<p class="empty">This stage is not drawn yet.</p>`);
  const crest = (IMG.site && IMG.site.crest) || (IMG.events || {})[e.slug];
  const blurb = sub === "playoffs" ? "Make your playoff predictions" : `Make your Stage ${sub.replace(/\D/g, "")} predictions`;
  const tabs = [...stages.map(s => [`stage${s.n}`, `Stage ${s.n}`]), ["playoffs", "Playoffs"]];
  return `<div class="mj-shell">
    <header class="mj-stagehead">
      <div class="mj-stageid">${crest ? `<img class="mj-stagecrest" src="${crest}" alt="">` : ""}
        <div class="mj-stagetitle"><p class="mj-kicker">${esc(mjKicker(e))}</p><h1>${esc(mjStageWord(sub))}</h1></div><i class="mj-tslash" aria-hidden="true"></i></div>
      <nav class="mj-stabs" aria-label="Stage">${tabs.map(([k, l]) => `<a href="#major.${k}"${k === sub ? ` aria-current="page"` : ""}><span>${l}</span></a>`).join("")}</nav>
    </header>
    <div class="mj-desk">
      <section class="mj-pickcard"><header class="mj-ph"><div><h2>Pick'Em</h2><p>${esc(blurb)}</p></div><p class="mj-pmeta">${esc(mjDeskMeta(e, st, sub))}</p></header><div class="mj-pbody">${flow}</div></section>
      ${mjYours(e, sub)}
    </div>
    ${mjUpcoming(e)}
  </div>`;
}
// the Market link of a Major match: the link navigates; the match page opens on its Market tab (as from the tab)
document.addEventListener("click", e => { const a = e.target.closest && e.target.closest("a.mj-mk[data-mkgo]"); if (a) MKT.next = a.dataset.mkgo; });
// clicks: a round on a phone, a pick, a team's path, the model's sets, clearing
document.addEventListener("click", ev => {
  const t = ev.target.closest && ev.target.closest("[data-mjround],[data-mjpick],[data-mjopen],[data-mjbest],[data-mjclear]");
  if (!t || !/^#major(\.|$)/.test(location.hash)) return;
  const e = mjEvent();
  if (!e) return;
  if (t.dataset.mjround) { MJ.round[t.dataset.mjkey] = +t.dataset.mjround; rerender(); return; }
  if (t.dataset.mjopen) { MJ.open = MJ.open === t.dataset.mjopen ? null : t.dataset.mjopen; rerender(); return; }
  const stages = mjStages(e), cur = mjCurrent(stages, e);
  const want = (location.hash.split(".")[2] || "");
  const swiss = stages.map(s => `stage${s.n}`);
  const stage = swiss.includes(want) ? want : swiss.includes(cur) ? cur : swiss.find(k => !stages.find(s => `stage${s.n}` === k).done) || swiss[0];
  const sim = mjSim(e, stage);
  if (!sim) return;
  const key = `${e.slug}|${stage}`;
  if (t.dataset.mjclear) { mjSetPicks(e, stage, null); delete MJ.best[key]; rerender(); return; }
  if (t.dataset.mjbest) {
    // the build's sets when the file has them (computed on the full simulation), else the page's own search
    const b = sim.best[t.dataset.mjbest];
    const set = b && sim.rules.slots.every(sl => Array.isArray(b[sl.k])) ? Object.fromEntries(sim.rules.slots.map(sl => [sl.k, b[sl.k]])) : t.dataset.mjbest === "coin" ? mjBestCoin(sim) : mjBestExp(sim);
    if (set) { mjSetPicks(e, stage, set); MJ.best[key] = t.dataset.mjbest; rerender(); }
    return;
  }
  const team = t.dataset.mjpick, k = t.dataset.mjslot, picks = mjPicks(e, stage, sim), slot = sim.rules.slots.find(s => s.k === k);
  if (!slot) return;
  if (picks[k].includes(team)) picks[k] = picks[k].filter(x => x !== team);
  else {
    if (picks[k].length >= slot.n) return;   // full: the visitor removes one first
    for (const s of sim.rules.slots) picks[s.k] = picks[s.k].filter(x => x !== team);
    picks[k].push(team);
  }
  delete MJ.best[key];
  mjSetPicks(e, stage, picks); rerender();
});
document.addEventListener("change", ev => {
  if (ev.target && ev.target.id === "mjEv") { MJ.ev = ev.target.value; MJ.open = null; rerender(); }
});
/* ===== end MAJOR ===== */
