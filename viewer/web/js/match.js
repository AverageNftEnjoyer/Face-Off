function viewMatch(id) {
  const m = MATCH[id];
  if (!m || !m.t1 || !m.t2) return `<p>That match isn't in this snapshot. <a class="btn" href="#events">Tournaments</a></p>`;
  const e = EV_BY[m.ev];
  const a = m.t1, b = m.t2, pred = decode(m.pred), bo = [1, 3, 5].includes(m.bo) ? m.bo : 3;
  PAIR = [a, b];
  const key = `m:${id}`;
  if (desk.key !== key) { desk.key = key; desk.spot = null; desk.tab = MKT.next === id ? "market" : "overview"; MKT.next = null; }
  // in a bracket: where the winner goes next and who (or which match) waits there
  const st = m.finished ? null : nextStep(m);
  const path = st ? `<p class="ho-uns ho-next">Winner plays next: <a href="#m-${st.m.id}">${esc(st.m.stage)}</a> vs ${st.opp}</p>` : "";
  const keyOf = x => (x.day || "") + (x.when || "");
  const evMs = e.matches.map(x => MATCH[x.id] || Object.assign({}, x, { ev: e.slug })).filter(x => isTeamSlot(x.t1) && isTeamSlot(x.t2) && x.day).sort((x, y) => keyOf(x).localeCompare(keyOf(y)));
  const up = evMs.filter(x => !x.finished && x.day >= daysBefore(DATA.as_of, 1));
  const done = evMs.filter(x => x.finished && x.w1 !== x.w2).reverse().slice(0, 14);
  const navList = evMs.filter(x => x.pred), j = navList.findIndex(x => x.id === id);
  const ended = m.finished && m.maps.length > 0, recap = ended && pred ? recapPanel(m, pred) : "";
  const o = { ev: e, evName: shortEv(e.name), centre: m.finished || isLive(m) ? centreFor(m) : "", verdict: verdictFor(m, pred), live: isLive(m), rf: m.rf, rs: m.rs, notes: matchNotes(m, e, pred, bo, !!recap, true),
    recap, played: m.maps.length ? playedMaps(m) : "", nav: { prev: j > 0 ? navList[j - 1] : null, next: j >= 0 ? navList[j + 1] || null : null },
    mk: mktEntry(m) ? { m, pred, bo, ent: mktEntry(m) } : null, vm: m };
  const field = evTeamsList(e).filter(t => T[t] && T[t].rank).sort((x, y) => T[x].rank - T[y].rank);
  // the breadcrumb rides at the right of the title row, so the page lines up with Home exactly
  return `${pageHead(`${shortName(a)} vs ${shortName(b)}`, `<nav class="crumb" aria-label="Breadcrumb"><a href="#events">Tournaments</a><span>/</span><a href="#e-${e.slug}">${esc(e.name)}</a><span>/</span><span>${esc(m.stage)}</span></nav>`)}
  <div class="ho ho-m">
    ${ended ? hoMapsPlayed(m) : hoComingOrPlayed(up, evMs.filter(x => x.finished && x.w1 !== x.w2).reverse(), e, `#e-${e.slug}.matches`)}${hoEvCard(e, m, path)}
    ${hoCourt(pred, a, b, o, bo)}${hoStand(field.length ? field : [a, b].filter(t => T[t] && T[t].rank))}
    ${hoTabs(bo, true, ended ? "hide" : !!o.played, m)}
    <div class="ho-body" id="hoBody" role="tabpanel" aria-labelledby="hoTab-${desk.tab}">${hoBody(pred, a, b, o, bo)}</div>
    ${hoResults(done, "No finished series at this tournament yet.", `#e-${e.slug}.matches`)}
  </div>`;
}
function countdown(when) {
  if (!when) return "";
  const ms = new Date(when) - Date.now();
  if (ms <= 0) return "Start time passed, no result yet";
  const h = Math.floor(ms / 36e5), d = Math.floor(h / 24);
  return d >= 1 ? `Starts in ${d} day${d > 1 ? "s" : ""}` : `Starts in ${h} hour${h === 1 ? "" : "s"}`;
}

