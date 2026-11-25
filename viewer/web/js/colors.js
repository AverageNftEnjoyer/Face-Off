/* ---------------- team colours (from each logo, see viewer/team_colors.py) ---------------- */
const DEFAULT_A = "#6E9DE2", DEFAULT_B = "#E7AB3F", PAGE_BG = [16, 28, 31];
const rgbOf = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const dist = (x, y) => { const a = rgbOf(x), b = rgbOf(y); return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]); };
const deep = h => { const c = rgbOf(h); return `rgb(${c.map((v, i) => Math.round(v * .32 + PAGE_BG[i] * .68)).join(",")})`; };
// Each team keeps its own logo colour (Falcons green vs Aurora teal stay green and teal).
// Only when the two are nearly the same colour (red vs red) do they split into a lighter
// and a deeper shade of it; two white teams become white and grey.
const mixHex = (h, to, w) => "#" + rgbOf(h).map((v, i) => Math.round(v * (1 - w) + rgbOf(to)[i] * w).toString(16).padStart(2, "0")).join("");
const lumOf = h => { const [r, g, b] = rgbOf(h); return (.2126 * r + .7152 * g + .0722 * b) / 255; };
const SAME_COLOUR = 45;   // RGB distance under which two colours read as one
function pairColors(a, b, colorOf = t => (T[t]?.color || [])[0]) {   // colorOf: the Major's aliases (mjColor)
  const ca = colorOf(a) || DEFAULT_A;
  const cb = colorOf(b) || DEFAULT_B;
  if (dist(ca, cb) >= SAME_COLOUR) return [ca, cb];
  if (lumOf(ca) > .8 && lumOf(cb) > .8) return [ca, "#8D98A2"];          // white and white: white and grey
  // same colour family: team 1 a lighter shade, team 2 a deeper one, both still readable on the dark page
  const light = mixHex(ca, "#FFFFFF", lumOf(ca) > .6 ? .15 : .35);
  let deepW = .38, deepC = mixHex(cb, "#000000", deepW);
  while (lumOf(deepC) < .16 && deepW > .1) { deepW -= .06; deepC = mixHex(cb, "#000000", deepW); }
  return [light, deepC];
}
let PAIR = null;                      // set by views that show two teams head to head
function applyPair(el) {
  const props = ["--ct", "--t", "--ct-deep", "--t-deep"];
  if (!PAIR) { props.forEach(p => el.style.removeProperty(p)); return; }
  const [ca, cb] = pairColors(PAIR[0], PAIR[1]);
  el.style.setProperty("--ct", ca); el.style.setProperty("--t", cb);
  el.style.setProperty("--ct-deep", deep(ca)); el.style.setProperty("--t-deep", deep(cb));
}
// A miss is only an "Upset" when the losing side was a clear favourite.
const UPSET_AT = 0.75;
const missLabel = (hit, favP) => hit ? "Hit" : favP >= UPSET_AT ? "Upset" : "Miss";
// The model's call on a finished series, as one badge used on every page: a hit, a miss, or an upset
// (a miss where the model's favourite was at UPSET_AT or more).
function verdict(hit, favP) {
  const k = hit ? "hit" : favP >= UPSET_AT ? "upset" : "miss";
  return `<span class="vd ${k}"><i aria-hidden="true">${VD_I[k]}</i>${missLabel(hit, favP)}</span>`;
}

function logo(team, cls = "") {
  const src = IMG.logos[team];
  // big logos (court, team header) load eagerly: they're on screen immediately and a
  // lazy swap is what made Safari flash a box around them
  if (src) return `<img class="logo ${cls}" src="${src}" alt=""${/\b(xl|lg)\b/.test(cls) ? ` decoding="sync"` : ` loading="lazy"`}>`;
  const ini = String(team || "?").replace(/^Team\s+/, "").split(/\s+/).map(w => w[0]).join("").slice(0, 3);
  return `<span class="logo logo-ph ${cls}" aria-hidden="true">${esc(team ? ini : "?")}</span>`;
}
const flag = cc => cc && IMG.flags[cc] ? `<img class="flag" src="${IMG.flags[cc]}" loading="lazy" alt="${esc(cc.toUpperCase())}" title="${esc(cc.toUpperCase())}">` : `<span class="flag" aria-hidden="true"></span>`;
// the map's picture, over its average colour (IMG.maptint) so the tile is tinted while the picture loads
const mapBg = m => `${(IMG.maptint || {})[m] ? `background-color:${IMG.maptint[m]};` : ""}${IMG.maps[m] ? `background-image:url('${IMG.maps[m]}')` : ""}`;
const tlink = (team, cls = "") => T[team]
  ? `<a class="tlink ${cls}" href="#t-${T[team].slug}">${logo(team, "sm")}<span>${esc(team)}</span></a>`
  : `<span class="tlink ${cls}">${logo(team, "sm")}<span>${esc(team || "To be decided")}</span></span>`;
const statusChip = e => e.status === "live" ? `<span class="chip live">Live</span>` : e.status === "upcoming" ? `<span class="chip up">Upcoming</span>` : `<span class="chip done">Finished</span>`;

