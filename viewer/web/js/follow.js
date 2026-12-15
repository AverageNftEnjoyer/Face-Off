/* ---------------- followed tournaments ----------------
   A star on a tournament keeps its next matches in "Coming up" even when
   others are sooner. Kept in this browser only (localStorage when allowed). */
const FAVS = (() => {
  try {
    const v = JSON.parse(localStorage.getItem("faceoff.favs") || "[]");
    return new Set(Array.isArray(v) ? v.filter(x => typeof x === "string") : []);
  } catch (_) { return new Set(); }
})();
function saveFavs() { try { localStorage.setItem("faceoff.favs", JSON.stringify([...FAVS])); } catch (_) { /* not kept */ } }
function favBtn(e, withLabel = false) {
  const on = FAVS.has(e.slug), tip = on ? `Stop following ${e.name}` : `Follow ${e.name}: its matches stay in Coming up`;
  return `<button type="button" class="fav${on ? " on" : ""}${withLabel ? " lab" : ""}" data-fav="${esc(e.slug)}" aria-pressed="${on}" title="${esc(tip)}" aria-label="${esc(tip)}">${STAR}${withLabel ? `<span>${on ? "Following" : "Follow"}</span>` : ""}</button>`;
}
// a team slot that is not a real team yet ("TBD", a private-club placeholder)
// A filled bracket slot. The build already writes an empty slot as null, so the data decides: a team
// listed as an event participant, or with results, is always a team, whatever its name (PRIVATE is a
// real team at 1win Private Club). The word list only catches a stray literal placeholder.
const REAL_TEAMS = new Set([...Object.keys(T), ...EV.flatMap(e => e.participants.map(p => p.team))]);
const isTeamSlot = n => !!n && (REAL_TEAMS.has(n) || !/^(tbd|tba|private|to be determined|bye)$/i.test(String(n).trim()));

function homeLists() {
  const top = NAMES.filter(n => T[n].rank).slice(0, 10);
  const keyOf = m => (m.day || "") + (m.when || "");
  const soon = Object.values(MATCH).filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2) && !m.finished && m.day && m.day >= daysBefore(DATA.as_of, 1))
    .sort((x, y) => keyOf(x).localeCompare(keyOf(y)));
  // by default: what is on in the next two days (the three soonest when it is quiet);
  // a followed tournament adds its next two matches however far off they are
  const nowIso = new Date().toLocaleDateString("en-CA"), ref = nowIso > DATA.as_of ? nowIso : DATA.as_of;
  const inWindow = soon.filter(m => dayDiff(ref, localDay(m.when) || m.day) <= 2);
  const picked = new Set(inWindow.length ? inWindow.slice(0, 8) : soon.slice(0, 3));
  // followed tournaments first: every coming match of theirs in time order, then the rest in time order
  const fav = soon.filter(m => FAVS.has(m.ev)).slice(0, 16);
  const next = [...fav, ...soon.filter(m => picked.has(m) && !FAVS.has(m.ev))].slice(0, Math.max(10, fav.length));
  // latest finished series the model called, each with whether its pre-match pick won
  const done = Object.values(MATCH).filter(m => m.t1 && m.t2 && m.finished && m.day && m.w1 !== m.w2 && m.pred)
    .sort((x, y) => keyOf(y).localeCompare(keyOf(x))).slice(0, 14);   // as many as fit are shown (hoFitRes)
  const doneRow = m => {
    const w = winnerOf(m), p = m.pred ? decode(m.pred).p : null, fav = p == null ? null : p >= .5 ? m.t1 : m.t2;
    return `<a class="nextm" href="#m-${m.id}">
      <span class="small dim">${esc(EV_BY[m.ev].name)}, ${fmtDay(m.day)}</span>
      <span class="tt"><span${w === m.t1 ? "" : ' class="lost"'}>${logo(m.t1, "sm")}<em>${esc(m.t1)}</em></span><b class="rsc cond">${m.w1}<i class="dim">:</i>${m.w2}</b><span${w === m.t2 ? "" : ' class="lost"'}><em>${esc(m.t2)}</em>${logo(m.t2, "sm")}</span></span>
      ${fav ? verdict(fav === w, Math.max(p, 1 - p)) : ""}</a>`;
  };
  // a coming match as one fixture: when and where on the left, the two teams on a split
  // line (each half in its team's colour, the favoured half drawn full strength)
  const upcoming = m => {
    const e = EV_BY[m.ev], d = localDay(m.when) || m.day, bo = [1, 3, 5].includes(m.bo) ? m.bo : 3;
    const pred = m.pred ? decode(m.pred) : null;
    let line = `<span class="fx-line none"></span>`, nums = "";
    if (pred) {
      const p = pFor(pred, bo).p, [sa, sb] = displayPercent([p, 1 - p], 0), [c1, c2] = pairColors(m.t1, m.t2);
      const set = scoreSet(pred, bo), top = set[predictedIdx(set, p)];
      const sc = bo === 1 ? "" : scoreFrom(top, p >= .5).replace("-", "\u2013");
      line = `<span class="fx-line" style="--c1:${c1};--c2:${c2};--p:${(p * 100).toFixed(1)}%"><i${p >= .5 ? ' class="lead"' : ""}></i><i${p < .5 ? ' class="lead"' : ""}></i></span>`;
      nums = `<span class="fx-nums"><span${p >= .5 ? ' class="lead"' : ""}>${sa}%</span><span class="fx-sc">${sc ? `Projected ${sc}` : ""}</span><span${p < .5 ? ' class="lead"' : ""}>${sb}%</span></span>`;
    }
    return `<div class="fx">
      <div class="fx-meta"><span class="fx-when">${esc(dayWord(d))}${m.when ? ` <b>${esc(clock(m.when))}</b> <span class="dim">${esc(tz(m.when))}</span>` : ""}</span>
        <span class="fx-ev"><span>${esc(shortEv(e.name))}${m.bo !== 3 ? `, Bo${m.bo}` : ""}</span></span></div>
      <a class="fx-main" href="#m-${m.id}">
        <span class="fx-names"><span class="fx-t">${logo(m.t1, "sm")}<em>${esc(m.t1)}</em></span><span class="fx-t r"><em>${esc(m.t2)}</em>${logo(m.t2, "sm")}</span></span>
        ${line}${nums}</a>
      ${favBtn(e)}
    </div>`;
  };
  return { top, next, done, doneRow, upcoming };
}
// the home page opens on a live match or one starting by tomorrow; failing that, on this example matchup (Team 1, Team 2)
const HOME_PAIR = ["Team Falcons", "Team Spirit"];
// Home's example matchups for when no match is coming up (build_viewer.showcase_pairs: famous teams with
// a long head-to-head, five at most); each call is inline, so Home opens with no fetch
const SHOWCASE = (DATA.showcase || []).filter(([a, b]) => T[a] && T[b] && DATA.pairs[`${a}|${b}`]);
const showIdx = () => SHOWCASE.findIndex(([a, b]) => a === desk.a && b === desk.b);
function showPair(i) { [desk.a, desk.b] = SHOWCASE[i]; desk.feat = null; }
// show a scheduled match on the desk, in its real format (the format buttons stay free to change)
function loadMatch(m) { desk.a = m.t1; desk.b = m.t2; desk.feat = m.id; desk.bo = [1, 3, 5].includes(m.bo) ? m.bo : 3; desk.spot = null; }
function homeMatchup() {
  const now = Date.now();
  const all = Object.values(MATCH).filter(m => m.t1 && m.t2 && m.pred && T[m.t1] && T[m.t2]);
  const live = all.find(recentLive);
  if (live) { loadMatch(live); return; }
  // the next scheduled match, however far off (the Up next card's match), so Home never opens on an example
  // while a real one is coming; a start more than 3 hours gone with no result is one the data has not caught up on
  const soon = all.filter(m => !m.finished && m.day && m.day >= daysBefore(DATA.as_of, 1)
      && !(m.when && Date.parse(m.when) < now - 3 * 36e5))
    .sort((x, y) => ((x.day || "") + (x.when || "")).localeCompare((y.day || "") + (y.when || "")))[0];
  if (soon) { loadMatch(soon); return; }
  // nothing live or scheduled (between tournaments): the last series the model called, with its final score
  const last = all.filter(m => m.finished && m.day)
    .sort((x, y) => ((y.day || "") + (y.when || "")).localeCompare((x.day || "") + (x.when || "")))[0];
  if (last) { loadMatch(last); return; }
  // no finished series either: the first of Home's example matchups (DATA.showcase, calls inline, so no fetch)
  if (SHOWCASE.length) { showPair(0); return; }
  const ok = n => CMP_NAMES.includes(n);
  let [a, b] = HOME_PAIR;
  if (!ok(a) && !ok(b)) {
    // neither example team is in the data: the next scheduled match, else the top two
    const f = featuredMatch();
    if (f) { loadMatch(f); return; }
    desk.a = CMP_NAMES[0]; desk.b = CMP_NAMES[1]; desk.feat = null; return;
  }
  if (!ok(a)) a = CMP_NAMES.find(n => n !== b);
  if (!ok(b)) b = CMP_NAMES.find(n => n !== a);
  // when the two have a meeting scheduled (Team 1 listed first), open on it with its event and date
  const keyOf = m => (m.day || "") + (m.when || "");
  const sched = Object.values(MATCH).filter(m => m.t1 === a && m.t2 === b && m.pred && !m.finished && m.day && m.day >= daysBefore(DATA.as_of, 1))
    .sort((x, y) => keyOf(x).localeCompare(keyOf(y)))[0];
  if (sched) { loadMatch(sched); return; }
  desk.a = a; desk.b = b; desk.feat = null;
}

// the star: follow or unfollow a tournament
on("click", "[data-fav]", (e, fav) => {
  const slug = fav.dataset.fav;
  if (FAVS.has(slug)) FAVS.delete(slug); else FAVS.add(slug);
  saveFavs(); rerender(); return true;
});
