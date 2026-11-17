/* ---------------- fresh data ----------------
   An open tab never keeps showing old numbers: every 3 minutes, and whenever the tab comes
   back into view, the page compares its own data_hash with the deployed status.json.
   When a newer build is live: a hidden tab reloads as soon as it is shown again (one hidden for over a
   minute, or restored from the back-forward cache, checks first); a visible one gets a "New results are in"
   bar with a Refresh button (never a surprise reload). A lazy file gone with the last build (lazyGet) checks
   at once, and an open Major matchup, whose modal hides the bar, says the page is out of date. */
(() => {
  let newer = null, hidAt = 0;
  async function check() {
    if (newer) return;
    try {
      const r = await fetch("status.json?ts=" + Date.now(), { cache: "no-store" });
      if (!r.ok) return;
      const st = await r.json();
      if (st.data_hash && META.data_hash && st.data_hash !== META.data_hash) {
        newer = st; STALE.on = true;
        if (!document.hidden) bar(st);
        const md = document.getElementById("mjDlg");
        if (md && md.open) mjbAfter();
        else if (/^#major(\.|$)/.test(location.hash)) rerender();   // an empty stage becomes the refresh note
      }
    } catch (_) { /* offline or no status file: keep what we have */ }
  }
  freshNow = check;
  const checkThenReload = () => check().then(() => { if (newer) location.reload(); });
  function bar(st) {
    if (document.getElementById("freshBar")) return;
    const d = document.createElement("div");
    d.id = "freshBar"; d.className = "freshbar"; d.setAttribute("role", "status");
    d.innerHTML = `<span>New results are in${st.data_through ? `, through ${esc(fmtDate(st.data_through))}` : ""}.</span><button type="button" class="btn acc">Refresh</button>`;
    d.querySelector("button").addEventListener("click", () => location.reload());
    document.body.appendChild(d);
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { hidAt = Date.now(); return; }
    if (newer) location.reload();
    else if (hidAt && Date.now() - hidAt > 60000) checkThenReload();
    else check();
  });
  addEventListener("pageshow", ev => { if (ev.persisted) checkThenReload(); });
  setTimeout(check, 20000);
  setInterval(() => { if (!document.hidden) check(); }, 180000);
})();

/* Undo toast: a change made at once, with a few seconds to take it back (one at a time) */
function undoToast(msg, undo) {
  const old = document.getElementById("undoBar");
  if (old) old.remove();
  const d = document.createElement("div");
  d.id = "undoBar"; d.className = "freshbar undobar"; d.setAttribute("role", "status");
  if (document.getElementById("freshBar")) d.classList.add("up");
  d.innerHTML = `<span>${esc(msg)}</span><button type="button" class="btn acc">Undo</button>`;
  const t = setTimeout(() => d.remove(), 7000);
  d.querySelector("button").addEventListener("click", () => { clearTimeout(t); d.remove(); undo(); });
  document.body.appendChild(d);
}

/* footer strip: the real build time and the last result date from the bundle */
(() => {
  const up = new Date(META.generated_at);
  const upTxt = isNaN(up) ? String(META.generated_at) : `${MONTHS[up.getMonth()]} ${up.getDate()}, ${up.getFullYear()} ${up.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} ${tz(META.generated_at)}`;
  $("#siteFoot").innerHTML = `<div class="sf-in"><span>Analytics &amp; Prediction Engine</span>
    <span class="sf-sep" aria-hidden="true"></span><span title="When this page's data was built">Updated ${esc(upTxt)}</span>
    <span class="sf-tag">Better data / Sharper calls</span>
    <span class="sf-sep" aria-hidden="true"></span><button type="button" class="sf-tos" data-tos aria-haspopup="dialog">Terms of Service</button>
    <button type="button" class="sf-tos" data-privacy aria-haspopup="dialog">Privacy Policy</button></div>`;
})();

/* the Terms of Service and Privacy Policy popups: open from the footer links (any [data-tos] /
   [data-privacy]) every time; a link inside one document closes it and opens the other */
(() => {
  const d = $("#tosDlg"), pv = $("#privDlg");
  if (!d) return;
  document.addEventListener("click", e => {
    const t = e.target.closest("[data-tos], [data-privacy]");
    if (!t) return;
    const dlg = t.hasAttribute("data-privacy") ? pv : d;
    if (!dlg) return;
    e.preventDefault();
    if (dlg.open) return;
    for (const x of [d, pv]) if (x && x.open && x !== dlg) x.close();
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    const b = dlg.querySelector(".tos-b");
    if (b) { b.scrollTop = 0; b.focus({ preventScroll: true }); }   // focused for keyboard scrolling; no outline
  });
  for (const x of [d, pv]) if (x) x.addEventListener("click", e => { if (e.target === x) x.close(); });
  // the acceptance (clickwrap): shown on every visit until "Agree" for this version of the Terms
  const TOS_VERSION = "2026-11-10", bar = $("#tosBar");
  // kept per device: localStorage, with a one-year cookie as the fallback when storage is blocked
  const cookie = () => (document.cookie.match(/(?:^|; )faceoff_tos=([^;]*)/) || [])[1] || null;
  let seen = null;
  try { seen = localStorage.getItem("faceoff.tos"); } catch (_) { /* blocked: the cookie below */ }
  if (bar && seen !== TOS_VERSION && cookie() !== TOS_VERSION) bar.hidden = false;
  $("#tosAgree")?.addEventListener("click", () => {
    try { localStorage.setItem("faceoff.tos", TOS_VERSION); } catch (_) { /* not kept */ }
    try { document.cookie = `faceoff_tos=${TOS_VERSION}; max-age=31536000; path=/; SameSite=Lax`; } catch (_) { /* not kept */ }
    bar.hidden = true;
  });
})();

