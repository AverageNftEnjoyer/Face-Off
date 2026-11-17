/* ---------------- tournament sections: matches by day, brackets, standings, map stats ---------------- */
function evDays(e) {
  const days = [...new Set(e.matches.map(m => m.day).filter(Boolean))].sort();
  if (!days.length) return evEmpty(TZI.cal, "Schedule", "No schedule published yet.");
  let d = dayPick[e.slug];
  if (!d || !days.includes(d)) {
    const live = e.matches.find(isLive);
    d = live ? live.day : e.status === "finished" ? days[days.length - 1] : (days.find(x => x >= DATA.as_of) || days[0]);
  }
  dayPick[e.slug] = d;
  const list = e.matches.filter(m => m.day === d).sort((x, y) => (x.when || "").localeCompare(y.when || ""));
  const firstTz = e.matches.find(m => m.when);
  const tabs = `<div class="ev-days" role="group" aria-label="Match day">${days.map(x => {
    const k = e.matches.filter(m => m.day === x).length;
    return `<button type="button" data-day="${x}" data-ev="${e.slug}" aria-pressed="${x === d}"><b>${wday(x)} ${fmtDay(x)}</b><span>${k} match${k === 1 ? "" : "es"}</span></button>`;
  }).join("")}</div>`;
  return `<div class="evt">${evSec(TZI.cal, "Schedule", firstTz ? `Times in ${esc(tz(firstTz.when))}` : "",
    `${tabs}<div class="ev-ml">${list.map(evSchedRow).join("")}</div>${list.some(m => !m.t1 || !m.t2) ? `<p class="ev-note">Open slots are filled by earlier results.</p>` : ""}`)}</div>`;
}
// one bracket match: both teams, the score or the model's pre-match chances, the day
// One bracket match, one card: the two teams (the score once played), then one plain line with the
// model's pre-match pick and its chance, and how that went (or when it is played)
function bracketMatch(m) {
  const w = winnerOf(m), live = isLive(m), played = m.finished || live, bo = boOf(m);
  const p = m.t1 && m.t2 && m.pred ? pFor(decode(m.pred), bo).p : null;
  const pick = p == null ? null : p >= .5 ? m.t1 : m.t2, pct = p == null ? null : displayPercent([p, 1 - p])[p >= .5 ? 0 : 1];
  const row = (t, sc, i) => {
    // an open slot names the match that fills it (its favourite first), never a new number
    const src = !t ? slotSource(m, i) : null;
    const nm = src ? `<span class="nm" title="${esc(src.title)}">${src.html}</span>` : `<span class="nm"${t ? ` title="${esc(t)}"` : ""}>${esc(t ? shortName(t) : "To be decided")}</span>`;
    return `<div class="bt ${!t ? "tbd" : w ? (t === w ? "won" : "lost") : ""}">${t ? logo(t, "sm") : ""}${nm}${played ? `<b class="sc">${sc}</b>` : ""}</div>`;
  };
  const day = localDay(m.when) || m.day;
  const when = day ? `${wday(day)} ${fmtDay(day)}${m.when ? `, ${clock(m.when)}` : ""}` : "";
  const call = m.finished ? callOf(m) : null;
  const model = pick ? `<span class="bmod">${call ? verdict(call.hit, call.fp) : ""}<span>Model <b>${esc(shortName(pick))}</b></span><em>${Math.round(p >= .5 ? p * 100 : 100 - p * 100)}%</em></span>` : "";
  const side = live ? `<span class="ev-live">Live</span>` : !m.finished && when ? `<span>${esc(when)}</span>` : "";
  const foot = model || side ? `<div class="when">${model}${side}</div>` : "";
  const tip = pick ? `Model's pre-match pick: ${pick} at ${pct}%${call ? ` (${call.label.toLowerCase()})` : ""}` : "";
  const cls = `bm${!m.t1 && !m.t2 ? " open" : ""}`;
  const inner = `${row(m.t1, m.w1, 0)}${row(m.t2, m.w2, 1)}${foot}`;
  return m.t1 && m.t2 ? `<a class="${cls}" href="#m-${m.id}" title="${esc(tip)}">${inner}</a>` : `<div class="${cls}">${inner}</div>`;
}
function evBrackets(e) {
  const blocks = bracketBlocks(playoffCols(e));
  if (!blocks.length) return evEmpty(TZI.bracket, "Bracket", "No bracket published yet.");
  const br = blocks.map(([fam, cs]) => evSec(TZI.bracket, esc(fam),
    cs.some(c => c.list.some(m => !m.finished && !isLive(m) && m.t1 && m.t2 && m.pred)) ? "Percentages are the model's pre-match chances" : "",
    bracketHtml(cs, bracketMatch))).join("");
  return `<div class="evt ev-br">${br}</div>`;
}
// Map stats: the pool down the left, every team's record on the chosen map at this tournament on the right
function evPoolPanel(e) {
  if (!(e.pool || []).length) return evEmpty(ICON.pools, "Map pool", "No map pool published yet.");
  let mp = evMap[e.slug];
  if (!mp || !e.pool.includes(mp)) mp = evMap[e.slug] = [...e.pool].sort((x, y) => mapPlays(e, y) - mapPlays(e, x))[0];
  const tiles = e.pool.map(m => {
    const k = mapPlays(e, m);
    return `<button type="button" class="ev-mp" data-evmap="${esc(m)}" data-ev="${e.slug}" aria-pressed="${m === mp}" style="${mapBg(m)}"><b>${esc(m)}</b><small>${k ? `played ${k}×` : "not played yet"}</small></button>`;
  }).join("");
  const { rows, maps, days } = mapStandings(e, mp);
  const tbl = rows.length ? `<div class="ev-scroll"><table class="tm-mt ev-mtb"><thead><tr><th>#</th><th>Team</th><th class="n">Maps</th><th class="n">Won-lost</th><th class="n">Win rate</th><th class="n">Rounds</th><th class="n">Round diff</th></tr></thead>
      <tbody>${rows.map((r, i) => {
        const n = r.w + r.l, wr = r.w / n * 100, rd = r.rf - r.ra;
        return `<tr><td class="dim">${i + 1}</td><td>${evName(r.team, "nm", true)}</td><td class="n">${n}</td><td class="n">${r.w}-${r.l}</td>
          <td class="n"><span class="tm-wr"><span class="tm-vb"><i class="${wr >= 60 ? "hi" : wr >= 40 ? "mid" : "lo"}" style="width:${wr.toFixed(1)}%"></i></span><b>${wr.toFixed(0)}%</b></span></td>
          <td class="n">${r.rounds ? `${r.rf}-${r.ra}` : "-"}</td><td class="n ${r.rounds ? (rd > 0 ? "win" : rd < 0 ? "loss" : "") : ""}">${r.rounds ? (rd > 0 ? "+" : "") + rd : "-"}</td></tr>`;
      }).join("")}</tbody></table></div>`
    : `<p class="empty">Nobody has played ${esc(mp)} at ${esc(e.name)} yet. It fills in as the maps are played.</p>`;
  return `<div class="evt fill"><div class="evc2 ev-maps">
    <div class="evcol">${evSec(ICON.pools, "Map pool", "", `<div class="ev-mps">${tiles}</div>`)}</div>
    <div class="evcol">${evSec(TMI.map, esc(mp), maps ? `${maps} map${maps === 1 ? "" : "s"} over ${days} day${days === 1 ? "" : "s"}` : "", tbl, "ev-mpt")}</div>
  </div></div>`;
}
// Bracket columns split into one block per stage ("Play-In", "Group Stage Group A", "Playoffs"),
// so a play-in, its groups and the playoffs are not squeezed into a single row of columns
const ELIM = ["Round of 32", "Round of 16", "Quarterfinal", "Semifinal", "Third-place match", "Grand final"];
function bracketBlocks(cols) {
  const blocks = [];
  for (const c of cols) {
    const fam = ELIM.includes(c.name) ? "Playoffs" : c.name.replace(/,?\s*round \d+$/i, "").trim() || "Playoffs";
    let b = blocks.find(b => b[0] === fam);
    if (!b) blocks.push(b = [fam, []]);
    const r = c.name.match(/round (\d+)$/i);
    b[1].push({ ...c, label: r ? `Round ${r[1]}` : c.name });
  }
  for (const b of blocks) {           // within a block: rounds in order, the final last
    const k = c => ELIM.includes(c.name) ? 100 + ELIM.indexOf(c.name) : +(c.name.match(/round (\d+)$/i) || [0, 0])[1];
    b[1].sort((x, y) => k(x) - k(y));
  }
  return blocks;
}

// One bracket block. When every round has half the matches of the one before (a single-
// elimination tree) the matches go in bracket-slot order, so matches 2k-1 and 2k sit beside
// the match k they feed, and CSS draws the joining lines. The third-place match sits under the final.
const bySlot = l => [...l].sort((x, y) => (x.slot ?? 1e3) - (y.slot ?? 1e3));
// A block's rounds in slot order, its third-place match, and whether it is a single-elimination tree
function bracketShape(cs) {
  const rounds = cs.filter(c => c.name !== "Third-place match").map(c => ({ ...c, list: bySlot(c.list) }));
  const third = cs.filter(c => c.name === "Third-place match");
  const tree = rounds.length > 1 && rounds.every((c, i) => !i || c.list.length * 2 === rounds[i - 1].list.length);
  return { rounds, third, tree };
}
function bracketHtml(cs, bm) {
  const { rounds, third, tree } = bracketShape(cs);
  const n = Math.max(1, rounds.length);
  const head = c => {
    const bos = [...new Set(c.list.map(m => m.bo))];
    return `<h3>${esc(c.label)}${bos.length === 1 ? `<small>Bo${bos[0]}</small>` : ""}</h3>`;
  };
  // a line lights up once the match it leaves is decided
  const col = (c, i) => `<div class="bcol${tree && i < n - 1 ? " out" : ""}${tree && i > 0 ? " in" : ""}">${head(c)}<div class="bslots">${c.list.map((m, j) => {
    const fed = i > 0 && tree && [2 * j, 2 * j + 1].some(k => rounds[i - 1].list[k]?.finished);
    return `<div class="bslot${m.finished ? " done" : ""}${fed ? " fed" : ""}">${bm(m)}</div>`;
  }).join("")}</div></div>`;
  const tp = third.map(c => `<div class="bthird" style="grid-column:${n}">${head(c)}${bySlot(c.list).map(bm).join("")}</div>`).join("");
  const tuck = tp && tree && rounds[0].list.length >= 4;
  const cols = rounds.map(col).map((h, i) => tuck && i === n - 1 ? h.replace('class="bcol', 'class="bcol hasthird').replace(/<\/div>$/, tp + "</div>") : h);
  return `<div class="bracket${tree ? " tree" : ""}" style="grid-template-columns:repeat(${n},minmax(11rem,1fr))">${cols.join("")}${tuck ? "" : tp}</div>`;
}

