/* ---------------- haptics (phones only) ---------------- */
// A light tap felt on a few meaningful touches: the top-bar sections, a view's tabs, the series format and the
// swap, a Pick'Em pick or bracket match, opening a match, and Agree. Nothing on scroll, links in text or every
// button. Touch screens only ((pointer: coarse)); keyboard and script clicks (e.detail 0) never buzz.
// Android / Chrome: navigator.vibrate. iOS Safari has no vibrate, but iOS 18+ plays the system haptic when an
// <input type=checkbox switch> is toggled through its <label>, so a hidden one is clicked inside the visitor's own
// tap (added to <head>, display:none, aria-hidden, tabindex -1, then removed: no focus, scroll or announcement,
// and its click / change events stop at the label so no page listener sees them). Elsewhere it does nothing.
// It stores nothing and sends nothing. The iPhone's own Settings > Sounds & Haptics > System Haptics switch
// turns the iOS one off; reduced motion is not read (a haptic is not motion).
const HAPTIC_MS = { tap: 8, pick: 12 };
function haptic(kind = "tap") {
  try {
    if (!matchMedia("(pointer: coarse)").matches) return;
    if (typeof navigator.vibrate === "function") { navigator.vibrate(HAPTIC_MS[kind] || 8); return; }
    const l = document.createElement("label"), i = document.createElement("input");
    l.setAttribute("aria-hidden", "true"); l.style.display = "none";
    i.type = "checkbox"; i.setAttribute("switch", ""); i.tabIndex = -1;
    const stop = e => e.stopPropagation();
    for (const t of ["click", "change", "input"]) l.addEventListener(t, stop);
    l.appendChild(i); document.head.appendChild(l);
    l.click(); l.remove();
  } catch (_) { /* no haptics here */ }
}
// [selector, kind]; a control already selected, or disabled, does not buzz
const HAPTIC_ON = [
  [".tabs a[data-tab]", "tap"],                                   // top-bar sections
  [".ho-tl [role=tab], .ho-tl a, .mj-stabs a, .mj-pst a, .mc-st a", "tap"], // matchup / tournament / Stats / Major / Matches tabs
  ["[data-bo], #exSwap, [data-eswap]", "tap"],                     // Bo1 / Bo3 / Bo5 and swap
  ["[data-mjdlg-pick], [data-mjpick], [data-mjx]", "pick"],        // Pick'Em picks, a bracket match
  ["a[href^='#m-']", "tap"],                                       // open a match
  ["#tosAgree", "pick"],
];
document.addEventListener("click", e => {
  if (!e.detail || !e.target.closest) return;
  for (const [sel, kind] of HAPTIC_ON) {
    const el = e.target.closest(sel);
    if (!el) continue;
    if (el.disabled || el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-current") === "page"
        || (el.dataset.bo && el.getAttribute("aria-pressed") === "true")) return;
    haptic(kind); return;
  }
}, true);
