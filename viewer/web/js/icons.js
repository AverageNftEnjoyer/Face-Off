/* ---------------- icons: every icon map and named icon of the page, in one place ----------------
   Mostly small line icons on a 24px grid, stroked in currentColor (svgI), grouped by the view that shows them:
   ICON the shared ones (section tabs, factor rows, tournament sections; ICON.close the close X of every dialog),
   HI home, TZI tournaments, MC_I Match Center and Simulate (with MX_STAR, MC_CK, DD_CHEV), TMI the team page,
   MJ_I / MJ_Q / MJ_SHUF the Major, VD_I the Hit / Miss / Upset badge, LIVE_I the live-call bolt, STAR follow.
   ICON is also read by key (ICON[factor], ICON[tab key]), so a new ICON key is never a factor or tab name unless it
   is that factor's or tab's icon. The static dialogs in html/ keep their close X written out (no script there). */
// small line icons (24px grid, stroked in currentColor)
const svgI = d => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const ICON = {
  swap: svgI(`<path d="M4 8.5h15l-3.5-3.5M20 15.5H5l3.5 3.5"/>`),
  next: svgI(`<path d="M9 5l7 7-7 7"/>`),
  user: svgI(`<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20.5c1-3.9 3.9-5.8 7.5-5.8s6.5 1.9 7.5 5.8"/>`),
  overview: svgI(`<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>`),
  lineups: svgI(`<circle cx="9" cy="8.5" r="3.2"/><path d="M3 19.5c.8-3.3 3.1-5 6-5s5.2 1.7 6 5M15.5 5.6a3.2 3.2 0 0 1 0 6M17.5 14.7c1.8.6 3 2.2 3.5 4.8"/>`),
  h2h: svgI(`<path d="M2.5 12h7.5M6.5 8l4 4-4 4M21.5 12H14M17.5 8l-4 4 4 4"/>`),
  notes: svgI(`<path d="M6.5 3.5h8l3.5 3.5v13.5h-11.5zM14.5 3.5V7H18M9.5 11.5h5M9.5 15h5M9.5 18h3"/>`),
  pools: svgI(`<path d="M3.5 6.5l5.5-2.5 6 2.5 5.5-2.5v13.5l-5.5 2.5-6-2.5-5.5 2.5zM9 4v13.5M15 6.5V20"/>`),
  base_strength: svgI(`<path d="M12 3l7.5 3v5.2c0 4.4-3.1 7.9-7.5 9.8-4.4-1.9-7.5-5.4-7.5-9.8V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>`),
  form_30d: svgI(`<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4M8 14h2M12 14h2M16 14h.5"/>`),
  form_last5: svgI(`<path d="M3.5 17l5-5 4 3.5 7-8M15 7.5h4.5V12"/>`),
  head_to_head: svgI(`<path d="M2.5 12h7.5M6.5 8l4 4-4 4M21.5 12H14M17.5 8l-4 4 4 4"/>`),
  map_veto: svgI(`<path d="M3.5 6.5l5.5-2.5 6 2.5 5.5-2.5v13.5l-5.5 2.5-6-2.5-5.5 2.5zM9 4v13.5M15 6.5V20"/>`),
  roster: svgI(`<circle cx="9" cy="8.5" r="3.2"/><path d="M3 19.5c.8-3.3 3.1-5 6-5s5.2 1.7 6 5M15.5 5.6a3.2 3.2 0 0 1 0 6M17.5 14.7c1.8.6 3 2.2 3.5 4.8"/>`),
  caution: svgI(`<path d="M12 3.8l9 15.7H3z"/><path d="M12 10v4.3M12 16.9v.2"/>`),
  stakes: svgI(`<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H5a3 3 0 0 0 3.2 4M16 6h3a3 3 0 0 1-3.2 4M12 13v4M8.5 20.5h7M10 17h4v3.5h-4z"/>`),
  map_depth: svgI(`<path d="M12 3.5l8.5 4.5-8.5 4.5-8.5-4.5zM3.5 12l8.5 4.5 8.5-4.5M3.5 16l8.5 4.5 8.5-4.5"/>`),
  newcomer: svgI(`<path d="M12 3.5l2.4 5.2 5.6.6-4.2 3.8 1.2 5.5L12 15.8l-5 2.8 1.2-5.5L4 9.3l5.6-.6z"/>`),
  close: svgI(`<path d="M6 6l12 12M18 6L6 18"/>`),   // the close X of every dialog
};
const HI = {
  clock: svgI(`<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>`),
  bars: svgI(`<path d="M5 20V13M10 20V9M15 20V5M20 20v-8"/>`),
  veto: svgI(`<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3.2"/><path d="M12 1.8v4M12 18.2v4M1.8 12h4M18.2 12h4"/>`),
  prev: svgI(`<path d="M15 5l-7 7 7 7"/>`),
  next: svgI(`<path d="M9 5l7 7-7 7"/>`),
  arrow: svgI(`<path d="M4 12h15M13.5 6.5L19 12l-5.5 5.5"/>`),
  spark: `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2l2.2 7.8L22 12l-7.8 2.2L12 22l-2.2-7.8L2 12l7.8-2.2z"/></svg>`,
};
ICON.veto = HI.veto;
ICON.market = svgI(`<path d="M7 3.5v17M17 3.5v17"/><rect x="4.75" y="7.5" width="4.5" height="7.5" rx="1"/><rect x="14.75" y="5.5" width="4.5" height="9" rx="1"/>`);
ICON.analytics = svgI(`<path d="M4 4v16h16"/><path d="M7.5 15.5l4-4.5 3 3L20 7.5"/>`);
const TZI = {
  cal: svgI(`<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>`),
  cup: svgI(`<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H5a3 3 0 0 0 3.2 4M16 6h3a3 3 0 0 1-3.2 4M12 13v4M8.5 20.5h7M10 17h4v3.5h-4z"/>`),
  bracket: svgI(`<path d="M3.5 5.5h5v5h-5M3.5 13.5h5v5h-5M8.5 8h4v8.5h-4M12.5 12h4M16.5 9.5h4v5h-4"/>`),
  info: svgI(`<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.6v.2"/>`),
  pin: svgI(`<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>`),
  coin: svgI(`<circle cx="12" cy="12" r="8.5"/><path d="M14.8 9.2c-.5-.9-1.5-1.4-2.8-1.4-1.6 0-2.7.8-2.7 2 0 2.9 5.6 1.5 5.6 4.4 0 1.2-1.2 2-2.9 2-1.4 0-2.5-.6-3-1.6M12 6.3v1.5M12 16.2v1.5"/>`),
  globe: svgI(`<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.4 2.4 3.5 5.2 3.5 8.5s-1.1 6.1-3.5 8.5c-2.4-2.4-3.5-5.2-3.5-8.5S9.6 5.9 12 3.5z"/>`),
  search: svgI(`<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/>`),
};
const MC_I = {
  target: svgI(`<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2.5"/><path d="M12 1.5v4M12 18.5v4M1.5 12h4M18.5 12h4"/>`),
  trophy: svgI(`<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H5a3 3 0 0 0 3.2 4M16 6h3a3 3 0 0 1-3.2 4M12 13v4M8.5 20.5h7"/>`),
  globe: svgI(`<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.6 2.6 2.6 14.4 0 17M12 3.5c-2.6 2.6-2.6 14.4 0 17"/>`),
  layers: svgI(`<path d="M12 4l8.5 4.5L12 13 3.5 8.5zM3.5 12.5L12 17l8.5-4.5M3.5 16.5L12 21l8.5-4.5"/>`),
  pad: svgI(`<path d="M7 8h10a4 4 0 0 1 3.9 4.9l-.8 3.6a2 2 0 0 1-3.4.9L14.5 15h-5l-2.2 2.4a2 2 0 0 1-3.4-.9l-.8-3.6A4 4 0 0 1 7 8zM8 11v3M6.5 12.5h3M15.5 12h.01M17.5 13.5h.01"/>`),
  star: svgI(`<path d="M12 3.6l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 17l-5.3 2.8 1.1-5.9L3.5 9.8l5.9-.8z"/>`),
  map: svgI(`<path d="M3.5 6.5l5.5-2 6 2 5.5-2v13l-5.5 2-6-2-5.5 2zM9 4.5v13M15 6.5v13"/>`),
  search: svgI(`<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>`),
  reset: svgI(`<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3M4.5 4.5v4h4"/>`),
  chart: svgI(`<path d="M4 20V14M9.5 20V9M15 20v-6M20.5 20V5"/>`),
  sort: `<svg class="mc-so" viewBox="0 0 10 14" aria-hidden="true"><path d="M5 1l3.5 4.5h-7zM5 13L1.5 8.5h7z"/></svg>`,
};
const MX_STAR = on => `<svg viewBox="0 0 24 24" class="${on ? "on" : ""}" aria-hidden="true"><path d="M12 3.6l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 17l-5.3 2.8 1.1-5.9L3.5 9.8l5.9-.8z"/></svg>`;
const MC_CK = `<svg class="ck" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7"/></svg>`;
const DD_CHEV = `<svg class="mc-dd" viewBox="0 0 12 8" aria-hidden="true"><path d="M1.5 1.5L6 6l4.5-4.5"/></svg>`;
const TMI = {
  chart: svgI(`<path d="M4 4v16h16"/><path d="M7.5 15.5l4-4.5 3 3L20 7.5"/>`),
  list: svgI(`<path d="M8.5 6.5h11M8.5 12h11M8.5 17.5h11"/><circle cx="4.6" cy="6.5" r="1"/><circle cx="4.6" cy="12" r="1"/><circle cx="4.6" cy="17.5" r="1"/>`),
  map: svgI(`<path d="M3.5 6.5l5.5-2.5 6 2.5 5.5-2.5v13.5l-5.5 2.5-6-2.5-5.5 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>`),
  user: svgI(`<circle cx="12" cy="8.2" r="3.7"/><path d="M4.5 20.5c.9-4 3.8-6.2 7.5-6.2s6.6 2.2 7.5 6.2"/>`),
  check: svgI(`<circle cx="12" cy="12" r="8.5"/><path d="M8 12.3l2.8 2.8L16.2 9.5"/>`),
};
const MJ_I = {
  major: svgI(`<path d="M12 3l2.4 4.9 5.4.8-3.9 3.8.9 5.4-4.8-2.6-4.8 2.6.9-5.4L4.2 8.7l5.4-.8z"/>`),
  swiss: svgI(`<path d="M4 5h4v3H4zM4 11h4v3H4zM4 17h4v3H4zM10 8h4v3h-4zM10 14h4v3h-4zM16 11h4v3h-4zM8 6.5h2v3M8 12.5h2v3M14 9.5h2v3"/>`),
  pick: svgI(`<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 12.5l2.8 2.8L16.5 9"/>`),
  live: svgI(`<circle cx="12" cy="12" r="3"/><path d="M6.3 6.3a8 8 0 0 0 0 11.4M17.7 6.3a8 8 0 0 1 0 11.4"/>`),
};
const MJ_Q = `<svg class="mj-q" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.8l7.6 2.9v5.6c0 4.8-3.2 8.6-7.6 10.4-4.4-1.8-7.6-5.6-7.6-10.4V5.7z"/><path d="M9.6 9.4a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1.1.9-1.1 1.6v.5M12 16.4v.2"/></svg>`;
const MJ_SHUF = svgI(`<path d="M3 7h3.2c2 0 3.1 1 4.3 2.8l2.4 4.4c1.2 1.8 2.3 2.8 4.3 2.8H21M18.2 14.2L21 17l-2.8 2.8M3 17h3.2c1.3 0 2.2-.4 3-1.2M14 8.2c.8-.8 1.7-1.2 3-1.2H21M18.2 4.2L21 7l-2.8 2.8"/>`);
// three icons drawn on the same 24px grid and stroke, so Hit / Miss / Upset line up in any list
const VD_I = {
  hit: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 12.5l5 5 10-11"/></svg>`,
  miss: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>`,
  upset: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2.5L5.5 13.5h6l-1 8 8-11h-6z"/></svg>`,
};
const LIVE_I = svgI(`<path d="M13.5 2.5L5.5 13.5h5.5l-1 8 8.5-11.5h-5.5z"/>`);
const STAR = svgI(`<path d="M12 3.6l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 17l-5.3 2.8 1.1-5.9L3.5 9.8l5.9-.8z"/>`);
