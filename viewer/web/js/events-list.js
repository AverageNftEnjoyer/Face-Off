/* ---------------- tournaments: facts, art and the list (#events) ----------------
   Both tournament screens are built from the home page's own pieces (.ho grid, .ho-p panels,
   .ho-un card, .ho-rr rows, .seg, the court). Everything shown is read from the event's own
   fields; a missing field is left out, never filled in. */
// 'Kraków' -> 'krakow', 'Rio de Janeiro' -> 'rio-de-janeiro': the same key as build_viewer.city_slug
const citySlug = c => String(c || "").normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
// an event's region for the list filter, from its country (an online event is "Online")
const REGION_OF = (() => {
  const m = {};
  for (const [r, cs] of Object.entries({
    "Europe": "Europe|Malta|Poland|Romania|Sweden|Netherlands|Spain|Germany|France|Portugal|Serbia|Denmark|Finland|Norway|United Kingdom|England|Ireland|Belgium|Austria|Switzerland|Czech Republic|Czechia|Slovakia|Slovenia|Hungary|Italy|Greece|Croatia|Bulgaria|Lithuania|Latvia|Estonia|Ukraine|Russia|Belarus|Turkey|Montenegro|Bosnia and Herzegovina|North Macedonia|Cyprus|Luxembourg|Iceland",
    "North America": "United States|USA|Canada|Mexico",
    "South America": "Brazil|Argentina|Chile|Colombia|Peru|Uruguay|Paraguay|Ecuador|Bolivia|Venezuela",
    "Asia": "Asia|China|Hong Kong|Taiwan|Macau|Japan|South Korea|Korea|Mongolia|Kazakhstan|Uzbekistan|Kyrgyzstan|India|Singapore|Malaysia|Indonesia|Thailand|Vietnam|Philippines",
    "Oceania": "Oceania|Australia|New Zealand",
    "Middle East": "Middle East|Saudi Arabia|United Arab Emirates|Qatar|Kuwait|Bahrain|Oman|Jordan|Israel|Lebanon|Iraq|Iran|Egypt",
  })) for (const c of cs.split("|")) m[c] = r;
  return m;
})();
const evRegion = e => e.type === "Online" ? "Online" : REGION_OF[e.country] || (!e.city && !e.country ? "Online" : "");
const REGIONS = ["Europe", "North America", "South America", "Asia", "Oceania", "Middle East", "Online"];
const hashOf = s => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);
// Tournament art: the event's own hand-supplied image, else its generated key art (event_art.py,
// in its logo's colours), else a map from the event's own pool (the card's scrim darkens it)
function evArt(e) {
  if ((IMG.evart || {})[e.slug]) return { src: IMG.evart[e.slug], own: true };
  if ((IMG.evgen || {})[e.slug]) return { src: IMG.evgen[e.slug], own: true, gen: true };
  const pool = (e.pool || []).filter(m => IMG.maps[m]);
  const list = pool.length ? pool : Object.keys(IMG.maps).sort();
  const mp = list.length ? list[hashOf(e.slug) % list.length] : null;
  return { src: mp ? IMG.maps[mp] : "", own: false };
}
const tzDates = e => { const md = s => { const d = dObj(s); return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`; };
  return e.start === e.end ? `${md(e.start)}, ${e.start.slice(0, 4)}` : `${md(e.start)}${e.start.slice(0, 4) !== e.end.slice(0, 4) ? ", " + e.start.slice(0, 4) : ""} – ${md(e.end)}, ${e.end.slice(0, 4)}`; };
const tzPlace = e => e.city ? `${e.city}${e.country ? ", " + e.country : ""}` : e.country || (e.type === "Online" ? "Online" : "");
// the format as stage names ("Group Stage + Playoffs", "Swiss + Playoffs") and as one line per stage.
// A stage line is a top-level line with a colon ("Playoffs:", "Group Stage: May 9th - 13th");
// placeholder lines from an unfilled page ("The format is") are skipped.
function fmtStages(e) {
  const out = [];
  for (const [d, t] of e.format || []) {
    const s = String(t);
    if (d === 1) { if (s.includes(":")) out.push({ head: s.replace(/:.*$/, "").trim(), first: null }); }
    else if (d === 2 && out.length && out[out.length - 1].first == null) out[out.length - 1].first = s.replace(/[.:]$/, "");
  }
  return out.filter(x => x.head);
}
const fmtShort = e => [...new Set(fmtStages(e).map(x => /swiss/i.test(x.first || "") ? "Swiss" : x.head))].join(" + ");
const fmtLong = e => fmtStages(e).filter(x => x.first).map(x => `${x.head}: ${x.first}`).join("; ");
const teamRegion = regionOf;
const evTeamCount = e => evTeamsList(e).filter(isTeamSlot).length;
const regionCount = e => new Set(evTeamsList(e).map(teamRegion).filter(Boolean)).size;
// seeds: the event's teams in Elo rank order (unranked teams have no seed)
const eloSeeds = e => evTeamsList(e).filter(t => T[t]?.rank).sort((a, b) => eloRank(a) - eloRank(b));
// The event in plain facts: teams, place, prize, format, then where it stands
function tzFacts(e) {
  const n = evTeamCount(e), where = tzPlace(e), prize = prizeTxt(e);
  const s = [];
  if (n) s.push(`${n} teams${e.venue ? ` at ${e.venue}` : ""}${e.city ? ` in ${where}` : where ? ` (${where})` : ""}${prize ? ` for a ${prize} prize pool` : ""}.`);
  else {
    const loc = [e.venue, where].filter(Boolean).join(", ");
    s.push("Teams to be announced.");
    if (loc || prize) s.push(`${loc}${loc && prize ? ", " : ""}${prize ? `${prize} prize pool` : ""}.`.replace(/^./, c => c.toUpperCase()));
  }
  const f = fmtLong(e);
  if (f) s.push(f + ".");
  const fin = finalOf(e);
  if (fin) s.push(`${fin.w} won, ${fin.sw}–${fin.sl} over ${fin.l} in the final.`);
  else if (e.champion) s.push(`${e.champion} won.`);
  else if (e.status === "live") {
    const total = dayDiff(e.start, e.end) + 1, today = Math.min(Math.max(dayDiff(e.start, DATA.as_of) + 1, 1), total);
    const P = e.placements || {}, alive = evTeamsList(e).filter(t => !P[t] || P[t].label === "Still playing").length;
    s.push(`Day ${today} of ${total}${n ? `; ${alive} of ${n} teams still in` : ""}.`);
  } else if (e.status === "upcoming") s.push(`Starts ${startsIn(e).replace(/^starting$/, "today").replace(/^starts /, "")}.`);
  if (e.organizer) s.push(`Organized by ${e.organizer}.`);
  return s.join(" ");
}
const evStatus = e => e.status === "live" ? "Live now" : e.status === "upcoming" ? "Upcoming" : "Completed";

// The event's card, in the place of home's "Up next": the art behind, status, name, dates, place
function evCardHtml(e, foot, h = "h2") {
  const a = evArt(e), n = evTeamCount(e);
  return `<section class="ho-un ho-evc${a.gen ? " gen" : ""}" style="${a.src ? `background-image:url('${a.src}')` : ""}" aria-labelledby="evT">
    <span class="ho-unl${e.status === "live" ? " live" : ""}">${evStatus(e)}</span>
    <${h} class="ho-unt" id="evT">${tierTag(e)}${esc(e.name)}</${h}>
    <p class="ho-uns">${esc([tzDates(e), tzPlace(e)].filter(Boolean).join(" • "))}</p>
    ${prizeTxt(e) || n ? `<p class="ho-uns">${esc([prizeTxt(e) ? `${prizeTxt(e)} prize pool` : "", n ? `${n} teams` : ""].filter(Boolean).join(" • "))}</p>` : ""}
    ${foot}
  </section>`;
}
// About: the facts line and the key numbers
function evAbout(e, attrs = "") {
  const n = evTeamCount(e), rg = regionCount(e);
  const facts = [["Teams", n || ""], ["Prize pool", prizeTxt(e)], ["Regions", rg || ""], ["Format", fmtShort(e)], ["Organizer", e.organizer], ["Venue", e.venue]].filter(f => f[1]);
  return `<section class="ho-p" ${attrs}><header class="ho-h">${TZI.info}<div><h2>About</h2></div></header>
    <p>${esc(tzFacts(e))}</p>
    <dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(String(v))}</dd></div>`).join("")}</dl></section>`;
}
// the field by our Elo rank, in the home page's standings rows
function evSeeds(e) {
  const s = eloSeeds(e);
  return s.length ? hoStand(s).replace(">Elo rankings</h2>", `>Top teams <small>by Elo rank</small></h2>`)
    : `<section class="ho-st ho-p"><header class="ho-h">${HI.bars}<div><h2>Top teams</h2></div></header><p class="empty">Teams to be announced.</p></section>`;
}

const tzF = { st: "all", q: "", rg: "" };
let tzSel = null, tzPage = 0;
// rows per page: as many as fit the window (about 110 px a card below the hero and filters), 3 to 12
const tzFit = () => Math.max(3, Math.min(12, Math.floor((innerHeight - 290) / 110)));
let TZ_PER = tzFit();
// the real fit, measured once the list is on screen: rows between the list's top and the footer, so the page
// never needs a scroll (tzFit above is only the first guess before anything is drawn)
function tzFitNow() {
  const ul = $("#tzList");
  if (!ul || matchMedia("(max-width: 1100px)").matches) return tzFit();
  const row = ul.querySelector(".evr"), h = Math.max((row && row.offsetHeight) || 0, TZ_ROWH, 96);
  const gap = parseFloat(getComputedStyle(ul).rowGap) || 0;
  const top = ul.getBoundingClientRect().top + scrollY;
  const foot = ($("#siteFoot") || {}).offsetHeight || 0, pad = parseFloat(getComputedStyle($("#view")).paddingBottom) || 0;
  return Math.max(2, Math.min(12, Math.floor((innerHeight - top - foot - pad - 2 + gap) / (h + gap))));
}
function tzRefit() {
  const n = tzFitNow();
  if (n === TZ_PER) return;
  const k = tzOrder().filter(tzShown).findIndex(e => e.slug === tzSel);
  TZ_PER = n; tzPage = k > 0 ? Math.floor(k / TZ_PER) : 0; tzRefreshList();
}
const tzFold = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const TZ_ST = [["all", "All"], ["live", "Ongoing"], ["upcoming", "Upcoming"], ["finished", "Completed"]];
function tzOrder() {
  const by = (a, b) => a.start.localeCompare(b.start);
  return [...EV.filter(e => e.status === "live").sort(by), ...EV.filter(e => e.status === "upcoming").sort(by),
    ...EV.filter(e => e.status === "finished").sort(by).reverse()];
}
function tzShown(e) {
  if (!tierShown(e)) return false;
  if (tzF.st !== "all" && e.status !== tzF.st) return false;
  if (tzF.rg && evRegion(e) !== tzF.rg) return false;
  const q = tzFold(tzF.q).trim();
  return !q || tzFold(`${e.name} ${e.city || ""} ${e.country || ""} ${e.organizer || ""}`).includes(q);
}
// the event's art as inline style: the picture plus --ec, its logo's colour (tints the scrim);
// generated key art is already dark, so its scrim is lighter (--scrim)
const tzArtStyle = e => { const a = evArt(e), c = (IMG.evcolor || {})[e.slug];
  return `${a.src ? `background-image:url('${a.src}');` : ""}${a.gen ? "--scrim:.5;" : ""}${c ? `--ec:${c};` : ""}`; };
const tzCredit = () => "";
const tzPill = e => `<span class="tz-pill ${e.status}">${e.status === "live" ? "Live" : e.status === "upcoming" ? "Upcoming" : "Completed"}</span>`;
const tzTier = e => e.tl ? `<em class="evr-tier t${esc(e.tl)}">${esc(e.tl)}-tier</em>` : "";
// dates, place, prize, format with their icons (the list card and the preview share it)
const tzMeta = e => `<span class="tz-meta">${[[TZI.cal, tzDates(e)], [TZI.pin, tzPlace(e)], [TZI.coin, prizeTxt(e)]]
  .filter(x => x[1]).map(([i, t]) => `<span>${i}${esc(t)}</span>`).join("")}${fmtShort(e) ? `<span class="tz-fmt">Format: <b>${esc(fmtShort(e))}</b></span>` : ""}</span>`;
// every team at the event, by our Elo rank
function evTeamsStrip(e) {
  const ranked = [...evTeamsList(e)].sort((a, b) => eloRank(a) - eloRank(b));
  if (!ranked.length) return `<span class="evr-tm evr-tbd">Teams to be announced</span>`;
  const withLogo = ranked.filter(t => IMG.logos[t]), more = ranked.length - withLogo.length;
  return `<span class="evr-tm" data-n="${ranked.length}" title="${esc(ranked.join(", "))}">${withLogo.map(t => logo(t, "sm")).join("")}<i class="evr-more"${more ? "" : " hidden"}>+${more} more</i></span>`;
}
// the preview's team grid: only the rows that fit beside the list (the list sets the height), the rest as "+N more"
function tzFitTeams() {
  const box = $("#evSide .tz-tt"), more = $("#tzTtMore");
  if (!box) return;
  const items = [...box.children];
  items.forEach(a => { a.hidden = false; });
  if (more) more.textContent = "";
  if (matchMedia("(max-width: 1100px)").matches) return;
  // every position read first, then the writes: hiding one and reading the next re-laid out the page per logo
  const h = box.clientHeight, out = items.filter(a => a.offsetTop + a.offsetHeight > h + 1);
  out.forEach(a => { a.hidden = true; });
  if (more && out.length) more.textContent = `+${out.length} more`;
}
// The list always takes the height of a full page of rows (TZ_PER), measured from a real row, so a
// filter that leaves one event (Ongoing) keeps the big list panel and the full preview beside it.
let TZ_ROWH = 0;
function tzHoldHeight() {
  const ul = $("#tzList");
  if (!ul) return;
  if (matchMedia("(max-width: 1100px)").matches) { ul.style.minHeight = ""; return; }
  const row = ul.querySelector(".evr");
  if (row && row.offsetHeight) TZ_ROWH = Math.max(TZ_ROWH, row.offsetHeight);
  const gap = parseFloat(getComputedStyle(ul).rowGap) || 0, h = TZ_ROWH || 96;
  ul.style.minHeight = `${Math.round(TZ_PER * h + (TZ_PER - 1) * gap)}px`;
}
// show as many team logos as the row's width allows, the rest as "+N more" (runs after each render / resize)
function tzFitStrips() {
  tzHoldHeight();
  // three passes over every row (reset, measure, write), so the list is laid out once, not once per row
  const rows = [...document.querySelectorAll("#tzList .evr-tm[data-n]")].map(el => ({ el, logos: [...el.querySelectorAll(".logo")], more: el.querySelector(".evr-more"), n: +el.dataset.n }))
    .filter(r => r.logos.length && r.more);
  for (const r of rows) { r.logos.forEach(l => { l.hidden = false; }); r.more.hidden = true; }
  for (const r of rows) { r.w = r.el.clientWidth; r.step = r.logos[0].getBoundingClientRect().width + 7; }
  for (const { logos, more, n, w, step } of rows) {
    if (!w || !step) continue;
    let fit = Math.floor(w / step);
    if (fit >= logos.length && n === logos.length) continue;
    fit = Math.max(1, Math.floor((w - 74) / step));
    logos.forEach((l, i) => { l.hidden = i >= fit; });
    more.textContent = `+${n - Math.min(fit, logos.length)} more`;
    more.hidden = false;
  }
}
// one list card: the card selects the event into the preview, its chevron opens the event
function evRow(e) {
  const on = e.slug === tzSel;
  return `<li class="evr${on ? " on" : ""}"><button type="button" data-tzsel="${e.slug}" aria-pressed="${on}" title="Show ${esc(e.name)} on the right; double-click or Enter opens it">
      <span class="tz-art tz-th" style="${tzArtStyle(e)}">${evImg(e, "el")}</span>
      <span class="evr-t"><span class="tz-ttl"><b>${esc(e.name)}</b>${tzTier(e)}</span>${tzMeta(e)}${evTeamsStrip(e)}</span>${tzPill(e)}</button>
    <a class="ho-chev" href="#e-${e.slug}" aria-label="Open ${esc(e.name)}">${HI.next}</a></li>`;
}
function tzListHtml() {
  const list = tzOrder().filter(tzShown), pages = Math.max(1, Math.ceil(list.length / TZ_PER));
  tzPage = Math.min(Math.max(tzPage, 0), pages - 1);
  const show = list.slice(tzPage * TZ_PER, tzPage * TZ_PER + TZ_PER);
  const cnt = $("#tzCnt"), prev = $("#tzPrev"), next = $("#tzNext");
  if (cnt) cnt.textContent = tzCount(list.length);
  if (prev) prev.disabled = tzPage <= 0;
  if (next) next.disabled = tzPage >= pages - 1;
  return show.length ? show.map(evRow).join("") : `<li><p class="empty">No tournaments match these filters.</p></li>`;
}
const tzCount = n => n ? `${tzPage * TZ_PER + 1}–${Math.min(n, tzPage * TZ_PER + TZ_PER)} of ${n}` : "none";
// the right column: the selected event's banner, facts, numbers, top teams and map pool
function evPrevSide(e) {
  // every team in the field: ranked teams by Elo first, then the rest (a team the model has no rating for still shows)
  const n = evTeamCount(e), rg = regionCount(e), seeds = [...evTeamsList(e)].filter(isTeamSlot).sort((a, b) => eloRank(a) - eloRank(b) || a.localeCompare(b));
  const tiles = [[ICON.lineups, n || "TBA", "Teams"], [TZI.coin, prizeTxt(e) || "TBA", "Prize pool"], [TZI.globe, rg || "–", "Regions"], [TZI.bracket, fmtShort(e) || "TBA", "Format"]];
  const secs = tzSections(e).filter(([k]) => k !== "matchup");
  return `<section class="ho-p tzv" id="evSide" aria-labelledby="evT">
    <div class="tz-art tz-bn" style="${tzArtStyle(e)}">${IMG.events[e.slug] ? `<img class="tz-bl" src="${IMG.events[e.slug]}" alt="">` : ""}
      <h2 class="tz-h" id="evT">${esc(e.name)}</h2>${tzPill(e)}${tzCredit(e)}</div>
    ${tzMeta(e)}
    <nav class="tz-tabs" aria-label="${esc(e.name)} sections">${secs.map(([k, l], i) => `<a href="#e-${e.slug}${k ? "." + k : ""}"${i ? "" : ` class="on"`}>${esc(l)}</a>`).join("")}</nav>
    <p class="tz-about">${esc(tzFacts(e))}</p>
    <dl class="tz-st">${tiles.map(([i, v, k]) => `<div>${i}<dt>${k}</dt><dd>${esc(String(v))}</dd></div>`).join("")}</dl>
    <header class="tz-sh"><h3>${seeds.length > 10 ? "The field" : "Top teams"} <span class="tz-more" id="tzTtMore"></span></h3>${n ? `<a class="ho-all" href="#e-${e.slug}.teams">View all teams${HI.arrow}</a>` : ""}</header>
    ${seeds.length ? `<div class="tz-tt">${seeds.map(t => teamA(t, `${logo(t)}<b>${esc(shortName(t))}</b><span>${T[t] && T[t].rank ? `#${T[t].rank} Elo` : "Unranked"}</span>`)).join("")}</div>` : `<p class="empty">Teams to be announced.</p>`}
    <a class="ho-btn tz-go" href="#e-${e.slug}">View tournament${HI.arrow}</a>
  </section>`;
}
function viewEvents() {
  ctxLoad("idx", "ctx/index.json");   // links to teams outside the ranking
  TZ_PER = tzFit();
  const fitAll = () => { if (!$("#tzList")) return; tzFitStrips(); tzFitTeams(); tzRefit(); };
  requestAnimationFrame(() => { fitAll(); if (document.fonts) document.fonts.ready.then(fitAll); });
  const all = tzOrder();
  if (!tzSel || !EV_BY[tzSel]) {
    tzSel = (all.find(e => e.status === "live") || all.find(e => e.status === "upcoming") || all[0] || {}).slug || null;
    const k = all.filter(tzShown).findIndex(e => e.slug === tzSel);
    tzPage = k > 0 ? Math.floor(k / TZ_PER) : 0;
  }
  const sel = EV_BY[tzSel];
  const regs = REGIONS.filter(r => EV.some(e => evRegion(e) === r));
  const rows = tzListHtml(), n = all.filter(tzShown).length, pages = Math.ceil(n / TZ_PER);
  return `<div class="tzp">
    <section class="evl-list" aria-labelledby="evlT">
      <header class="pg-hd"><h1 id="evlT">Tournaments</h1>
        <div class="ho-pg" role="group" aria-label="Page through the tournaments"><span class="evl-n" id="tzCnt">${tzCount(n)}</span>
          <button type="button" id="tzPrev" data-tzpg="-1" aria-label="Previous tournaments"${tzPage <= 0 ? " disabled" : ""}>${HI.prev}</button>
          <button type="button" id="tzNext" data-tzpg="1" aria-label="Next tournaments"${tzPage >= pages - 1 ? " disabled" : ""}>${HI.next}</button></div></header>
      <div class="evbar">
        <div class="tz-chips" role="group" aria-label="Status">${TZ_ST.map(([k, l]) => `<button type="button" data-tzst="${k}" aria-pressed="${tzF.st === k}">${l}</button>`).join("")}</div>
        <label class="tz-q">${TZI.search}<input type="search" class="search" id="tzQ" value="${esc(tzF.q)}" placeholder="Search tournaments…" aria-label="Search tournaments by name, city or organizer" autocomplete="off" spellcheck="false"></label>
        <label class="filters"><span class="sr-only">Region</span><select id="tzRg"><option value="">All regions</option>${regs.map(r => `<option${tzF.rg === r ? " selected" : ""}>${r}</option>`).join("")}</select></label>
        ${tierBar().replace('<fieldset class="tierbar">', '<fieldset class="tierbar" aria-label="Show tiers">')}
      </div>
      <ul class="evrows" id="tzList">${rows}</ul>
    </section>
    ${sel ? evPrevSide(sel) : ""}
  </div>`;
}
// list-page updates in place: the rows and the right column change, the page and the search box stay put
function tzRefreshList() { const l = $("#tzList"); if (l) { l.innerHTML = tzListHtml(); tzFitStrips(); tzFitTeams(); } }
function tzSelect(slug) {
  const e = EV_BY[slug];
  if (!e) return;
  tzSel = slug;
  document.querySelectorAll("#tzList .evr").forEach(li => {
    const b = li.querySelector("[data-tzsel]"), on = !!b && b.dataset.tzsel === slug;
    li.classList.toggle("on", on); if (b) b.setAttribute("aria-pressed", String(on));
  });
  const swap = (el, html) => { if (!el) return; const t = document.createElement("div"); t.innerHTML = html.trim(); el.replaceWith(t.firstElementChild); };
  swap($("#evSide"), evPrevSide(e));
  tzFitTeams();
  // below 1100px the preview sits under the list: bring it into view
  const p = $("#evSide");
  if (p && matchMedia("(max-width: 1100px)").matches) {
    const r = p.getBoundingClientRect();
    if (r.top > innerHeight - 80 || r.bottom < 0) p.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
}

// the list: pages, a row selects, the status chips (only the rows change)
on("click", "[data-tzpg]", (e, tzp) => { tzPage += +tzp.dataset.tzpg; tzRefreshList(); return true; });
on("click", "[data-tzsel]", (e, tzs) => { tzSelect(tzs.dataset.tzsel); return true; });
on("click", "[data-tzst]", (e, tst) => {
  tzF.st = tst.dataset.tzst; tzPage = 0;
  document.querySelectorAll("[data-tzst]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.tzst === tzF.st)));
  tzRefreshList(); return true;
});
