/* ---------------- shared match widgets ---------------- */
// The win bar animates only when a new pair or format is chosen on the same page: it glides from where
// it is drawn (mid-animation included: barState reads the computed position before the re-render).
// A new page draws it in place (a .9 s width / left transition re-laid out and repainted the page every
// frame after each click); tab switches, map clicks and other re-renders set it in place too.
let lastBarKey = null, lastBarHash = null;
const BAR_SEL = ".bar .fill, .bar .band, .bar .mk";
function barState(root) {
  return [...root.querySelectorAll(BAR_SEL)].map(el => { const c = getComputedStyle(el); return [el.className, c.left, c.width]; });
}
// A re-render while a loading placeholder shows (another file lands, a format switch) rebuilds it:
// once it has been up for its .3s delay it stays up (no blink), and its pulse carries on in phase
// instead of restarting (UX review #11, interruptible animation)
let skSince = null;
function skKeep(root) {
  const sk = root.querySelectorAll(".ld-sk, .tm-skel");
  if (!sk.length) { skSince = null; return; }
  const now = performance.now();
  if (skSince === null) { skSince = now; return; }
  const t = now - skSince;
  if (t >= 300) for (const el of sk) el.classList.add("sk-now");
  for (const i of root.querySelectorAll(".fx-sk i, .bar-sk, .bar-skn i")) i.style.animationDelay = `-${Math.round(t % 1400)}ms`;
}
function animateBars(root, prev) {
  const hash = location.hash || "#home";
  const key = `${hash}|${PAIR ? PAIR.join("|") : ""}|${desk.bo}`;
  const same = key === lastBarKey, samePage = hash === lastBarHash;
  lastBarKey = key; lastBarHash = hash;
  const els = [...root.querySelectorAll(BAR_SEL)];
  const set = () => els.forEach(el => {
    if (el.classList.contains("fill")) el.style.width = el.dataset.w + "%";
    else if (el.classList.contains("mk")) el.style.left = el.dataset.w + "%";
    else { el.style.left = el.dataset.l + "%"; el.style.width = el.dataset.bw + "%"; }
  });
  if (!same && samePage) {
    if (prev && els.length && prev.length === els.length && prev.every((p, i) => p[0] === els[i].className)) {
      els.forEach((el, i) => {
        el.style.transition = "none";
        if (!el.classList.contains("fill")) el.style.left = prev[i][1];
        if (!el.classList.contains("mk")) el.style.width = prev[i][2];
      });
      void els[0].offsetWidth;   // commit the old positions, then transition to the new ones
      els.forEach(el => { el.style.transition = ""; });
    }
    requestAnimationFrame(() => requestAnimationFrame(set)); return;
  }
  els.forEach(el => { el.style.transition = "none"; });
  set();
  if (els.length) void els[0].offsetWidth;   // commit the final widths before transitions come back
  requestAnimationFrame(() => els.forEach(el => { el.style.transition = ""; }));
}

function playedMaps(m) {
  const a = shortName(m.t1), b = shortName(m.t2);
  return `<div class="maps">${m.maps.map((x, i) => {
    const aWon = x.w === 1;
    const has = x.s1 != null;
    const half = (team, side) => team === 1 ? x.side1[side] : x.side2[side];
    const otv = (team) => (team === 1 ? x.s1 : x.s2) - half(team, "ct") - half(team, "t");
    // the first team's number in white, the second's in gold; the winner is the tile's edge colour
    const score = has ? `<span class="a">${x.s1}</span><i>:</i><span class="b">${x.s2}</span>${x.ot ? `<span class="ot">OT</span>` : ""}`
      : `<span class="${aWon ? "a" : "b"}">${esc(aWon ? a : b)}</span>`;
    const cols = x.ot ? 3 : 2;
    const row = (t, c) => `<span class="dot ${c}"></span><span class="${c}">${half(t, "ct")}</span><span class="${c}">${half(t, "t")}</span>${x.ot ? `<span class="${c}">${otv(t)}</span>` : ""}`;
    return `<button type="button" class="mapcard reveal ${aWon ? "wa" : "wb"}" style="${mapBg(x.map)};animation-delay:${i * 90}ms"${has ? ` aria-expanded="false"` : " disabled"} aria-label="${esc(x.map)}: ${has ? `${esc(m.t1)} ${x.s1}, ${esc(m.t2)} ${x.s2}${x.ot ? ", overtime" : ""}. Show halves` : `won by ${esc(aWon ? m.t1 : m.t2)}`}" title="${has ? "Tap for the halves" : "No round data"}">
      <span class="face">
        <span class="id"><span class="role">Map ${i + 1}</span><span class="nm cond">${esc(x.map)}</span></span>
        <span class="sc cond">${score}</span>
      </span>
      ${has ? `<span class="halves">
        <span class="ht" style="grid-template-columns:.6rem repeat(${cols}, 1.7rem)"><span></span><span class="h">CT</span><span class="h">T</span>${x.ot ? `<span class="h">OT</span>` : ""}${row(1, "a")}${row(2, "b")}</span>
        <span class="ft"${x.first1 ? ` title="${esc(m.t1)} started on ${x.first1 === "ct" ? "CT" : "T"}"` : ""}>${x.first1 ? `<i class="sd"></i>started ${x.first1 === "ct" ? "CT" : "T"}` : ""}${(vod => vod ? `${x.first1 ? " · " : ""}<a href="${esc(vod)}" target="_blank" rel="noopener">VOD</a>` : "")(extHref(x.vod, "vod"))}</span>
      </span>` : ""}
    </button>`;
  }).join("")}</div>`;
}

// Plain-language text for the veto engine's warning codes (predictor.VETO_WARN_TEXT); an unknown
// code is shown as its own words rather than dropped.
function vetoWarnText(code, a, b) {
  const m = /^(.*)_(a|b)$/.exec(code), t = m ? (m[2] === "a" ? a : b) : null;
  const base = m ? m[1] : code;
  if (code === "cold_start_both") return "Neither team has recent tracked map history; picks and bans use field defaults, with little evidence about either team's map preferences.";
  if (base === "cold_start" && t) return `${t} has no recent map history; its picks and bans follow what teams usually do.`;
  if (base === "mask_exhausted" && t) return `${t} has not played any of the maps left at a pick step; the "not played lately" filter was lifted there.`;
  if (code === "pool_default") return "No map pool was given for this series; the usual pool is used.";
  if (code === "pool_size_n") return "The map pool is not seven maps; the veto steps follow the standard rules for this pool size.";
  if (code === "pool_too_large") return "The map pool is too large for exact chances; one simulated veto is shown.";
  const w = String(code).replace(/_/g, " ").trim();
  return w ? w[0].toUpperCase() + w.slice(1) + "." : "";
}
const vPct = v => v < 0.005 ? "0%" : v < 0.01 ? "<1%" : `${Math.round(v * 100)}%`;

// Notes about the single simulated veto: engine warnings for the format, and any pick by a team on a
// map the model otherwise treats as one it avoids (no games on it lately).
function vetoNotes(pred, a, b, bo, V) {
  const D = vdFor(pred, bo), out = [];
  if (D) {
    for (const w of D.warn) { const t = vetoWarnText(w, a, b); if (t) out.push(t); }
    for (const s of V.veto) {
      const side = s.side === "A" ? "a" : s.side === "B" ? "b" : null;
      if (s.verb === "picks" && side && D.masked[side].includes(s.map))
        out.push(`${side === "a" ? a : b} has not played ${s.map} lately and is unlikely to pick it; the chances below show how often that happens.`);
    }
  }
  return out.map(t => `<p class="warn">${esc(t)}</p>`).join("");
}

// Pick and ban chances for each map of the pool, from the veto distribution (every legal veto,
// weighted by how likely it is).
function chances(pred, a, b, bo) {
  if (bo === 5) return `<div class="vch"><h3>Pick and ban chances</h3><p class="small dim">Not available for a best-of-five: only best-of-one and best-of-three vetoes have enough past series to measure. The veto above is a single simulation.</p></div>`;
  const D = vdFor(pred, bo);
  const total = D ? D.rows.reduce((x, r) => x + r.played, 0) : 0;
  if (!D || !D.rows.length || Math.abs(total - bo) > 0.2)
    return `<div class="vch"><h3>Pick and ban chances</h3><p class="small dim">Not available for this matchup.</p></div>`;
  const rows = [...D.rows].sort((x, y) => y.played - x.played || x.map.localeCompare(y.map));
  const seg = (v, cls, lbl) => v > 0.0005 ? `<i class="${cls}" style="width:${(v * 100).toFixed(2)}%" title="${esc(lbl)}"></i>` : "";
  const maskNote = r => bo === 1 ? "" : ["a", "b"].filter(k => D.masked[k].includes(r.map)).map(k =>
    `<span class="vmask ${k === "a" ? "ct" : "t"}" title="${esc(`${k === "a" ? a : b} has no games on ${r.map} in the last 90 days, so it is not expected to pick it`)}">${esc(k === "a" ? a : b)} not expected to pick</span>`).join("");
  const list = rows.map(r => {
    const parts = bo === 1 ? "" : `<span class="ct">${esc(a)} picks ${vPct(r.pa)}</span><span class="t">${esc(b)} picks ${vPct(r.pb)}</span>`;
    const lbl = `${r.map}: played ${vPct(r.played)}; ${a} ban ${vPct(r.ba)}, ${b} ban ${vPct(r.bb)}`;
    return `<li class="vrow" style="${mapBg(r.map)}" aria-label="${esc(lbl)}">
      <span class="vnm cond">${esc(r.map)}</span>
      <span class="vpl"><b class="cond">${vPct(r.played)}</b><span class="small dim">${bo === 1 ? "chance it is the map played" : "chance it is played"}</span></span>
      <span class="vbar" aria-hidden="true">${seg(r.pa, "ct", `${a} pick`)}${seg(r.pb, "t", `${b} pick`)}${seg(r.dec, "dec", "Decider")}</span>
      <span class="vsplit small">${parts}${bo === 1 ? "" : `<span class="dim">decider ${vPct(r.dec)}</span>`}</span>
      <span class="vban small"><span class="dim">Banned</span> <span class="ct">${esc(a)} ${vPct(r.ba)}</span><span class="t">${esc(b)} ${vPct(r.bb)}</span></span>
      ${maskNote(r) ? `<span class="vnotes small">${maskNote(r)}</span>` : ""}
    </li>`;
  }).join("");
  return `<div class="vch"><h3>Pick and ban chances <span class="dim small">${bo === 1 ? "which map ends up played" : "how often each map is picked, left as the decider, or banned"}</span></h3>
    <ul class="vlist">${list}</ul>
    <p class="small dim">A map's played chance is its pick chance plus its decider chance. Picks and bans are inferred from maps played in past series; observed veto decisions are not available.</p></div>`;
}

// One factor row's evidence from the build's fx array (see evidence() in
// viewer/build_viewer.py for the layout). Team A is listed first.
const ROSTER_TXT = ["", "stand-in", "missing IGL", "stand-in for the IGL"];
function factFor(k, x, a, b) {
  const rec = (w, l) => `${w}-${l}`;
  if (k === "base_strength") {
    const g = x[0];
    return { kind: "data", text: g === 0 ? "Even Elo" : `${g > 0 ? a : b} +${Math.abs(g)} Elo${Math.abs(g) > 200 ? " (counted up to 200)" : ""}` };
  }
  if (k === "form_30d") {
    const na = x[1] + x[2], nb = x[4] + x[5];
    if (!na || !nb) return { kind: "nodata", text: `${!na && !nb ? "Neither team has" : (!na ? a : b) + " has"} no series in the last 30 days` };
    return { kind: "data", text: `${rec(x[1], x[2])} vs ${rec(x[4], x[5])} in 30 days; Elo expected ${(x[3] / 10).toFixed(1)} vs ${(x[6] / 10).toFixed(1)} wins` };
  }
  if (k === "form_last5") {
    if (!(x[7] + x[8]) || !(x[9] + x[10])) return { kind: "nodata", text: "Not enough series yet" };
    return { kind: "data", text: `${rec(x[7], x[8])} vs ${rec(x[9], x[10])} in the last 5 series` };
  }
  if (k === "head_to_head") {
    return x[11] + x[12] ? { kind: "data", text: `${rec(x[11], x[12])} in the past year` } : { kind: "nodata", text: "No meetings in the past year" };
  }
  if (k === "map_veto") return { kind: "info", text: "Map edges on the simulated veto; shown below, not counted (no tested effect)" };
  if (k === "map_depth") return { kind: "info", text: `${x[13]} vs ${x[14]} strong maps of ${x[15]}; not counted (no tested effect beyond strength)` };
  if (k === "roster") {
    const ra = Math.floor(x[16] / 4), rb = x[16] % 4;
    if (!ra && !rb) return { kind: "nodata", text: "No stand-ins listed" };
    return { kind: "data", text: [ra && `${a}: ${ROSTER_TXT[ra]}`, rb && `${b}: ${ROSTER_TXT[rb]}`].filter(Boolean).join("; ") };
  }
  return { kind: "data", text: (LABELS[k] || ["", ""])[1] };
}

function factors(pred, a, b) {
  const fs = pred.factors;
  const mx = Math.max(4, ...fs.map(f => Math.abs(f.pp)));
  const rows = fs.map(f => {
    const [nm, sub] = LABELS[f.factor] || [f.factor, ""];
    // ev: the raw facts behind the row (build_viewer.evidence); kind "info" =
    // shown but not counted (no held-out effect), "nodata" = nothing to go on
    const ev = pred.fx ? factFor(f.factor, pred.fx, a, b) : { text: sub, kind: "data" };
    const pp = f.pp, flat = Math.abs(pp) < 0.05, off = flat || ev.kind !== "data";
    const val = ev.kind === "info" ? "info" : ev.kind === "nodata" ? "no data" : flat ? "0.0" : "+" + Math.abs(pp).toFixed(1);
    return `<div class="frow${off ? " off" : ""}" title="${esc(sub)}">
      <span class="fic">${ICON[f.factor] || ICON.overview}</span>
      <div class="fl"><b>${esc(nm)}</b><span class="sub">${esc(ev.text)}</span></div>
      <div class="dv" aria-hidden="true">${off ? "" : `<b class="${pp > 0 ? "pos" : "neg"}" style="width:${(Math.abs(pp) / mx * 50).toFixed(2)}%"></b>`}</div>
      <div class="v ${off ? "" : pp > 0 ? "ct" : "t"}">${val}</div>
    </div>`;
  }).join("");
  const warns = pred.warn.map(w => {
    let t = w;
    for (const [k, [n]] of Object.entries(LABELS)) t = t.split(`'${k}'`).join(n);
    return `<p class="warn">${esc(t)}</p>`;
  }).join("");
  return `<div class="panel"><h2>What moves the number <span class="dim">points added for <span class="ct">${esc(a)}</span> (left) or <span class="t">${esc(b)}</span> (right)</span></h2>${rows}${formEvidence(pred, a, b)}${warns}</div>`;
}

function lineup(team, side, e, rs) {
  const L = lineupOf(team, e), joined = rsJoined(rs);
  // the whole card opens the player's HLTV page when there is one
  const card = (p, inner) => pkey(p.id) ? `<a class="player" ${pext(p.id)} title="${esc(p.id)} on HLTV">${inner}</a>` : `<div class="player">${inner}</div>`;
  const foot = [...L.coach.map(c => `<span>${flag(c.flag)} Coach <b>${esc(c.id)}</b></span>`),
    ...(L.subs.length ? [`<span>Bench: ${L.subs.map(s => `<b>${plink(s.id)}</b>`).join(", ")}</span>`] : []), ...rsCore(rs)];
  return `<div class="panel"><h2>${tlink(team)}</h2>
    ${L.players.length ? `<div class="lineup ${side}">${L.players.map(p => card(p, `<span class="pl-top">${flag(p.flag)}<span class="nick cond">${esc(p.id)}</span>${p.igl ? `<span class="chip plain" title="In-game leader">IGL</span>` : ""}${p.standin ? `<span class="chip miss" title="Not on the team's listed active roster">Stand-in</span>` : ""}${joined[String(p.id).toLowerCase()] ? `<span class="chip new" title="Joined ${esc(fmtDate(joined[String(p.id).toLowerCase()]))}">New</span>` : ""}</span>
      <span class="real">${esc(p.name || " ")}</span>
    `)).join("")}</div>` : `<p class="empty">Lineup not announced yet.</p>`}
    ${foot.length ? `<div class="lu-foot">${foot.join("")}</div>` : ""}
  </div>`;
}

function poolCompare(a, b, pool) {
  const ma = T[a]?.maps || {}, mb = T[b]?.maps || {};
  const cell = (m, side) => {
    const t = side === "l" ? a : b, v0 = (side === "l" ? ma : mb)[m], v = v0 && v0[1] ? v0 : null, few = v && v[1] < MAP_MIN, w = v && !few ? v[0] * 100 : 0;
    return `<div class="half ${side}${few ? " few" : ""}" title="${esc(mapTip(t, m, v, mapLog(t, mapDay(null)), "last 90 days"))}"><span>${mapSlot(v)}</span><span class="trk"><b style="width:${w.toFixed(1)}%"></b></span></div>`;
  };
  return `<div class="panel"><h2>Map pool <span class="dim">maps · win rate, 90 days</span></h2>${mapCoverage(null, a, b, "last 90 days")}
    <div class="fly">${pool.map(m => `<div class="fr">${cell(m, "l")}<span class="mn cond">${esc(m)}</span>${cell(m, "r")}</div>`).join("")}</div></div>`;
}

function h2hList(a, b) {
  const got = h2hOf(a, b);
  if (got === undefined) return `<div class="panel h2h-p"><h2>Head-to-head</h2>${linesSk("Loading the meetings…")}</div>`;
  const list = (got || []).slice(0, 30);
  const aw = list.filter(x => x.winner === a).length, bw = list.length - aw;
  if (!list.length) return `<div class="panel h2h-p"><h2>Head-to-head</h2><p class="empty">These two have not met in the data.</p></div>`;
  // every row reads left = ${a}, right = ${b}: the winner bright, the loser dimmed, the score between them
  const row = x => {
    const wa = x.winner === a;
    // the series score from ${a}'s side; with no score on record, 1:0 to the winner
    const sc = x.score ? (x.a === a ? x.score : x.score.split("-").reverse().join("-")).split("-") : wa ? ["1", "0"] : ["0", "1"];
    const side = (t, won, r) => `<span class="h2-t ${r ? "r" : ""} ${won ? "won" : "lost"}">${r ? `${logo(t, "sm")}<b>${esc(shortName(t))}</b>` : `<b>${esc(shortName(t))}</b>${logo(t, "sm")}`}</span>`;
    return `<div class="h2-r"><span class="h2-d"><b>${esc(fmtDate(x.date))}</b><small title="${esc(x.event)}">${esc(shortEv(x.event))}</small></span>
      ${side(a, wa, false)}<span class="h2-s"><i class="${wa ? "w" : ""}">${esc(sc[0])}</i><em>:</em><i class="${wa ? "" : "w"}">${esc(sc[1])}</i></span>${side(b, !wa, true)}</div>`;
  };
  return `<div class="panel h2h-p"><div class="h2-hd"><h2>Head-to-head <span class="dim">last ${plural(list.length, "meeting")}</span></h2>
      <div class="ho-pg h2-pg" role="group" aria-label="Page through the meetings" hidden><span class="evl-n" id="h2Cnt"></span><button type="button" data-h2pg="-1" aria-label="Newer meetings">${HI.prev}</button><button type="button" data-h2pg="1" aria-label="Older meetings">${HI.next}</button></div>
      <div class="h2-sum"><span class="ct">${logo(a, "sm")}<b>${aw}</b></span><span class="h2-bar"><i style="width:${(aw / list.length * 100).toFixed(1)}%"></i></span><span class="t"><b>${bw}</b>${logo(b, "sm")}</span></div></div>
    <div class="h2-list">${list.map(row).join("")}</div></div>`;
}


// a map card opens and closes (inside a link the click is the link's)
on("click", "button.mapcard", (e, mc) => {
  if (e.target.closest("a")) return;
  mc.setAttribute("aria-expanded", mc.getAttribute("aria-expanded") === "true" ? "false" : "true"); return true;
});
