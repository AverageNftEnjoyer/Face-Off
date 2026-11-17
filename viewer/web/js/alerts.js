/* ---------------- alert settings and the webhook vault ----------------
   Everything runs in the visitor's browser; this site has no server and sees none of it.
   The one secret, the Discord webhook, is never stored as plain text: it is sealed with
   AES-GCM through the browser's Web Crypto. By default the encryption key is a
   non-extractable key kept in IndexedDB on this device; with a passphrase it is derived from
   the passphrase (PBKDF2, 310,000 rounds) and nothing on the device can open it without it.
   The browser AI chat that used the visitor's own API key was removed on 2026-10-27; on load
   this deletes what it left in the browser: its settings key and any API key in the vault. */
(() => {
  const AL_KEY = "faceoff.alerts.v1", VAULT_KEY = "faceoff.vault.v1";
  const OLD_AI_KEY = "faceoff.ai.v1";   // the removed chat's settings; an early version kept the API key here in plain text
  const AL_DEF = { teams: [], lead: 15, results: true, browser: false, discord: false, seen: {}, sent: {}, primed: false };
  const DISCORD_RE = /^https:\/\/(?:ptb\.|canary\.)?discord(?:app)?\.com\/api\/webhooks\//;
  const el = id => document.getElementById(id);

  /* ---------- plain settings (no secrets) ---------- */
  const readStore = (area, key) => { try { return JSON.parse(window[area].getItem(key) || "null"); } catch { return null; } };
  const alLoad = () => ({ ...AL_DEF, ...(readStore("localStorage", AL_KEY) || {}) });
  const alSave = a => { const { discord, ...rest } = a; try { localStorage.setItem(AL_KEY, JSON.stringify({ ...rest, discord: !!discord })); } catch { /* ignore */ } };

  /* ---------- the vault: AES-GCM sealed webhook ---------- */
  const enc = new TextEncoder(), dec = new TextDecoder();
  const b64 = u8 => btoa(String.fromCharCode(...u8));
  const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const cryptoOk = () => !!(window.isSecureContext && window.crypto && crypto.subtle && window.indexedDB);
  let secrets = { webhook: "" };            // opened secrets, in memory only
  let sessionPass = "";                     // the passphrase while the page is open, never stored
  let vaultMode = "none";                   // none | device | pass
  let locked = false;                       // a passphrase vault that has not been opened yet

  function idb() {
    return new Promise((res, rej) => {
      const r = indexedDB.open("faceoff-vault", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("k");
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    });
  }
  async function deviceKey(create) {
    const db = await idb();
    const got = await new Promise((res, rej) => { const q = db.transaction("k").objectStore("k").get("device"); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
    if (got || !create) { db.close(); return got || null; }
    const k = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
    await new Promise((res, rej) => { const t = db.transaction("k", "readwrite"); t.objectStore("k").put(k, "device"); t.oncomplete = res; t.onerror = () => rej(t.error); });
    db.close();
    return k;
  }
  async function passKey(pass, salt) {
    const base = await crypto.subtle.importKey("raw", enc.encode(pass), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", salt, iterations: 310000, hash: "SHA-256" }, base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }
  const vaultBlob = () => readStore("localStorage", VAULT_KEY) || readStore("sessionStorage", VAULT_KEY);
  function vaultWipe() { try { localStorage.removeItem(VAULT_KEY); sessionStorage.removeItem(VAULT_KEY); } catch { /* ignore */ } }
  // no secret left: drop the sealed blob and the device key that opened it
  function vaultForget() {
    vaultWipe();
    if (cryptoOk()) { try { indexedDB.deleteDatabase("faceoff-vault"); } catch { /* ignore */ } }
    secrets = { webhook: "" }; sessionPass = ""; vaultMode = "none"; locked = false;
  }
  async function seal(obj, pass) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const blob = { v: 1, mode: pass ? "pass" : "device", iv: b64(iv) };
    let key;
    if (pass) { const salt = crypto.getRandomValues(new Uint8Array(16)); blob.salt = b64(salt); key = await passKey(pass, salt); }
    else key = await deviceKey(true);
    blob.ct = b64(new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, enc.encode(JSON.stringify(obj)))));
    try { localStorage.setItem(VAULT_KEY, JSON.stringify(blob)); sessionStorage.removeItem(VAULT_KEY); } catch { /* ignore */ }
  }
  async function openBlob(blob, pass) {
    const key = blob.mode === "pass" ? await passKey(pass, unb64(blob.salt)) : await deviceKey(false);
    if (!key) throw new Error("no device key");
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(blob.iv) }, key, unb64(blob.ct));
    return JSON.parse(dec.decode(plain));
  }
  // keeps only the webhook from an opened vault; one sealed by the removed chat may also hold
  // an API key, so it is sealed again without it
  async function takeOpened(o, pass) {
    secrets = { webhook: o && typeof o.webhook === "string" ? o.webhook : "" };
    if (o && "key" in o && secrets.webhook) { try { await seal(secrets, pass); } catch { /* left as it was */ } }
  }
  async function vaultInit() {
    // the removed chat's settings, plain-text API key included: delete them
    try { localStorage.removeItem(OLD_AI_KEY); sessionStorage.removeItem(OLD_AI_KEY); } catch { /* ignore */ }
    const oldAl = readStore("localStorage", AL_KEY);
    // one-time move of a webhook saved as plain text by an earlier version
    const legacyHook = oldAl && typeof oldAl.discord === "string" ? oldAl.discord : "";
    let blob = vaultBlob();
    // the vault holds a webhook only while Discord alerts are on; otherwise all it can hold is an old API key
    if (blob && !(oldAl && oldAl.discord)) { vaultForget(); blob = null; }
    vaultMode = blob ? blob.mode : "none";
    if (blob && cryptoOk()) {
      if (blob.mode === "pass") locked = true;
      else { try { await takeOpened(await openBlob(blob), ""); } catch { vaultWipe(); vaultMode = "none"; } }
    }
    if (legacyHook && cryptoOk() && !locked) {
      secrets = { webhook: secrets.webhook || legacyHook };
      try { await seal(secrets, ""); vaultMode = "device"; alSave({ ...AL_DEF, ...oldAl }); } catch { /* leave it as it was */ }
    }
  }
  async function unlockWith(pass) {
    const blob = vaultBlob();
    if (!blob) return false;
    let o;
    try { o = await openBlob(blob, pass); } catch { return false; }
    sessionPass = pass; locked = false;
    await takeOpened(o, pass);
    return true;
  }
  // asks for the passphrase when the vault is locked; resolves true once the webhook is open
  function promptUnlock() {
    return new Promise(resolve => {
      const d = el("unlockDlg"), input = el("unlockPass"), msg = el("unlockMsg");
      input.value = ""; msg.textContent = ""; msg.className = "st msg";
      let done = false;
      const finish = ok => { if (done) return; done = true; d.removeEventListener("close", onClose); if (d.open) d.close(); resolve(ok); };
      const onClose = () => finish(!locked);
      d.addEventListener("close", onClose);
      el("unlockForm").onsubmit = async e => {
        e.preventDefault();
        msg.textContent = "Checking…";
        if (await unlockWith(input.value)) finish(true);
        else { msg.textContent = "That passphrase did not open it."; msg.className = "st msg bad"; input.select(); }
      };
      el("unlockCancel").onclick = () => finish(false);
      d.showModal();
      input.focus();
    });
  }

  /* ---------- team names for the follow box ---------- */
  const norm = s => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  let NAMES = null;
  function nameIndex() {
    if (NAMES) return NAMES;
    NAMES = [];
    for (const t of Object.keys(T)) {
      const full = norm(t), short = full.replace(/^team /, "");
      for (const k of new Set([full, short])) if (k.length >= 2) NAMES.push([k, t]);
    }
    NAMES.sort((a, b) => b[0].length - a[0].length);
    return NAMES;
  }
  const PC = x => (x * 100).toFixed(1) + "%";

  /* ---------- settings dialog ---------- */
  const dlg = el("setDlg");
  let draftTeams = [], wipeArmed = false;
  const say = (text, kind) => { const n = el("setStatus"); n.textContent = text; n.className = "st msg" + (kind ? " " + kind : ""); };
  function paintChips() {
    el("alChips").innerHTML = draftTeams.map(t => `<button type="button" class="chip" data-rm="${esc(t)}" title="Stop following ${esc(t)}">${esc(t)} &times;</button>`).join("");
  }
  function paintHookState() {
    const n = el("hookSt");
    if (!cryptoOk()) { n.textContent = "Encryption is unavailable here, so the webhook is kept for this visit only."; n.className = "st bad"; }
    else if (locked) { n.textContent = "Locked with your passphrase."; n.className = "st"; }
    else if (secrets.webhook) { n.textContent = vaultMode === "pass" ? "Saved, encrypted with your passphrase." : "Saved, encrypted on this device."; n.className = "st ok"; }
    else { n.textContent = ""; n.className = "st"; }
  }
  function syncHookRow() {
    const on = el("alDiscordOn").checked;
    el("hookRow").hidden = !on; el("lockRow").hidden = !on;
    el("passRow").hidden = !(on && el("alLock").checked);
  }
  async function openSettings() {
    if (locked && !(await promptUnlock())) return;
    const a = alLoad();
    draftTeams = [...a.teams];
    el("alLead").value = a.lead;
    el("alResults").checked = !!a.results;
    el("alBrowser").checked = !!a.browser && "Notification" in window && Notification.permission === "granted";
    el("alBrowserNote").textContent = !("Notification" in window) ? "not supported" : Notification.permission === "denied" ? "blocked in the browser" : "";
    el("alDiscordOn").checked = !!(a.discord && secrets.webhook);
    el("alDiscord").value = secrets.webhook;
    el("alLock").checked = vaultMode === "pass"; el("alPass").value = ""; syncHookRow();
    el("alTeams").innerHTML = Object.keys(T).sort().map(t => `<option value="${esc(t)}"></option>`).join("");
    el("alTestNote").textContent = ""; say("");
    wipeArmed = false; el("setWipe").textContent = "Clear saved data"; el("setWipe").classList.remove("armed");
    paintHookState(); paintChips();
    if (!dlg.open) dlg.showModal();
  }
  function addTeamFromField() {
    const v = el("alAdd").value.trim();
    if (!v) return;
    const hit = Object.keys(T).find(t => norm(t) === norm(v)) || (nameIndex().find(([k]) => k === norm(v)) || [])[1];
    if (!hit) { say(`No team called "${v}" in the data.`, "bad"); return; }
    if (!draftTeams.includes(hit)) draftTeams.push(hit);
    el("alAdd").value = ""; say(""); paintChips();
  }
  el("alAdd").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); addTeamFromField(); } });
  el("alAdd").addEventListener("change", addTeamFromField);
  el("alChips").addEventListener("click", e => {
    const b = e.target.closest("[data-rm]");
    if (b) { draftTeams = draftTeams.filter(t => t !== b.dataset.rm); paintChips(); }
  });
  el("alLock").addEventListener("change", () => { syncHookRow(); if (el("alLock").checked) el("alPass").focus(); });
  el("alDiscordOn").addEventListener("change", () => { syncHookRow(); if (el("alDiscordOn").checked) el("alDiscord").focus(); });
  el("setWipe").addEventListener("click", () => {
    if (!wipeArmed) { wipeArmed = true; el("setWipe").textContent = "Click again to clear everything"; el("setWipe").classList.add("armed"); return; }
    for (const k of [AL_KEY, OLD_AI_KEY]) { try { localStorage.removeItem(k); sessionStorage.removeItem(k); } catch { /* ignore */ } }
    vaultForget();
    startAlerts();
    wipeArmed = false; el("setWipe").textContent = "Clear saved data"; el("setWipe").classList.remove("armed");
    openSettings();
    say("Everything saved on this device was removed.", "ok");
  });
  const closeSettings = () => { if (dlg.open) dlg.close(); };
  el("setX").addEventListener("click", closeSettings);
  el("setCancel").addEventListener("click", closeSettings);
  dlg.addEventListener("click", e => { if (e.target === dlg) closeSettings(); });
  el("unlockDlg").addEventListener("click", e => { if (e.target === el("unlockDlg")) el("unlockCancel").click(); });
  el("setForm").addEventListener("submit", async e => {
    e.preventDefault();
    const useHook = el("alDiscordOn").checked, hook = el("alDiscord").value.trim();
    if (useHook && !DISCORD_RE.test(hook)) { say("That is not a Discord webhook URL.", "bad"); return; }
    const wantLock = useHook && el("alLock").checked;
    const pass = wantLock ? (el("alPass").value || sessionPass) : "";
    if (wantLock && !pass) { say("Enter a passphrase, or untick the lock.", "bad"); el("alPass").focus(); return; }
    secrets = { webhook: useHook ? hook : "" };
    if (!secrets.webhook) { vaultWipe(); vaultMode = "none"; sessionPass = ""; }
    else if (cryptoOk()) {
      try { await seal(secrets, pass); vaultMode = pass ? "pass" : "device"; sessionPass = pass; locked = false; }
      catch { say("Could not encrypt on this device, so the webhook was not saved.", "bad"); return; }
    } else vaultMode = "none";
    let wantBrowser = el("alBrowser").checked;
    if (wantBrowser && "Notification" in window && Notification.permission === "default") {
      try { await Notification.requestPermission(); } catch { /* ignore */ }
    }
    if (wantBrowser && !("Notification" in window && Notification.permission === "granted")) wantBrowser = false;
    alSave({ ...alLoad(), teams: draftTeams, lead: Math.max(0, Math.min(180, +el("alLead").value || 0)),
      results: el("alResults").checked, browser: wantBrowser, discord: !!secrets.webhook });
    paintHookState(); say("Saved.", "ok");
    startAlerts();
    setTimeout(closeSettings, 400);
  });
  // the header bell and the profile page read the alert set-up and open these settings
  window.FO_ALERTS = { load: alLoad, toggle: n => { const a = alLoad(), ts = new Set(a.teams || []); if (ts.has(n)) ts.delete(n); else ts.add(n); alSave({ ...a, teams: [...ts] }); }, open: async () => { await openSettings(); if (dlg.open) el("alAdd").focus(); } };

  /* ---------- alerts ---------- */
  async function deliver(a, hook, title, body) {
    const sent = [];
    if (a.browser && "Notification" in window && Notification.permission === "granted") {
      try { new Notification(title, { body, tag: title }); sent.push("browser"); } catch { /* ignore */ }
    }
    if (hook && DISCORD_RE.test(hook)) {
      try {
        const r = await fetch(hook, { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ content: `**${title}**\n${body}`, allowed_mentions: { parse: [] } }) });
        if (r.ok) sent.push("Discord");
      } catch { /* ignore */ }
    }
    return sent;
  }
  el("alTest").addEventListener("click", async () => {
    const hook = el("alDiscordOn").checked ? el("alDiscord").value.trim() : "";
    if (hook && !DISCORD_RE.test(hook)) { el("alTestNote").textContent = "Not a Discord webhook URL."; return; }
    let browser = el("alBrowser").checked;
    if (browser && "Notification" in window && Notification.permission === "default") {
      try { await Notification.requestPermission(); } catch { /* ignore */ }
    }
    browser = browser && "Notification" in window && Notification.permission === "granted";
    const sent = await deliver({ browser }, hook, "Faceoff test alert", "Alerts for your followed teams arrive like this.");
    el("alTestNote").textContent = sent.length ? "Sent via " + sent.join(" and ") + "." : "Nothing sent: pick a delivery method first.";
  });
  const alertsOn = a => a.teams.length && (a.browser || (a.discord && (secrets.webhook || locked)));
  async function checkReminders() {
    const a = alLoad();
    if (!alertsOn(a)) return;
    const now = Date.now();
    let changed = false;
    for (const m of Object.values(MATCH)) {
      if (m.finished || !m.t1 || !m.t2 || !m.when) continue;
      if (!a.teams.includes(m.t1) && !a.teams.includes(m.t2)) continue;
      const start = Date.parse(m.when);
      if (!(start > 0)) continue;
      const key = "r" + m.id;
      if (a.sent[key] || now < start - a.lead * 60000 || now > start + 10 * 60000) continue;
      a.sent[key] = now; changed = true;
      const mins = Math.max(0, Math.round((start - now) / 60000));
      const pred = m.pred ? decode(m.pred) : null;
      const pick = pred ? (() => { const p = pFor(pred, [1, 3, 5].includes(m.bo) ? m.bo : 3).p; return `. Model: ${p >= 0.5 ? m.t1 : m.t2} ${PC(Math.max(p, 1 - p))} to win`; })() : "";
      const ev = EV_BY[m.ev];
      await deliver(a, secrets.webhook, `${m.t1} vs ${m.t2} ${mins ? "starts in " + mins + " min" : "is starting"}`, `${ev ? ev.name + ", " : ""}${m.stage}${pick}`);
    }
    if (changed) alSave(a);
  }
  async function checkResults() {
    const a = alLoad();
    if (!alertsOn(a) || !a.results) return;
    let st;
    try {
      const r = await fetch("status.json?ts=" + Date.now(), { cache: "no-store" });
      if (!r.ok) return;
      st = await r.json();
    } catch { return; }
    const fresh = a.primed ? (st.results || []).filter(x => !a.seen[x.id]) : [];
    for (const x of st.results || []) a.seen[x.id] = 1;
    a.primed = true;
    const ids = Object.keys(a.seen);
    if (ids.length > 400) for (const k of ids.slice(0, ids.length - 400)) delete a.seen[k];
    alSave(a);
    for (const x of fresh) {
      if (!a.teams.includes(x.team_a) && !a.teams.includes(x.team_b)) continue;
      const loser = x.winner === x.team_a ? x.team_b : x.team_a;
      await deliver(a, secrets.webhook, `${x.winner} beat ${loser} ${x.series_score}`, `${x.event}${x.stage ? ", " + x.stage : ""}`);
    }
  }
  let alTimers = [];
  function startAlerts() {
    alTimers.forEach(clearInterval);
    alTimers = [];
    if (!alertsOn(alLoad())) return;
    checkReminders();
    alTimers.push(setInterval(checkReminders, 30000));
    checkResults();
    alTimers.push(setInterval(checkResults, 5 * 60000));
  }
  vaultInit().then(startAlerts);
})();

