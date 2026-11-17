/* ---------------- tournaments index ---------------- */
/* v6: tier filter (Tournaments page only). e.tl is the event's own tier
   (S / A): S-tier always shows, A-tier can be hidden (on by default). The choice is kept in
   localStorage when the browser allows it; events without a tier always show. */
const TIERS = [["S", "S-tier"], ["A", "A-tier"]];
const TIER_DEFAULT = { S: true, A: true };
const tierOn = (() => {
  const on = { ...TIER_DEFAULT };
  try {
    const v = JSON.parse(localStorage.getItem("faceoff.tiers") || "null");
    if (v && typeof v === "object") for (const [k] of TIERS) if (typeof v[k] === "boolean") on[k] = v[k];
  } catch (_) { /* no storage: defaults */ }
  on.S = true;   // S-tier events always show (a choice saved before this rule is ignored)
  return on;
})();
function saveTiers() { try { localStorage.setItem("faceoff.tiers", JSON.stringify(tierOn)); } catch (_) { /* not kept */ } }
const tierShown = e => !(e.tl in tierOn) || tierOn[e.tl];
const tierTag = e => e.tl ? `<i class="tier t${e.tl}" title="${e.tl}-tier event">${e.tl}</i>` : "";
function tierBar() {
  const n = k => EV.filter(e => e.tl === k).length;
  // only A-tier can be hidden: S-tier events are always listed
  return `<fieldset class="tierbar"><legend>Show tiers</legend>${TIERS.filter(([k]) => k !== "S").map(([k, l]) => `<label class="tierbox t${k}">
    <input type="checkbox" data-tier="${k}"${tierOn[k] ? " checked" : ""}><span>${l}</span><b>${n(k)}</b></label>`).join("")}
    <span class="dim">Tier of each event</span></fieldset>`;
}
const usd = n =>"$" + Math.round(n).toLocaleString("en-US");
const prizeNum = e => +String(e.prize || "").replace(/[^\d.]/g, "") || 0;
const prizeTxt = e => prizeNum(e) ? usd(prizeNum(e)) : "";
const whereOf = e => e.city ? `${e.city}${e.country ? ", " + e.country : ""}` : (e.type || "");
const shortEv = n => n.replace(/^Intel Extreme Masters/, "IEM").replace(/^ESL Pro League Season/, "Pro League S")
  .replace(/^Esports World Cup/, "EWC").replace(/^StarLadder StarSeries/, "StarSeries")
  .replace(/^Thunderpick World Championship/, "Thunderpick WC").replace(/\s+20\d\d$/, "");
const tcVars = t => { const c = (T[t]?.color || [])[0]; return c ? `--tc:${c};--tcd:color-mix(in srgb, ${c} 11%, var(--panel));` : ""; };
const evImg = (e, cls = "", title = false) => IMG.events[e.slug]
  ? `<img class="${cls}" src="${IMG.events[e.slug]}" loading="lazy" alt="${title ? esc(e.name) : ""}"${title ? ` title="${esc(e.name)}"` : ""}>`
  : `<span class="${cls} evl-ph"${title ? ` title="${esc(e.name)}"` : ` aria-hidden="true"`}>${esc(shortEv(e.name).split(/\s+/).map(w => w[0]).join("").slice(0, 3))}</span>`;
const dayDiff = (a, b) => Math.round((dObj(b) - dObj(a)) / 864e5);
const tchip = (t, extra = "") => T[t] ? `<a href="#t-${T[t].slug}">${logo(t, "sm")}${esc(t)}${extra}</a>` : `<a>${logo(t, "sm")}${esc(t)}${extra}</a>`;
const dayRange = e => {
  const a = dObj(e.start), b = dObj(e.end);
  return a.getUTCMonth() === b.getUTCMonth() ? `${a.getUTCDate()}–${b.getUTCDate()}` : `${a.getUTCDate()}–${b.getUTCDate()} ${MONTHS[b.getUTCMonth()]}`;
};
const startsIn = e => { const d = dayDiff(DATA.as_of, e.start); return d <= 0 ? "starting" : d === 1 ? "starts tomorrow" : `in ${d} days`; };
function finalOf(e) {
  if (e.status !== "finished" || !e.champion) return null;
  const done = e.matches.filter(m => m.finished && m.t1 && m.t2);
  const gf = done.filter(m => m.stage === "Grand final");
  const m = gf.length ? gf[gf.length - 1] : [...done].sort((x, y) => (x.day || "").localeCompare(y.day || "") || (x.when || "").localeCompare(y.when || "")).pop();
  if (!m) return null;
  const one = winnerOf(m) === m.t1;
  return { m, w: winnerOf(m), l: one ? m.t2 : m.t1, sw: one ? m.w1 : m.w2, sl: one ? m.w2 : m.w1 };
}
// A team's own finish at an event: placement range from the build (results laid onto the prize slots)
function finishOf(e, team) {
  if (e.status === "upcoming") return { text: "Upcoming", cls: "word up" };
  const p = (e.placements || {})[team];
  if (!p) return e.status === "live" ? { text: "Still playing", cls: "word on" } : { text: "No series played", cls: "word" };
  if (p.from == null) return { text: p.label, cls: p.label === "Still playing" ? "word on" : "word" };
  const slot = e.prizes.find(s => s.from === p.from && s.to === p.to);
  return { text: p.from === p.to ? ordinal(p.from) : `${ordinal(p.from)}–${ordinal(p.to)}`, from: p.from, to: p.to,
    cls: p.from <= 3 ? "p" + p.from : p.from >= 9 ? "deep" : "", usd: slot && slot.usd || 0 };
}

