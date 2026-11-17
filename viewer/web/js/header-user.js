/* ---------------- header: alerts (bell) and this browser's follows (avatar) ----------------
   No accounts: the bell shows the alert set-up from Alert settings and the next matches for the
   followed teams and tournaments; the avatar lists the followed tournaments, kept in this
   browser only. */
function followedSoon() {
  const al = (window.FO_ALERTS && window.FO_ALERTS.load()) || { teams: [] };
  const teams = new Set(al.teams || []);
  const keyOf = m => (m.day || "") + (m.when || "");
  const list = Object.values(MATCH).filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2) && !m.finished && m.day && m.day >= daysBefore(DATA.as_of, 1)
    && (teams.has(m.t1) || teams.has(m.t2) || FAVS.has(m.ev))).sort((x, y) => keyOf(x).localeCompare(keyOf(y)));
  return { al, teams: [...teams], list };
}
/* profile page (#user): no accounts, so this is what this browser keeps: alert set-up and followed tournaments */
function viewUser() {
  const { al, teams, list } = followedSoon();
  const how = [al.browser ? "browser notifications" : "", al.discord ? "Discord" : ""].filter(Boolean).join(" and ");
  const status = teams.length
    ? `Reminders for <b>${teams.map(esc).join(", ")}</b>${how ? `, ${al.lead} minutes before, by ${esc(how)}.` : ". Choose how to be told in alert settings."}`
    : `No team alerts yet. Follow teams in alert settings to get a reminder before they play.`;
  const soon = list.slice(0, 8).map(m => `<li><a href="#m-${m.id}"><span class="plogos">${logo(m.t1, "sm")}${logo(m.t2, "sm")}</span>
    <span class="pm"><b>${esc(m.t1)} vs ${esc(m.t2)}</b><span>${esc(dayTime(m))}, ${esc(shortEv(EV_BY[m.ev].name))}</span></span>${HI.next}</a></li>`).join("");
  const evs = [...FAVS].map(s => EV_BY[s]).filter(Boolean);
  const rows = evs.map(e => `<li><span class="prow">${evImg(e, "pev")}<a class="pm" href="#e-${e.slug}"><b>${esc(e.name)}</b><span>${esc(span(e.start, e.end))}</span></a>${favBtn(e)}</span></li>`).join("");
  return `<div class="rk us">${pageHead("Profile")}
    <section class="ho-p"><div class="ho-h">${ICON.user}<div><h2>This browser</h2><p>No account needed. What you follow is saved on this device only.</p></div></div>
      <div class="pbtns"><button type="button" class="btn acc" data-alset="al">Alert settings</button></div></section>
    <section class="ho-p"><div class="ho-h">${MC_I.pad}<div><h2>Simulate</h2><p>Call the coming week's matches yourself and see how you do against the model.</p></div></div>
      ${(() => { const ids = Object.keys(PICKS), open = ids.filter(id => MATCH[id] && !MATCH[id].finished).length;
        return `<p>${ids.length ? `${plural(ids.length, "pick")} made${open ? `, ${open} still to play` : ""}. Picks are kept in this browser.` : "No picks yet."}</p>`; })()}
      <div class="pbtns"><a class="btn acc" href="#simulate">Open Simulate</a></div></section>
    <section class="ho-p"><div class="ho-h">${HI.clock}<div><h2>Alerts</h2><p>${status}</p></div></div>
      <h3>Next for what you follow</h3>
      ${soon ? `<ul>${soon}</ul>` : `<p>Nothing coming up for the teams and tournaments you follow.</p>`}</section>
    <section class="ho-p"><div class="ho-h">${HI.bars}<div><h2>Followed tournaments <small>${evs.length}</small></h2><p>Use the star on a Coming up match to follow its tournament.</p></div></div>
      ${rows ? `<ul>${rows}</ul>` : `<p>None yet.</p>`}
      <div class="pbtns"><button type="button" class="btn" data-clearfavs="1"${FAVS.size ? "" : " disabled"}>Clear follows</button></div></section>
    <section class="ho-p"><div class="ho-h">${HI.spark}<div><h2>Beta</h2><p>${BETA.key ? "This browser has a beta key." : "For invited testers only: enter the beta key you were given."}</p></div></div>
      <div class="pbtns"><a class="btn" href="#beta">Open beta</a></div></section>
  </div>`;
}
document.addEventListener("click", e => {
  if (!e.target.closest || !e.target.closest(".us")) return;
  const t = e.target.closest("[data-alset]");
  if (t) { if (window.FO_ALERTS) window.FO_ALERTS.open(t.dataset.alset); return; }
  if (e.target.closest("[data-clearfavs]")) { FAVS.clear(); saveFavs(); rerender(); }
});

