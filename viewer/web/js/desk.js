/* ---------------- the matchup desk ---------------- */
const desk = { a: null, b: null, feat: null, bo: 3, tab: "overview", spot: null, key: "", next: "a", q: "" };
const bigPct = v => { const [i, d] = String(v).split("."); return `${i}<small>.${d}%</small>`; };

function tape(pred, a, b, bo = 3) {
  SPOT_ARGS = [pred, a, b, bo];
  const win90 = pred.mr ? "90 days before this series" : "last 90 days";
  const V = vetoFor(pred, bo);
  if (!V) return "";
  const steps = V.veto;
  if (!desk.spot || !steps.some(s => s.map === desk.spot)) desk.spot = V.maps[0];
  return `<div class="tape" style="--n:${steps.length}" role="group" aria-label="Veto, in order">${steps.map((s, i) => {
    const who = s.side === "A" ? a : s.side === "B" ? b : null;
    const cls = s.verb === "bans" ? "ban" : s.verb === "picks" ? "pick" : "dec";
    const verb = s.verb === "decider" ? "Decider" : s.verb === "bans" ? "Ban" : "Pick";
    const role = s.verb === "decider" ? "Decider" : `${who} ${verb.toLowerCase()}`;
    const stat = (t, c) => {
      const v = mapShown(pred, t, s.map), few = v && v[1] < MAP_MIN;
      return `<span class="${c}${v ? "" : " na"}${few ? " few" : ""}" title="${esc(mapTip(t, s.map, v, mapLog(t, mapDay(pred)), win90))}">${logo(t, "xs")}<span>${v ? `${Math.round(v[0] * 100)}%` : "N/A"}</span></span>`;
    };
    return `<button type="button" class="tm ${cls} ${s.side === "A" ? "sa" : s.side === "B" ? "sb" : ""}" data-spot="${esc(s.map)}" aria-pressed="${s.map === desk.spot}" style="${mapBg(s.map)}" title="${esc(role)}">
      <span class="tn">${i + 1}</span><span class="tchip"><i>${verb}</i>${s.verb === "decider" ? "" : `<em>${esc(shortName(who))}</em>`}</span>
      <span class="tnm cond">${esc(s.map)}</span>
      <span class="tst">${stat(a, "ct")}${stat(b, "t")}</span></button>`;
  }).join("")}</div>`;
}

const MAP_BARE = 2;   // fewer maps than this on a map in 90 days (every event) = barely played: no hypothetical chance
function spotlight(pred, a, b, bo = 3) {
  const V = vetoFor(pred, bo);
  if (!V) return "";
  const n = V.maps.length;
  const m = desk.spot, i = V.veto.findIndex(s => s.map === m), s = V.veto[i];
  const who = s.side === "A" ? a : s.side === "B" ? b : null;
  const k = V.maps.indexOf(m);
  // A selected slot is conditional on the map being reached. A banned map is a hypothetical
  // forced-play estimate for this format only, and needs evidence from both teams before display.
  const pm = k >= 0 ? V.map_p[k] : ((pred.pool_by_format || {})[String(bo)] || {})[m];
  const evidence = [[a, "a"], [b, "b"]].map(([team, side]) => {
    const v = mapRec(pred, team, m), e = pred.map_evidence && pred.map_evidence[side] && pred.map_evidence[side][m];
    const shown = mapShown(pred, team, m);
    return { team, count: e ? e[0] : v ? v[1] : 0, shown: shown ? shown[1] : 0, opportunities: e ? e[1] : null, avoided: !!(e && e[2]) };
  });
  // a banned map's hypothetical chance is held back only when a team has barely played it at all (every event, 90
  // days; owner 2026-12-01), not when its maps simply come from lower-tier events
  const withheld = k < 0 && evidence.some(e => e.shown < MAP_BARE);
  // the notes speak of the maps the cards show (every event), so they never contradict them
  const sampleNotes = withheld ? [] : evidence.filter(e => e.shown < MAP_BARE).map(e => {
    const name = shortName(e.team);
    return !e.shown ? `${name} has no ${m} maps in the last 90 days.`
      : `${name} has only ${plural(e.shown, "map")} on ${m} in the last 90 days.`;
  });
  const nth = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh"][n - 1] || `number ${n}`;
  const pair = !withheld && Number.isFinite(pm) ? displayPercent([pm, 1 - pm]) : null;
  const chance = pair
    ? `<div class="si-chance">
      <div class="nums"><span class="cond ct">${pair[0]}%</span><span class="cond t">${pair[1]}%</span></div>
      <div class="odds" role="img" aria-label="${esc(`${a} ${pair[0]}%, ${b} ${pair[1]}% on ${m}`)}"><b style="width:${(pm * 100).toFixed(2)}%"></b></div>
      <p class="small dim">${k >= 0 ? "Model estimate if this map is reached." : "Hypothetical model estimate if this banned map were played."} Historical win rates are shown below.</p></div>`
    : withheld ? `<div class="si-none">${HI.veto}<span><b>Barely played</b><br>This map is banned in the simulated veto, and ${esc(evidence.filter(e => e.shown < MAP_BARE).map(e => shortName(e.team)).join(" and "))} barely played it in the last 90 days (under ${MAP_BARE} maps), so there is no hypothetical win chance.</span></div>`
    : `<div class="si-none">${HI.veto}<span>No estimate for this map and format in this call's data yet.</span></div>`;
  // one card per team: its win rate on this map over the 90 days before the series, how many maps that is, the record
  const when = pred.mr ? "90 days before this series" : "last 90 days";
  const card = (t, cls) => {
    const v = mapShown(pred, t, m), n = v ? v[1] : 0, few = !v || n < MAP_MIN, lg = mapLog(t, mapDay(pred));
    const w = v ? Math.round(v[0] * n) : 0, evs = (lg.events || {})[m] || [];
    const cnt = !n ? "No maps in the 90 days" : `${plural(n, "map")} · won ${w}, lost ${n - w}`;
    return `<div class="si-t ${cls}${few ? " few" : ""}"><div class="st"><div class="n">${logo(t, "sm")}<b>${esc(shortName(t))}</b></div>
      <div class="pct">${n ? `${Math.round(v[0] * 100)}<small>%</small>` : "N/A"}</div>
      <div class="bar" aria-hidden="true">${n ? `<b style="width:${(v[0] * 100).toFixed(1)}%"></b>` : ""}<i></i></div>
      <div class="cnt">${esc(cnt)}</div></div>
      <div class="ev"><h4>Tournaments</h4>${evs.length ? `<ul>${evs.map(([e, w, nn]) => `<li><span>${esc(e)}</span><b>Won ${w}/${nn}</b></li>`).join("")}</ul>` : `<p>None in the ${esc(when)}</p>`}</div></div>`;
  };
  const poss = t => /s$/i.test(t) ? `${t}'` : `${t}'s`;
  const caption = s.verb === "decider" ? "Decider" : `${poss(who)} ${s.verb === "picks" ? "pick" : "ban"}`;
  const nxt = V.veto[(i + 1) % V.veto.length].map;
  const chip = s.verb === "decider" ? ["si-dec", "DECIDER"] : s.verb === "picks" ? ["si-pick", "PICK"] : ["si-ban", "BAN"];
  return `<div class="spot">
    <div class="img" style="${mapBg(m)}"><span class="sname"><b class="cond">${esc(m)}</b><small>${esc(caption)}</small></span>
      ${V.veto.length > 1 ? `<button type="button" class="snext" data-spot="${esc(nxt)}" aria-label="${esc(`Next map in the veto: ${nxt}`)}" title="${esc(`Next: ${nxt}`)}">${ICON.next}</button>` : ""}</div>
    <div class="info">
      <header class="si-h"><span class="si-step">Step ${i + 1} of ${V.veto.length}</span><span class="si-chip ${chip[0]}">${chip[1]}</span>${who ? `<span class="si-who">${logo(who, "sm")}${esc(shortName(who))}</span>` : ""}<h2 class="si-title">Map win chance</h2></header>
      <div class="si-read">${chance}
        ${sampleNotes.length ? `<p class="warn">${sampleNotes.map(esc).join(" ")} Practice and scrims are not recorded here.</p>` : ""}
        <p class="small dim">Historical record · every map played · 90 days before ${esc(mapDay(pred))}</p>
      </div>
      <div class="si-teams">${card(a, "a")}${card(b, "b")}</div>
      ${mapCoverage(pred, a, b, when)}
    </div>
  </div>`;
}

// The predicted score always agrees with the predicted winner: the picked team's most
// likely winning score. (The single most likely exact score overall can belong to the
// other team in a close match, e.g. pick FURIA at 50.10% while MOUZ 2-1 is the biggest tile.)
function predictedIdx(set, p) {
  const pickA = p >= .5;
  let best = -1;
  set.forEach((x, i) => { if (winOf(x) === pickA && (best < 0 || x.p > set[best].p)) best = i; });
  return best;
}

function vetoBody(pred, a, b, bo) {
  const V = vetoFor(pred, bo);
  if (!V) return `<p class="empty">This tournament's map pool has fewer than five maps, so there is no best-of-five veto to simulate. Every map gets the same win chance.</p>`;
  const pool = [...new Set(V.veto.map(s => s.map))];
  return `${vetoNotes(pred, a, b, bo, V)}${tape(pred, a, b, bo)}${spotlight(pred, a, b, bo)}`;
}


// a veto tape tile or the spotlight's next arrow: swap only the spotlight and the pressed tile (re-rendering the whole
// page reloaded every image and replayed the entrance animations, a visible flicker)
on("click", "[data-spot]", (e, sp) => {
  const step = sp.classList.contains("snext");
  desk.spot = sp.dataset.spot;
  const cur = $(".spot");
  if (cur && SPOT_ARGS) {
    document.querySelectorAll(".tape .tm").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.spot === desk.spot)));
    const tmp = document.createElement("div");
    tmp.innerHTML = spotlight(...SPOT_ARGS).trim();
    cur.replaceWith(tmp.firstElementChild);
  } else rerender();
  if (step) { const nb = $(".snext"); if (nb) nb.focus({ preventScroll: true }); } // keep stepping with the keyboard
  return true;
});
