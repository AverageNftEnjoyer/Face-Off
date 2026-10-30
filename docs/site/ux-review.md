# UX review: 20 UI tips against the Face-Off site

Date: 2026-10-29. Line numbers refer to `viewer/template.html` at commit `83b76e6`; they will drift as the template changes.
Each section was researched on its own (web research + a read of the template). Some agents cited well-known sources
(MDN, web.dev, Stripe, WebKit) from memory without opening them; spot-check a link before relying on it.
Nothing here is implemented yet: this is the list to go through and decide on.

## Summary

| # | Tip | Fit | What is worth doing | Effort |
|---|-----|-----|---------------------|--------|
| 12 | Predictive back | **Done 2026-10-29** (fixed as bug 1). Was Partial: **bugs** | Restore scroll on Back; close open dialogs on `hashchange` (iPhone swipe-back leaves them open); let Android Back close the events picker / Record filter | S each |
| 14 | Safe area insets | **Done 2026-10-29** (fixed as bug 2). Was Partial: **bug** | The six `env(safe-area-inset-*)` uses do nothing: the viewport meta (line 5) lacks `viewport-fit=cover`. Add it, pad `--gut` and `.freshbar`, `100vh` → `dvh` on `.sdlg` | S |
| 10 | Swipe-to-dismiss sheets | **Done 2026-10-29** (chooser, Terms, Privacy as phone sheets; X kept; the chooser's Close button became an X) | Phone bottom sheets for the team chooser `#tDlg` and Terms/Privacy. Also: `#tDlg` has a text "Close" button (line 5394) that breaks the "X alone" rule | M |
| 1 | Skeleton loaders | **Done 2026-10-29** (team page, court, Overview, event Matchup) | Already on Notes (`.fx-sk`); add to the team page, which swaps to "Loading the team…" (line 7754), with a short delay. Remove the unused `.nx-sk` (2521-2527) | S-M |
| 13 | Hit slop | **Done 2026-10-29** (dialog X, followed-team chips, `.ho-chg` to ~44px on touch) | Raise three small targets: Settings followed-team chips (~20px, line 1543), dialog X (38px, 1500), `.ho-chg` (32px, 2055) | S |
| 11 | Interruptible animations | **Done 2026-10-30** (win bars glide; loading placeholders stay up and keep their pulse across re-renders; the `.reveal` map cards on a finished match's Results tab enter once and a tap does not replay them) | Win bars (`animateBars`, 4904-4919) jump back to 50% on re-render instead of gliding from the old value | S |
| 5 | Undo toasts | Partial | Replace the native `confirm()` on "Clear picks" (8494) with an undo toast; maybe "Reset filters" (8495) | S |
| 7 | Pre-rendering | **Done 2026-10-29** (warm team pages and Home's chooser on hover / focus / touch) | Warm JSON shards on link hover/focus (`ctxLoad` / `pairFile` / `simLoad` already dedupe), skip on `saveData` | S |
| 6 | Stale-while-revalidate | **Done 2026-10-29** (notes API); versioning `sim/` + `ctx/` deferred to HANDOFF item 9 | Add an SWR window to the notes API cache header (`api/notes_api.py` 59-60); give `sim/` and `ctx/` content-hashed names like `pairs/` | S |
| 3 | Command menu | **Done 2026-10-30** (Tournaments and Go-to groups, empty-box list, no row highlight) | Ctrl+K search exists; add "Go to / Actions" and Tournaments groups and an empty-query list (~40 lines) | S |
| 9 | View transitions | **Done 2026-10-29** (page changes cross-fade, header still) | Optional cross-fade on `route()` inside `go()` (9100); polish only | S |
| 8 | BlurHash placeholders | **Done 2026-10-29** as a colour tint: map tiles show the map's average colour while the picture loads (`data/raw/media/maps/tints.json`); banners already had their logo colour | Only a CSS dominant-colour background on map tiles (`mapBg`, 4562) and event banners (reuse `IMG.evcolor`) | S |
| 17 | Balanced headlines | **Already done** (nothing added) | `h1-h3` balanced (line 89); optionally `.tz-ttl b` and `text-wrap: pretty` on short paragraphs | S |
| 4 | Shortcut hints | Already done | Add `aria-keyshortcuts` to `#q` / `#qOpen` | S |
| 16 | Tabular numbers | **Already done** (nothing added) | Saira has `tnum`; `body` already sets `tabular-nums` (line 83). Nothing needed | - |
| 18 | Continuous corners | **Won't do** (2026-10-30: corners too small to see, no Safari support). Was Low | Radii are mostly 2-8px; `corner-shape` is Chrome-only. Optional `@supports` on large panels at most | S |
| 20 | Amazon safe triangle | **Not needed now** (2026-10-30: every menu opens on click; keep for a future hover menu). Was Low | No hover-opened menus today; keep in reserve | - |
| 2 | Optimistic updates | **Later (with accounts)**; in `docs/security/README.md` | Every action is already a synchronous localStorage write; revisit when accounts move state to a server | Later |
| 15 | One-time code autofill | **Later (with accounts)**; in `docs/security/README.md` | For the planned 6-digit email code: one `autocomplete="one-time-code"` input + origin-bound line in the email | Later |
| 19 | Idempotency keys | **Later (with accounts)**; in `docs/security/README.md` | No state-changing requests today; needed with payments / Ask mode (header goes into `header_trust.ALLOWED_HEADERS`) | Later |

## Suggested order

1. **Fix the bugs:** Back behaviour (#12), safe-area insets (#14), the "Close" button in `#tDlg` (#10). **Done 2026-10-29.**
2. **Small wins in one pass:** tap targets (#13), win bars (#11), team-page skeleton (#1), undo on Clear picks (#5), `aria-keyshortcuts` (#4). **Done 2026-10-29.**
3. **Bigger polish, decide one by one:** phone bottom sheets (#10), hover prefetch (#7), command-menu groups (#3), view transitions (#9), SWR / hashed `sim/` + `ctx/` (#6).
4. **Park:** #2, #8, #15, #16, #17, #18, #19, #20.

**Status 2026-10-30: review complete.** Done: #1, #3 (hover fix only), #4, #5, #6, #7, #8, #9, #10, #11, #12, #13, #14. Already done before the review: #16, #17. Later with accounts (`docs/security/README.md`): #2, #15, #19. Won't do: #18. Not needed now: #20. #3 finished 2026-10-30. Open: `sim/` + `ctx/` versioning (HANDOFF item 9).

---

## 1. Skeleton loaders
**What it is** – A placeholder that draws the shape of content still loading (grey bars for text lines, blocks for images or charts) in the place the real content will appear. It may be static, pulse, or "shimmer". Luke Wroblewski popularised it around 2013 as an alternative to spinners, and it has since become standard on Facebook, LinkedIn and YouTube. When the data arrives, the skeleton is swapped for the real content.

**Why it helps** – The visitor sees the layout straight away and knows what is coming and where, so the page feels further along than it would with a spinner or "Loading…" text. Because the placeholder reserves the final size, the page does not jump when the content arrives (lower CLS). The evidence is mixed. NN/g says skeletons are unnecessary for waits under about 1 s and do not replace making things faster. A 2017 Viget test found a skeleton made the wait *feel longer* than a plain spinner. A skeleton helps only when it matches the real layout and the wait is long enough to notice.

**How it's built on the web** – Plain HTML and CSS work: empty elements with fixed heights, a muted background, and an optional `@keyframes` opacity pulse or moving gradient. Mark the container `aria-busy="true"`, hide the bars from screen readers, and gate the animation behind `prefers-reduced-motion`. Every browser supports this. One common refinement is to show the skeleton only after about 200–300 ms, so fast loads never flash it.
```css
.sk i { display:block; height:.9rem; border-radius:4px; background:var(--raise); }
.sk i:nth-child(2n) { width:64%; }
@media (prefers-reduced-motion: no-preference) {
  .sk i { animation: skPulse 1.4s ease-in-out infinite; }
}
@keyframes skPulse { 50% { opacity:.45; } }
```
```html
<section aria-busy="true" aria-label="Facts, loading"><div class="sk" aria-hidden="true"><i></i><i></i><i></i></div></section>
```

**Fit for Face-Off** – **Partial (already done for Notes).** The Notes panels already use a skeleton:
- `notesSkeleton()` at `viewer/template.html:7049-7052` (`aria-busy`, aria-label "…, loading", 4 bars);
- the `.fx-sk` CSS at 2577-2581 (a pulse that only runs when reduced motion is off);
- it is used as the placeholder for lazy note slots (7215, 7244, 7248).

Every other lazy view still shows a one-line `<p class="empty">Loading…</p>`. Those loads are small same-origin JSON shards and usually finish in well under 1 s, so skeletons pay off only where the swap is big or the layout jumps.

**Where it could go**
- **Team page, 7754** (`Loading the team…`): this replaces the whole page with one sentence. A skeleton of the page header and 2–3 panels built from `.fx-sk` bars would stop the full-page jump. This is the strongest candidate.
- **Court bar, 5199** (`Loading the model's call…`): a grey bar the size of `.cbar .bar` would hold the court's height, so the controls do not move when the real bar animates in.
- **Simulation, 5635 and 5817** (`o.sim === "wait"`), and the **event Matchup tab, 6925** (`Loading the matchup…`): same idea, with a bar-shaped skeleton in place of the text.
- **Cleanup:** the `.nx-sk` and `nxShim` CSS at 2521-2527 appears unused (nothing renders `nx-sk`) and hard-codes `#232327`. Reuse `.fx-sk` everywhere instead of keeping two skeleton styles.

**Effort & risks** – **S.** It is CSS plus template strings, reusing `.fx-sk`.
- No CSP impact: no new scripts, no inline handlers, nothing from another site.
- Not a hover effect, so the hover rule does not apply.
- Byte cost is negligible against the 6 MB ceiling.

Risks:
- A skeleton that flashes for 50 ms on a fast load is worse than the text. Add a short delay, or keep it to the team page.
- A failed fetch must still fall through to the existing no-data message (a CLAUDE.md rule), never an endless skeleton.
- Keep `prefers-reduced-motion` respected, and keep a plain "Loading…" label for screen readers.

**Sources**
- https://www.nngroup.com/articles/skeleton-screens/
- https://www.viget.com/articles/a-bone-to-pick-with-skeleton-screens/
- https://timkadlec.com/remembers/2020/11/skeleton-screens/
- https://uxdesign.cc/what-you-should-know-about-skeleton-screens-a820c45a571a


---

## 2. Optimistic updates
**What it is** – The UI shows the result of a user's action (a star filled, a like counted, a message posted) right away, before the server has confirmed it. The request goes out in the background; on success nothing visibly changes, and on failure the UI rolls back to a snapshot and tells the user. The pattern grew out of real-time apps (Meteor's "latency compensation", Relay/Apollo optimistic responses). It is now built into frameworks such as React 19's `useOptimistic`.

**Why it helps** – Waiting on the network is hidden, so a tap feels instant (under about 100 ms) even on a slow phone connection. It removes spinners from small, frequent, low-stakes actions and keeps people moving.

**How it's built on the web** – This needs no special API, so it works in every browser. Take a snapshot, apply the change, send the request, and roll back if it fails. The guards that matter are a request sequence number, so a late answer to an old click can't overwrite a newer one, and a short notice on rollback that doesn't block the page.
```js
async function toggleFollow(id) {
  const prev = FOLLOWS.has(id), seq = ++SEQ[id] || (SEQ[id] = 1);
  setFollow(id, !prev); rerender();                  // show it now
  try {
    const r = await fetch("/api/follow", { method: "POST", body: JSON.stringify({ id, on: !prev }) });
    if (!r.ok) throw 0;
  } catch {
    if (SEQ[id] !== seq) return;                     // a newer click won
    setFollow(id, prev); rerender(); notice("Couldn't save. Try again.");
  }
}
```
Don't use it for destructive or high-stakes actions such as payments or deletes, or when the server's answer is hard to predict.

**Fit for Face-Off** – **Low (already instant by design).** Every user write on the site is saved in the browser only, with a synchronous `localStorage` write and an immediate `rerender()`. Nothing has to wait for a server, so there is no lag to hide:
- tournament follow star: `FAVS`/`saveFavs` (lines 5421-5433), click handler (9128-9133);
- "Follow team" on team pages (7544, 7787-7788 via `FO_ALERTS.toggle`, 9768);
- Pick'em winner and score calls (8451-8452, 8474-8477; the page itself says "nothing is sent anywhere", 8465);
- "Clear follows" (5906, 5915).

The only real network writes are the beta key check (`betaCheck`, 5924-5940), the Discord test or alert `POST` (`deliver`, 9771-9783), and alert settings saved after AES or PBKDF2 sealing (9742-9765). Each of these has an outcome the user needs to know: whether the key is valid, whether the message was delivered, whether encryption succeeded. Showing success before it happened would be a lie, and CLAUDE.md says the site must never claim what it doesn't do.

**Where it could go** – Nowhere today. It becomes relevant when the planned account system arrives (memory: accounts/security flag) and moves follows, Pick'em picks or alert teams to the server. At that point, the follow star (9128) and the Pick'em buttons (8475) are the right places for the snapshot, send and rollback pattern above, with the sequence guard and a quiet notice on failure. One small related change could be made now, at line 9765: closing the settings dialog 400 ms after "Saved." is a deliberate pause, and the dialog could close as soon as saving finishes. That is a polish change, not an optimistic update.

**Effort & risks** – Nothing to do now. Later, with accounts: **S** for each control. Risks: rapid toggles racing each other, a silent rollback, and the local copy drifting from the server. CSP is not a problem (it uses only a same-origin `fetch` and no inline handlers). A rollback notice must be plain text and must not use a "pill" toast style.

**Sources**
- [OpenReplay: Optimistic updates make apps faster](https://blog.openreplay.com/optimistic-updates-make-apps-faster/)
- [Optimistic UI rollback failure (out-of-order responses)](https://frontendddlab.vercel.app/optimistic-ui-rollback-failure)
- [Optimistic UI interaction guide (rollback with notice, no destructive actions)](https://camoa.github.io/dev-guides/js/interaction-craft/optimistic-ui)
- [Why I never use optimistic updates (counterpoint)](https://dev.to/criscmd/why-i-never-use-optimistic-updates-and-why-you-might-regret-it-too-4jem)


---

## 3. Command menu
**What it is** – A keyboard-summoned search box (Cmd+K on Mac, Ctrl+K elsewhere, often `/` too) that finds both *places* (pages, records) and *actions* (change a setting, open a dialog) in one list. It came from code editors (Sublime Text, VS Code's Ctrl+Shift+P) and spread to Linear, GitHub, Vercel, Slack and Raycast. The user types, arrow keys move, Enter runs, Escape closes.

**Why it helps** – Power users can reach any team, match or setting without touching the nav or scrolling. When each row shows its shortcut, people learn the shortcut and use it next time. It also keeps the header uncluttered. It is a speed-up, not a replacement for visible navigation: casual and phone visitors rarely know it exists.

**How it's built on the web** – No library needed. Use a `<dialog>` or a header popover holding an `<input role="combobox">` plus a `role="listbox"` of `role="option"` rows. DOM focus stays in the input and `aria-activedescendant` points at the highlighted row (WAI-ARIA APG combobox pattern). Support is universal (keydown, `<dialog>`, `scrollIntoView`). Things that go wrong: overriding Ctrl+K while focus is in a text field, colliding with the browser's own Ctrl+K (Chrome/Firefox address-bar search), opening while a dialog is up, and listing too many entries with no ranking.
```js
document.addEventListener("keydown", e => {
  const mod = IS_MAC ? e.metaKey : e.ctrlKey;
  if (!mod || e.key.toLowerCase() !== "k" || document.querySelector("dialog[open]")) return;
  e.preventDefault(); openSearch();
});
// commands sit in the same index as entities:
const CMDS = [{ k: "settings alerts", label: "Open alert settings", run: () => setDlg.showModal() }];
```

**Fit for Face-Off** – **Already done** for entities, **Partial** for commands. The header search already is a Cmd/Ctrl+K palette. It has a combobox with ARIA, grouped Teams / Players / Matches results, arrow, Enter and Escape keys, a `/` shortcut, a platform-aware `⌘ K` / `Ctrl K` hint, and it skips opening while a dialog is open. What it lacks is the "command" half (no actions, no tabs, no tournaments group) and anything useful on an empty query.

**Where it could go** (`viewer/template.html`)
- **L3993-4002** `#qwrap` / `#q` / `#qKey`: the existing palette. No markup change needed.
- **L9387-9407** `searchIndex()`: add a small static `CMDS` list: the five tabs (L3987-3991 `#home`, `#matches`, `#events`, `#rankings`, `#record`), "Alert settings" (`#setDlg`, L4019), "Privacy Policy" / "Terms" (`#privDlg` L4248, `#tosDlg` L4075) and "Your profile" (`#user`). Optionally add a **Tournaments** group built from `EV`, so an event can be opened directly instead of only being matched through its matches.
- **L9435-9452** `renderSearch()`: add a "Go to" / "Actions" group. On an empty query, show those plus the last few teams the visitor opened (only if a recents key is added; see risks).
- **L9468-9474** `goSearch()`: allow a `data-cmd` row that runs an action, alongside the `#hash` and HLTV-link rows.

**Effort & risks** – **S**. It is about 40 lines in one existing module and the data cost is nil, since everything comes from data already inlined. Risks:
- A recents list in `localStorage` is a new browser-storage key, so the Privacy Policy must be updated (CLAUDE.md).
- Ctrl+K already overrides the browser's address-bar shortcut. That is accepted today.
- `.qopt:hover { background: var(--raise) }` at L183 is a row-background hover. It sits awkwardly with the "no colour/row highlight" hover rule, so don't spread it to new rows. Keep the keyboard-selected style (inset accent bar, L184).
- Action rows that open dialogs must close the search first, because the Ctrl+K handler refuses to open while `dialog[open]` (L9526).
- On mobile the palette is reached through the `#qOpen` icon, so commands help phone users only a little.

**Sources**
- https://blog.superhuman.com/how-to-build-a-remarkable-command-palette/
- https://www.chameleon.io/patterns/cmd-k-search
- https://www.w3.org/WAI/ARIA/apg/patterns/combobox/examples/combobox-autocomplete-list/


---

## 4. Shortcut hints
**What it is** – A small visible label showing the key that triggers an action, set next to the control it triggers. The best-known example is the `Ctrl K` / `⌘ K` badge inside a search box. The pattern comes from desktop menus, which print the accelerator beside each item. Linear, GitHub, Slack and Vercel brought it to the web through their command palettes. GitHub and YouTube also add a `?` overlay that lists every shortcut.

**Why it helps** – People find the shortcut by seeing it, so they never have to read docs or guess. A regular visitor can jump to a team or match without reaching for the mouse. The hint also tells the visitor the search box is "global" and works from anywhere. It costs almost nothing visually, because it hides once the visitor starts typing.

**How it's built on the web** – A `<kbd>` element shows the hint and one `document` keydown listener runs it. The listener ignores keys typed into inputs or open dialogs. `aria-keyshortcuts` on the target control tells screen readers the shortcut exists. It is announce-only, so you still write the handler, and browser/AT support is uneven but harmless. Check the platform to show `⌘` or `Ctrl`, and never take over a native shortcut such as Ctrl C, Ctrl F or Ctrl L. Hide the hint on touch and narrow screens.
```html
<input id="q" type="search" aria-keyshortcuts="Control+K /">
<kbd class="qkey" id="qKey">Ctrl K</kbd>
<script>
if (IS_MAC) { qKey.textContent = "⌘ K"; q.setAttribute("aria-keyshortcuts", "Meta+K /"); }
</script>
```

**Fit for Face-Off** – **Already done** (for the one place it matters). Search already has a full version of the pattern:
- the `<kbd class="qkey" id="qKey">` badge (template.html:3998);
- styling at :161 and :1567, which hides the badge on focus or once text is typed (:162) and below 900px (:210);
- `/` opens search, except in fields or dialogs (:9514-9519);
- `IS_MAC` picks `⌘ K` or `Ctrl K` (:9521-9523);
- the Ctrl/⌘ K handler (:9524-9528).

The other keys on the page are standard widget keys: arrows/Home/End/Escape in the custom drop-downs (:8534-8549, :8612-8627) and arrow keys on the Home tab list (:9299-9307). Users expect those keys and they need no visible hint. The site is a read-mostly stats page with few actions that get repeated, so extra hints would add clutter without speeding much up.

**Where it could go** – Two small fixes to what already exists. Nothing new beyond these.
1. **Search input `#q` (:3997) and `#qOpen` (:3994)**: add `aria-keyshortcuts`. Set it statically to `"Control+K /"` and switch it to `"Meta+K /"` next to the `IS_MAC` line at :9522. Today, screen-reader users only learn about the shortcut from the `title` at :3998, and many screen readers don't read `title`.
2. **`/` is hidden**: it only appears in that tooltip. One option is the hint `Ctrl K · /`. A better one is to leave the badge as is, because one shortcut per hint keeps it clean.

A `?` shortcut-help dialog is **not** recommended. There are too few shortcuts to justify a new dialog, and it would need its own Escape/X handling.

**Effort & risks** – **S** (two attributes, about 3 lines of JS). No CLAUDE.md clash:
- no inline handlers, and the listeners already live in the CSP-hashed script;
- no hover effect (the `<kbd>` badge is static and has `pointer-events: none`);
- no page-size impact;
- no new storage, so no Privacy Policy change.

One thing to watch: any new single-key shortcut must keep the existing guard that skips `input, textarea, select, [contenteditable], dialog[open]` (:9517). Without it, typing in the chat or the alert field (:9720) would trigger the shortcut.

**Sources**
- [MDN: aria-keyshortcuts](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Attributes/aria-keyshortcuts)
- [MDN: `<kbd>` element](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/kbd)
- [BOIA: ARIA keyboard shortcuts, what to know](https://www.boia.org/blog/aria-keyboard-shortcuts-what-to-know)


---

## 5. Undo toasts
**What it is** – After a destructive action, the app does it right away and shows a small, short-lived message ("Picks cleared. Undo") instead of first asking "Are you sure?". The message stays for about 5 to 10 seconds. Clicking Undo restores the earlier state from a snapshot kept in memory. The pattern comes from Gmail's "Undo send" and Material Design's snackbar, and is often called "undo over confirm".

**Why it helps** – Confirmation dialogs get clicked through by habit, so they protect less than they seem to, and they slow down every user to guard against the rare mistake. An undo toast keeps the action to one click and still lets people recover from a mis-tap. That matters on phones, where mis-taps are common. The action is never blocked and nothing pops up over the page.

**How it's built on the web** – A single fixed `<div role="status" aria-live="polite" aria-atomic="true">` sits in the page. A `showUndo(msg, restore)` helper fills it, starts a timer, and hides it when the timer runs out. Before the destructive change, the caller takes a snapshot (`structuredClone`, supported everywhere since 2022). The live region works in all modern browsers. Pitfalls:
- Screen readers announce the text but not the button inside the region.
- Keyboard users need time to reach the button, so pause the timer on hover or focus and never go under about 5 s.
- Showing a new toast replaces the old one, so the old undo is lost.
- Never use it for actions that cannot be reversed.
```js
const ut = el("undoT"); let utTimer;
function showUndo(msg, restore) {
  ut.innerHTML = `<span>${esc(msg)}</span> <button type="button" class="lnk">Undo</button>`;
  ut.hidden = false; clearTimeout(utTimer);
  ut.querySelector("button").addEventListener("click", () => { restore(); ut.hidden = true; }, { once: true });
  utTimer = setTimeout(() => { ut.hidden = true; }, 8000);
}
// caller: const snap = structuredClone({PICKS, PSCORE}); clear(); showUndo("Picks cleared.", () => { Object.assign(PICKS, snap.PICKS); ... mxSave(); rerender(); });
```

**Fit for Face-Off** – **Partial.** The site has very few destructive actions, and everything a visitor changes lives in their own browser. Still, one spot uses the native `confirm()` box, which is exactly what this pattern replaces, and two others would gain from a safety net.

**Where it could go**
- **Clear picks (pick'em)**: `template.html:8494` runs `confirm("Clear all your pick'em picks…")` and then empties `PICKS` and `PSCORE`. This is the best fit. Drop the `confirm()`, snapshot both objects, clear them, then show "Picks cleared. Undo". The button is rendered at 8466.
- **Reset filters (Matches)**: `template.html:8495` overwrites `MX.f`, `MX.day` and `MX.pg` with no warning. A visitor who built up several filters loses them in one click. Snapshot the three values and offer "Filters reset. Undo". This is optional because the loss is small.
- **Unfollow (star)**: `template.html:9129-9133` toggles `FAVS`. The star is its own undo, so no toast is needed. A toast would help only if unfollowing ever made the row vanish from the current list (Home sorts follows first, 5452).
- **Clear saved data**: `template.html:9728-9736` already uses a two-click "arm" step and reports the result through `#setStatus` (`role="status"`, 4053). Keep it as is. An undo would mean keeping the webhook secret and the vault in memory after a wipe the user asked for, which goes against the point of wiping.
- **Removing alert chips**: `template.html:9722-9725` removes chips from a draft. Cancel already throws the draft away, so nothing is needed.

**Effort & risks** – **S.** One hidden `<div>`, about 10 lines of JS and a few lines of CSS, used in 1 or 2 places.
- **CSP**: fine, because it uses `addEventListener` and no inline handler.
- **Styling**: Undo must be a text button that changes colour or underlines on hover. No pill-shaped toast with a hover outline. The toast is not a dialog, so the "close from X only" rule does not apply, and it needs no Close button because it closes itself.
- **Layout**: on mobile, place it above the bottom edge and inside the safe area so it doesn't cover the footer.
- **Privacy Policy**: no change, since the snapshot lives only in memory and no new storage is added.
- **Page size**: the cost is negligible.

**Sources**
- https://scottohara.me/blog/2019/07/08/a-toast-to-a11y-toasts.html
- https://vercel.com/geist/toast
- https://skill-wiki.github.io/atom/frontend-design/pattern-undo-over-confirm
- https://bugzilla.mozilla.org/show_bug.cgi?id=1037650


---

## 6. Stale-while-revalidate
**What it is** – Show the copy you already have right away, then fetch a fresh copy in the background and swap it in (or offer it) when it arrives. On the HTTP side it is the `Cache-Control: max-age=N, stale-while-revalidate=M` directive: for M seconds after the response goes stale, a cache may serve it instantly while it revalidates in the background. On the client side it is the "SWR" pattern (render cached data, refetch, re-render) and the service-worker "stale-while-revalidate" strategy.

**Why it helps** – No spinner and no wait on repeat visits or tab switches: the visitor sees numbers at once and they quietly become current. It also hides a slow origin or a cold serverless function.

**How it's built on the web** – All modern browsers honour the directive in their HTTP cache (Chrome 75+, Firefox 68+, Safari 14+). Vercel's CDN supports it, but if only `Cache-Control` is set the CDN consumes `s-maxage`/`stale-while-revalidate` and strips them before the browser; set `Vercel-CDN-Cache-Control` separately to control the CDN and browser on their own. A `fetch(url, {cache: "no-cache"})` forces revalidation and skips SWR. Service workers can do it too, but they add a lifecycle, update bugs and a cache to clear on every deploy.
```
Cache-Control: public, max-age=60, stale-while-revalidate=600     (browser)
Vercel-CDN-Cache-Control: max-age=86400, stale-while-revalidate=604800  (CDN)
```

**Fit for Face-Off** – **Already done (Partial gaps).** The page already does SWR at page level: it paints from inlined data, then checks `status.json` and offers a refresh. The `pairs/` and `notes/` shards are content-hashed and `immutable`, so they never go stale and SWR adds nothing there. What's left is small: the lazy `sim/` and `ctx/` indexes, and the notes API's CDN cache.

**Where it could go**
- `viewer/template.html` 5976-6005 ("fresh data"): stale-while-revalidate for the whole page already. Paint stale, poll `status.json` (`no-store`, `vercel.json` 95-103) every 3 min and on `visibilitychange`, then show the "New results are in" bar. Keep it as it is: the bar is the right UX for a prediction site, and a silent swap would move numbers under the reader.
- `vercel.json` 73-81 (`max-age=0, must-revalidate` for everything outside `api/`) plus `simLoad`/`ctxLoad` at template 7431-7438 / 7453-7460 with `cache: "no-cache"`. `sim/index.json` and `ctx/index.json` use fixed names (5849, 7748), so each first open costs one conditional round trip. Two ways to improve it: content-hash them like `pairs/` with an index in `DATA` (better, and the CLAUDE.md lazy-data pattern), or add a short SWR window. SWR here has a real catch: a stale `sim/` file paired with a newer inlined page would show odds from two builds, which breaks "serving changes never change values". Prefer hashing.
- `api/notes_api.py` 59-60 (`CACHE_OK`, `CACHE_SHORT`): add `stale-while-revalidate` to the CDN value (e.g. `max-age=86400, stale-while-revalidate=604800`). A cold Python function then never blocks a facts panel. The URL already carries `v=` (template 7228), so new builds miss the cache cleanly.
- Service worker: nowhere. It adds risk with the CSP and stale deploys, and the page already works offline-ish with inlined data.

**Effort & risks** – S for the notes-API header (one constant). M to hash `sim/`/`ctx/` the way `pairs/` is. Risks: mixed-build data if SWR goes on unhashed shards; Vercel stripping SWR from the browser header unless the CDN header is set separately; `cache: "no-cache"` in the fetches overriding any SWR header. No CSP, page-size or hover conflict. Never apply it to `status.json` or `api/edge_api` (gated, `no-store` by rule).

**Sources**
- https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control#stale-while-revalidate
- https://web.dev/articles/stale-while-revalidate
- https://vercel.com/docs/headers/cache-control-headers
- https://swr.vercel.app/


---

## 7. Pre-rendering

**What it is** – Doing the work for the next screen before the visitor asks for it. Browsers offer it for whole documents through the Speculation Rules API (`<script type="speculationrules">` with `prefetch` or `prerender`, triggered eagerly or on hover/pointer-down). A single-page app gets the same effect by itself: when the visitor shows intent (hover, focus, touchstart on a link), it starts fetching the data the next view needs.

**Why it helps** – A hover lasts about 200-300 ms before the click. If the fetch starts then, the team, match or event page opens filled in, without the "Loading…" state. Taps on mobile get a smaller head start (touchstart to click is about 50-100 ms).

**How it's built on the web** – Speculation Rules work only in Chromium browsers (Chrome/Edge 109+, document rules and `eagerness` since 121). Firefox and Safari ignore them, which does no harm. They speculate *documents*, so a same-document `#hash` navigation gains nothing. The SPA version is a few lines of vanilla JS: one delegated `pointerover`/`focusin` listener and a short debounce. It should skip the work when `navigator.connection.saveData` is on or the connection is 2G.
```js
let hovT;
document.addEventListener("pointerover", e => {
  const a = e.target.closest('a[href^="#t-"]'); if (!a) return;
  clearTimeout(hovT);
  hovT = setTimeout(() => warmTeam(a.hash.slice(3)), 80);   // ctxLoad without the rerender
}, { passive: true });
```

**Fit for Face-Off** – **Partial.** Speculation Rules don't fit at all: every view is a `#hash` inside one document (`route()` at line 8883, `hashchange` at 9119). There is no second document to prerender, and the inline rules block would need its own CSP hash. Intent-prefetch of JSON shards fits well, though. The loaders already deduplicate with a got/wait cache: `pairFile`/`pairCode` (4715-4733), `simLoad` (7431), `ctxLoad` (7453), `nxGet` (7232). The shards are small, content-hashed and cached as immutable. A warm-up call is therefore safe and costs one small file, and the real view reuses the promise that is already in flight.

**Where it could go**
- **Team links** (`a.tlink`/`.cname` `href="#t-…"`, lines 4564, 5174-5176). On hover or focus, call the `ctxLoad("t:"+slug, "ctx/teams/<slug>.json")` that `viewTeam` makes at 7758. This gives the biggest win: team pages show "Loading the team…" today (7753).
- **Home matchup picker / compare.** When a team is chosen as side A, call `pairFile` for that team's shard (`pairCode` 4727) and `simLoad(sa.s, …)` (5851) before side B is picked.
- **Match / event links** (`#m-…` at 5459, 5480, 5567, 5596; `#e-…` at 5356). Warm `pairCode(e.slug, t1, …)` for the event grid so `matchupPred` (4743) never returns `undefined`.
- **Notes slot** (`nxSlotHtml`, 7247). The facts API could be warmed when its section scrolls near the viewport (IntersectionObserver), not on hover. It is an API call, so keep it to one per view.
- One change is needed: `pairFile`, `simLoad` and `ctxLoad` call `rerender()` when the file lands (4723, 7436, 7458). A prefetch made from the page that is already open would then redraw that page for nothing. Add a `quiet` flag, or rerender only when the current hash needs that key.

**Effort & risks** – **S** (about 30 lines, one listener). Risks:
- Wasted bandwidth on mobile: respect `saveData`, warm only on hover/focus/touchstart (never in bulk on visible links), and cap it at one shard per intent.
- "First paint makes zero fetches" holds, because nothing fires until the visitor interacts.
- No CSP change: the fetches are same-origin and already covered by `connect-src` (`build_viewer.csp_meta`). No new storage, so no Privacy Policy change.
- No serving-value change: the files are the same ones, fetched earlier.
- Analytics (`vaPage`) are not affected, since a page view is counted only on `hashchange`.

**Sources**
- https://developer.chrome.com/docs/web-platform/prerender-pages
- https://developer.mozilla.org/en-US/docs/Web/API/Speculation_Rules_API
- https://instant.page/
- https://web.dev/articles/speculative-loading


---

## 8. BlurHash placeholders
**What it is** – BlurHash (Wolt) encodes an image as a ~20-30 character string of DCT colour components. The page decodes it with JS into a tiny canvas (e.g. 32x32) that is stretched and shown as a blurry preview until the real image arrives. ThumbHash (Evan Wallace) does the same thing in about 25 bytes, keeps the aspect ratio and alpha, and gives more accurate colour. Cheaper alternatives are a dominant-colour `background-color`, a tiny inline LQIP (a 16px JPEG/WebP as a `data:` URI), or a CSS-only gradient made from 2-3 sampled colours.

**Why it helps** – The space never flashes empty or grey. The colour of the image shows up at once, so when the real picture loads it reads as a fade-in rather than a pop. This matters most for large photographic areas on slow mobile connections. Small icons and logos gain almost nothing.

**How it's built on the web** – At build time, encode each image to a hash and inline it next to the URL. At run time, decode it to a canvas (`toDataURL`) or to pixel data and set that as the background, then put the real image on top. Canvas works in every browser. Decoding costs about 1 ms per hash, but it is main-thread JS on every render. The CSS-only versions cost nothing at run time:
```css
.maptile { background-color: var(--ph, var(--raise)); }   /* dominant colour */
/* or a 2-stop LQIP, no JS, CSP-safe: */
.maptile { background: url(real.jpg) center/cover, linear-gradient(160deg, var(--c1), var(--c2)); }
```
Pitfalls: canvas `data:` URIs need `img-src data:` in the CSP. The encoder needs pixel access, which means a JPEG decoder. Placeholders on transparent PNG logos look like muddy squares. If the image is cached, the placeholder only adds work.

**Fit for Face-Off** – **Low** (Partial for the map and event art only). Almost every image is a small logo or flag: team logos ~160px, flags ~36px (`viewer/fetch_assets.py:10`). Those are mostly transparent PNG/SVG, already have a fallback with the team's initials (`template.html:4558-4559`), and lazy-load. The big logos already skip lazy loading with `decoding="sync"` to avoid Safari flashing a box (`template.html:4555-4557`). There are no player photos. The real photographic surfaces are the ~10 map images (~640px) and the event banner art. They are CSS `background-image`s that sit under a dark scrim, so the scrim already hides most of the blank-to-photo pop. Full BlurHash/ThumbHash also clashes with the stack. Most map files are JPEG (`data/raw/media/maps/*.jpg|jpeg`). Stdlib has no JPEG decoder, and `viewer/team_colors.py:16-56` decodes only PNG via `zlib`. Pillow is not allowed on Vercel. Decoding would also add canvas JS and `data:` handling under the strict CSP.

**Where it could go** –
- `template.html:4562` `mapBg(m)`, used for `.maptile` (CSS at `:275-277`, which has `background: var(--raise)`): add a `background-color:` with each map's dominant colour. About 10 colours, picked by hand once or computed from the PNG ones, stored next to `IMG.maps`.
- `template.html:6267-6268` `tzArtStyle(e)` / `.tz-art` (`:2820-2822`): the build already ships `IMG.evcolor` (`build_viewer.py:1164-1180`, `:1281`), which tints only the scrim (`--ec`). Setting `background-color: color-mix(in srgb, var(--ec) 30%, var(--raise))` gives a dominant-colour placeholder for free.
- Team/event logos and flags (`:4557`, `:4561`, `:5356`, `:5674`, `:6085`, `:6351`): nowhere, because a blur of a transparent logo looks worse than the current empty box or initials.

**Effort & risks** – Dominant colour via CSS: **S**. No new data growth (one colour per map or event, already inline for events), no CSP change, no JS. Real BlurHash/ThumbHash: **M-L**. It needs a stdlib JPEG decoder or hashes generated offline and committed, a decoder script inside the CSP hash, possibly `img-src data:`, and per-image hash strings that grow with the event count (fine at ~30 bytes each, but they still have to go into the page or a shard). The gain over the CSS colour is small for the cost.

**Sources** –
- https://blurha.sh/ and https://github.com/woltapp/blurhash
- https://evanw.github.io/thumbhash/
- https://web.dev/articles/optimize-lcp (LQIP and image placeholders)
- https://csswizardry.com/2023/09/the-ultimate-lqip-lcp-technique/


---

## 9. View transitions
**What it is** – The View Transitions API lets the browser animate between two DOM states. You wrap a DOM update in `document.startViewTransition(cb)`. The browser snapshots the old state, runs the callback, then cross-fades to the new state by default. Elements that share a `view-transition-name` on both sides morph from their old box to the new one. Same-document transitions cover single-page apps. Cross-document transitions (`@view-transition { navigation: auto }`) cover real page loads.

**Why it helps** – Swapping a view with a hard cut feels abrupt, and it is easy to lose your place. A short cross-fade, or a team logo that "flies" from a list row into the team-page header, shows where you came from. It also hides layout jumps while `#view` changes width. All of this costs no framework and almost no bytes.

**How it's built on the web** – Same-document support: Chrome/Edge 111+, Safari 18+, and Firefox 144 (Oct 2025), which made it Baseline. Cross-document support is Chrome 126+ and Safari 18.2+; Firefox does not have it yet. Face-Off is a single page, so only the same-document form matters here. Feature-detect, and skip the transition when the user prefers reduced motion:
```js
function swap(fn) {
  if (!document.startViewTransition ||
      matchMedia("(prefers-reduced-motion: reduce)").matches) return fn();
  document.startViewTransition(fn);
}
// CSS
::view-transition-old(root), ::view-transition-new(root) { animation-duration: 160ms; }
.pg-hd h1 { view-transition-name: page-title; }   /* names must be unique per frame */
```
Pitfalls:
- The page ignores clicks while a transition runs.
- A second transition skips the first one.
- Duplicate names abort the transition.
- Code that measures layout must run inside the callback, or after `updateCallbackDone`.
- iOS/Safari's own back-swipe animation can stack with yours.

**Fit for Face-Off** – **Partial.** The router already fits the pattern well: one synchronous `v.innerHTML = html` swap per hash change. But the same `route()` also re-runs for every in-page state change through `rerender()`: favourites, "show all", pagers and fit loops. Those must stay instant. The win is a polish layer for top-level navigation, not a fix for a real problem.

**Where it could go** (in `viewer/template.html`):
- **Page-to-page navigation:** in `go()` (lines 9100-9104, listener at 9119), wrap the `route()` call so only hash navigation animates. Keep `rerender()` (9123-9127) and `mxFit`/`recFit` re-renders (9038, 9064) unwrapped. `route()` swaps `#view` at 8915, and the fit helpers run synchronously at 8920, so they land inside the callback correctly. Move the `scrollTo(0,0)` at 9103 into the callback.
- **Shared title morph:** give `.pg-hd h1` (`pageHead`, 8880) a `view-transition-name`. The section title then stays put across Tournaments, Matches, Rankings and Stats; the comment at 8878 already asks for this.
- **Desk tab switches:** the home/match desk tabs (click at 9194-9195, keyboard at 9303-9305) could cross-fade the panel with a name on `#hoBody`. This is optional; tabs usually feel better instant.
- **Reduced motion:** reuse the existing pattern (rules at 684 and 2057, JS check at 6409). Make sure the existing `.reveal` rise (532-533) and `animateBars` (4904) don't animate twice.

**Effort & risks** – **S** for a root cross-fade in `go()`: about 10 lines of JS and 4 of CSS, with no change to the page's size budget. **M** if we add named shared elements, because names must be unique and per-row names need dynamic assignment. The CLAUDE.md rules allow it: it is native API with no third party, no inline handler, and CSP stays as is. Risks:
- Lazy views that render a loading state and then fill in would animate twice.
- Blocked input during the fade could bother fast clickers on phones.
- `dataset.w`/`ewide` width changes morph the header, which may look odd. Check with a screenshot.

**Sources**
- https://developer.chrome.com/docs/web-platform/view-transitions
- https://web.dev/blog/same-document-view-transitions-are-now-baseline-newly-available
- https://developer.mozilla.org/en-US/docs/Web/API/View_Transition_API
- https://bugzilla.mozilla.org/show_bug.cgi?id=1860854


---

## 10. Swipe-to-dismiss sheets
**What it is**: On phones, a modal panel that rises from the bottom edge instead of floating in the middle of the screen. The user can drag it down by a grab handle or its header and let go to close it. iOS sheets work this way: the panel follows the finger, and a release past a distance threshold or above a velocity threshold dismisses it. Any other release springs it back.

**Why it helps**: The controls sit in thumb reach, so on a tall phone nobody has to stretch to a top-right X. The gesture also matches what iOS and Android users already expect, so the page feels native. Long text such as the Terms gets the full width and most of the height.

**How it's built on the web**: Keep the native `<dialog>` and `showModal()`, which already handle focus trapping, Esc and `::backdrop`. Below a breakpoint, CSS pins it to the bottom: `inset: auto 0 0; width: 100%; border-radius: 14px 14px 0 0; max-height: 90dvh`. Pointer Events on the header (`touch-action: none`) drive `transform: translateY()`. On release, the sheet closes if it moved more than about 30% of its height or faster than about 0.3–0.5 px/ms. The inner scroller gets `overscroll-behavior: contain`. A drag that starts in the body only starts the gesture when `scrollTop === 0` and the finger moves down, which avoids fighting the scroll. Browser support is universal: `<dialog>` is Baseline since 2022, and Pointer Events and `overscroll-behavior` are supported everywhere. Respect `prefers-reduced-motion` and keep the X as the accessible way to close, because a swipe cannot be the only path (WCAG 2.5.1).
```js
let y0, t0; const h = dlg.querySelector(".sdlg-h");
h.addEventListener("pointerdown", e => { y0 = e.clientY; t0 = e.timeStamp; h.setPointerCapture(e.pointerId); dlg.style.transition = "none"; });
h.addEventListener("pointermove", e => { if (y0 == null) return; dlg.style.transform = `translateY(${Math.max(0, e.clientY - y0)}px)`; });
h.addEventListener("pointerup", e => {
  const dy = e.clientY - y0, v = dy / (e.timeStamp - t0); y0 = null; dlg.style.transition = "";
  if (dy > dlg.offsetHeight * .3 || v > .4) dlg.close(); dlg.style.transform = "";
});
```

**Fit for Face-Off**: **Partial**. The site has five modal dialogs and no bottom sheets yet. Every one is a centred card at 100vw−24px on phones. The two that hold the most (the team chooser and the Terms/Privacy text) would gain the most. The settings forms are short and fine as they are.

**Where it could go**:
- **Team chooser `#tDlg`** (markup built at L5389–5398, CSS `.tdlg` L1167–1181, opened at L5408). This is the best candidate: a tall grid of logos picked with a thumb. It needs a bottom-sheet layout under 520px and a drag on `.tdlg-h`. Its `.picker` already has `overscroll-behavior: contain` (L1180). Separately, it has a text **"Close" button** (L5394), which breaks the CLAUDE.md rule "closes from its X alone". Replace it with the X `.hbtn` the other dialogs use.
- **Terms `#tosDlg` (L4075) and Privacy `#privDlg` (L4248)**, styled by the shared `.sdlg` (L1504–1513) and opened at L6025–6035. These are long scrolling text, a good match for a full-width sheet. The drag goes on the header only, because `.tos-b` scrolls.
- **Alert settings `#setDlg` (L4019) and `#unlockDlg` (L4064)**: low value, since they are short forms and a stray drag could lose input. Give them the same `.sdlg` sheet look but no gesture, or leave them alone.
- **Popovers** `.fxev-pop` (L360, L5776), `.rfpop` (L2437) and `.mc-menu` (L2986): anchored dropdowns, not modals. Leave them as they are.

**Effort & risks**: **S–M**. One shared helper of about 30 lines handles all `.sdlg`/`.tdlg` dialogs, wired in the existing script, plus a `@media (max-width: 640px)` sheet block. No CSP issue, because there are no inline handlers and it is the same inline script. Page size is unaffected. Risks:
- The drag fighting scroll inside `.tos-b`/`.picker`.
- iOS Safari's own edge-swipe and pull-to-refresh: needs `overscroll-behavior` on the scroller and testing on a real phone.
- The backdrop-click close in `#tDlg` (L9215) firing after a drag.
- Visual rules: no handle "pill" that reacts on hover. A plain thin bar is fine.

**Sources**:
- Apple HIG, Sheets: https://developer.apple.com/design/human-interface-guidelines/sheets
- MDN, overscroll-behavior: https://developer.mozilla.org/en-US/docs/Web/CSS/overscroll-behavior
- Emil Kowalski, Building a drawer component (Vaul): https://emilkowal.ski/ui/building-a-drawer-component
- react-edge-sheet gesture thresholds (distance 80px / velocity 0.3 px/ms): https://react-edge-sheet.vercel.app/docs/gestures


---

## 11. Interruptible animations
**What it is** – An animation that can be redirected mid-flight: if the user acts again before it ends, the element turns around from wherever it is now instead of snapping to an end state or replaying from the start. Apple's "Designing Fluid Interfaces" (WWDC18) treats this as the core of a responsive UI: the interface should always follow the latest input. On the web, CSS transitions already work this way (they retarget from the current computed value). Keyframe animations do not: re-adding or re-rendering them restarts them from `from`.

**Why it helps** – Fast clicks never produce jumps, flicker or a "replay" that makes the page feel like it ignored you. Motion reads as one continuous thing, which matters most on a phone, where people tap fast and often twice.

**How it's built on the web** – Use transitions (not keyframes) for any state that can flip back: toggle an attribute or class and let the transition run. Keep keyframes for one-shot entrances only. For JS-driven motion, the Web Animations API (`el.animate()`, Baseline since 2020) can be reversed or retargeted with `getAnimations()`. When a re-render replaces DOM nodes, read the old value first and start the new node from it. Always honour `prefers-reduced-motion`.
```js
// keep a re-rendered bar moving from where the old one was, not from 50%
const prev = new Map([...root.querySelectorAll(".bar .fill")].map(e => [e.closest("[data-k]")?.dataset.k, getComputedStyle(e).width]));
render();                                  // innerHTML swap
root.querySelectorAll(".bar .fill").forEach(e => {
  const w = prev.get(e.closest("[data-k]")?.dataset.k);
  if (w) { e.style.transition = "none"; e.style.width = w; void e.offsetWidth; e.style.transition = ""; }
});
```

**Fit for Face-Off** – **Already done (mostly)**. The page uses transitions for nearly every two-way state, and reduced motion is honoured (lines 237, 684-688, 941, 2057, 2992, 3023). One real gap remains: the win bars restart after a re-render.

**Where it could go** –
- **Already interruptible, leave alone:** the map card face/halves flip (lines 506, 515-518, toggled at 9159 by an attribute, opacity transition); the tab underline (238); dropdown chevrons (2984-2985, 3011-3012, 3059, 3103); the H2H row chevrons (1986, 1992). All of these are transitions on a state attribute.
- **Win bars, `animateBars` (4904-4919; CSS 490-491, 939, 1838):** when the key changes (format switch `data-bo` at 9162, or a new pair), `rerender()` rebuilds the DOM, so each new `.fill` starts at its CSS default of 50% (line 490) and runs .9 s again. Click Bo1 then Bo3 quickly and the bar snaps to the middle and regrows. The fix is to carry the old width or left into the new node before calling `set()` (snippet above), so the bar glides from its last value to the new one.
- **Map card entrance `.reveal` (532-533, applied at 4933 with staggered delays):** a keyframe animation, so any full re-render of the maps replays it. The spotlight fix (9200-9201) already avoids this in one place. Worth checking that the format and tab paths don't re-render `.maps` when the maps haven't changed.
- **`.mc-menu` (2989-2991):** the keyframe entrance and the instant close (`hidden`, 8509/8586) are fine at 140 ms. No change needed.
- Dialogs (`showModal`, 5408, 6032) have no motion: nothing to interrupt.

**Effort & risks** – S. One function changes (`animateBars`) and perhaps a `.maps` re-render guard. No clash with CLAUDE.md: no new CSS or JS from other sites, nothing inline that needs a CSP hash beyond the existing script, no hover effects, and no change to page size or data values. Risk: matching old bars to new ones needs a stable key (pair + slot). If the match is wrong, a bar animates from another bar's width, so fall back to the current behaviour when no key matches.

**Sources** –
- Apple WWDC18, Designing Fluid Interfaces: https://developer.apple.com/videos/play/wwdc2018/803/
- MDN, Using CSS transitions: https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_transitions/Using_CSS_transitions
- MDN, Web Animations API: https://developer.mozilla.org/en-US/docs/Web/API/Web_Animations_API
- web.dev, prefers-reduced-motion: https://web.dev/articles/prefers-reduced-motion


---

## 12. Predictive back
**What it is** – On Android 14+, a back swipe shows a preview of where Back will go (home, previous screen) before the finger lifts, so the user can commit or cancel. On the web the gesture is the browser's own. The page's part is to make Back *mean the right thing*: close the topmost open layer (dialog, menu, filter panel) first, otherwise go to the previous view at the scroll position the user left.

**Why it helps** – Back is the most-used control on a phone. If Back skips an open sheet and leaves the page, or lands at the top of a long list, users lose their place and stop trusting it. When Back behaves predictably, deep browsing (Matches → match → team → back, back) is cheap.

**How it's built on the web** – One history entry per real view: Face-Off already does this with the hash. Restore scroll per entry: save `scrollY` into `history.state` (via `replaceState`) before leaving, and read it back on `popstate`. Overlays: `<dialog>` opened with `showModal()` already gets Android Back/Esc as a "close request" in Chrome 120+ (CloseWatcher). `closedby="closerequest|any"` is Chromium 134+. Custom panels can use `CloseWatcher` where it exists and fall back to Esc. iOS Safari has no Back button: an edge swipe is a plain history traversal, so open layers must close on `hashchange`. Cross-document view transitions don't apply, because this is one document.
```js
// remember scroll per entry; restore it on Back/Forward only
addEventListener("scroll", () => history.replaceState({ y: scrollY }, ""), { passive: true }); // throttle in practice
let popY = null;
addEventListener("popstate", e => { popY = e.state && e.state.y; });
// in go(): if (popY != null) scrollTo(0, popY); else if (newPage) scrollTo(0, 0); popY = null;
// custom panel: Android Back closes it instead of leaving the page
if ("CloseWatcher" in window) { const w = new CloseWatcher(); w.onclose = () => { desk.evOpen = false; rerender(); }; }
```

**Fit for Face-Off** – **Partial.** Routing is already history-correct: every view is a hash (`route()` L8883, `hashchange → go` L9119), so Back and Forward move between views. All five dialogs (`#setDlg` L4019, `#unlockDlg` L4064, `#tosDlg` L4075, `#privDlg` L4248, `#tDlg` L5391) use `showModal()`, so Android Chrome's Back already closes them. Two gaps remain:
1. **Scroll is lost on Back.** `go()` (L9101-9104) calls `scrollTo(0,0)` whenever the page head changes, and that includes Back/Forward traversals. Coming back from a match page to a long Matches list lands at the top.
2. **Non-dialog overlays ignore Android Back.** The events picker (`desk.evOpen`, Esc only at L9313) and the Record filter (`rec.fOpen`, L9314) don't close on Back: Back navigates away instead. On iOS, an edge swipe with `#setDlg`/`#tosDlg` open changes the hash underneath while the modal stays open (`hashchange` closes only the search, L9530).

**Where it could go** –
- `go()` L9101: restore a saved `y` on traversal and keep top-of-page for new navigations. The Matches list, rankings, events and team pages benefit most. `rerender()` L9123-9126 already keeps scroll for in-place re-renders.
- L9313-9314: wrap the evOpen / fOpen panels in a `CloseWatcher` (feature-detected) so Android Back closes them. Esc stays as is.
- L9530 `hashchange` handler: also close any open `dialog[open]` (settings, ToS, privacy) so an iOS swipe-back never leaves a modal over a changed view. Exception: the unlock prompt resolves on its `close` event (L9646), so closing it is safe.
- Optionally `closedby="any"` on the dialogs to replace the manual backdrop-click code at L6036. Low value; the X still closes them.

**Effort & risks** – **S** for scroll restoration and the hashchange-closes-dialogs fix. **S/M** for CloseWatcher on the panels: Chromium only, and its user-activation rules can skip a close. There's no CSP or size impact, no new `?query` switch, and no third party. Risks:
- Don't push a history entry per dialog open: the "fake entry" pattern breaks Back counts and the ToS clickwrap flow.
- `replaceState` must keep the existing hash and not trigger `go()`.
- Rapid scroll writes need throttling, because Safari limits `replaceState` to about 100 calls per 10 s.

**Sources**
- [Chrome 120: CloseWatcher, dialog/popover close requests](https://developer.chrome.com/blog/new-in-chrome-120)
- [Close requests, close watchers and the dialog element (Matuzo)](https://www.matuzo.at/blog/2025/close-requests-dialog)
- [Risky mobile close requests / closedby support (Stefan Judis)](https://www.stefanjudis.com/blog/risky-mobile-close-requests/)
- [Intent to Ship: close requests for CloseWatcher, dialog, popover](https://groups.google.com/a/chromium.org/g/blink-dev/c/jM5au7yYzHM)


---

## 13. Hit slop
**What it is** – Hit slop makes the area that takes a tap bigger than the thing you can see. React Native has a `hitSlop` prop that adds invisible insets around a Pressable. The web has no such property. You get the same result with CSS: padding that is cancelled by a negative margin, or an invisible `::after` layer that reaches past the element's edges.

**Why it helps** – A thumb covers about 1 cm, so small icons and links get missed on phones. Hit slop makes them easier to hit and the visual design stays the same. The size guidelines:
- Apple: at least 44x44 pt.
- Google (Material): at least 48x48 dp.
- WCAG 2.2 SC 2.5.8 (level AA): at least 24x24 CSS px. A smaller target still passes if a 24 px circle centred on it touches no other target.

**How it's built on the web** – Plain CSS that every browser supports. Use `@media (pointer: coarse)` so the extra area applies only on touch screens.
```css
@media (pointer: coarse) {
  .x { position: relative; }
  .x::after { content: ""; position: absolute; inset: -8px; }  /* invisible; takes the tap */
  /* inline links: grow the box but keep the layout */
  .crumb a { display: inline-block; padding-block: .7rem; margin-block: -.7rem; }
}
```
Pitfalls:
- If two enlarged areas overlap, the one painted on top wins, and taps go to the wrong control. Keep each inset under half the gap to the next control.
- `overflow: hidden` on a parent clips the extra area.
- A pseudo-element over text can block selecting it.

**Fit for Face-Off** – **Already done** for most controls, with three gaps left. Touch screens already get 44 px controls:
- A `pointer: coarse` block covers `.btn`, `.seg`, `.dtabs`, `.subtabs`, table and list links (lines 1474-1480).
- Lines 1478-1480 already use padding plus negative margin on breadcrumbs, team names and table links. Their own comment says: "a taller hit area without moving the layout".
- Pagers, court arrows and the swap button get 44 px at line 2054. Tabs get 44 px at lines 2035, 2870, 2927 and 3467.
- Search close gets 2.6rem (41.6 px) at line 217.

**Where it could go** – The three gaps, all for touch screens only:
1. **Followed-team remove chips** in Settings (`.sdlg .teamchips .chip`, line 1543; built at line 9681). They are about 20 px tall: `.05rem` padding and `.74rem` text. That is under 24 px, with 5.6 px gaps between chips. Fix: widen the row gap to about .75rem and add a vertical `::after` hit slop. A `min-height` would make them look like buttons.
2. **Dialog close X** (`.hbtn`, line 1500; used at lines 4023, 4077, 4250). It is 2.4rem, about 38 px. Add `::after { inset: -3px }` to reach 44 px. Nothing changes visually, so the X-only, colour-on-hover rule is kept.
3. **`.ho-chg`** is only 32 px on touch screens (line 2055). Use padding plus negative margin, or a `::after`, to reach 44 px, if the controls next to it leave room.

**Effort & risks** – **S**. Each fix is a few lines of CSS inside the existing `pointer: coarse` blocks.
- Fits CLAUDE.md: no inline handlers or JS, nothing that changes the CSP, and no visible box or pill. The tap area is invisible, so it does not break the "no hover box" rule.
- Main risk: overlapping areas in wrapped chip rows and tight headers. Check each one with a temporary outline on a phone-width screenshot.
- `::after` is already used for decoration on some elements (line 1879 `.ho-tl` underline, line 2174 `.ho-clogo`). Use `::before`, or skip those elements, so the pseudo-element is not taken twice.

**Sources**
- [W3C – Understanding SC 2.5.8 Target Size (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)
- [Adrian Roselli – 2.5.8 Adversarial Conformance](https://adrianroselli.com/2023/12/2-5-8-adversarial-conformance.html)
- [React Native – Pressable `hitSlop`](https://reactnative.dev/docs/pressable#hitslop)
- [Material Design – Accessibility: touch targets 48dp](https://m3.material.io/foundations/designing/structure)


---

## 14. Safe area insets
**What it is** – Phones with a notch, Dynamic Island, rounded corners or a home-indicator bar report the unsafe edges through four CSS environment variables, `env(safe-area-inset-top|right|bottom|left)`. They only return non-zero values once the page opts into edge-to-edge drawing with `viewport-fit=cover` in the viewport meta tag. Without it, iOS keeps the page inside the safe rectangle (side bars in landscape) and every `env()` resolves to its fallback.

**Why it helps** – Fixed and sticky bars stay clear of the notch and the home indicator: the Agree bar's button isn't under the swipe-home gesture, the header isn't under the status bar in landscape, and the background runs edge to edge instead of showing letterbox strips. Paired with `dvh`/`svh`, full-height layouts stop jumping or being cut off as Safari's toolbar shows and hides.

**How it's built on the web** – Pure CSS, no JS. `env()` is supported by Safari 11.1+, Chrome 69+ and Firefox 65+ (Baseline). `dvh`/`svh`/`lvh` units are Baseline since 2023 (Safari 15.4, Chrome 108, Firefox 101). Pattern: opt in, then pad edge-hugging elements with `max()` so the normal gutter stays on devices with no inset.
```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
```
```css
.top-in, .sf-in { padding-inline: max(var(--gut), env(safe-area-inset-left)) max(var(--gut), env(safe-area-inset-right)); }
.freshbar { bottom: calc(1.2rem + env(safe-area-inset-bottom, 0px)); }
.sdlg { max-height: min(44rem, calc(100dvh - 24px)); }
```
Pitfalls: `cover` without matching left/right padding puts content under the notch in landscape; `env()` values change on rotation (CSS handles that by itself); use `svh` for "must fit" heights and `dvh` only where a resize on scroll is fine.

**Fit for Face-Off** – **Partial (half built, currently dormant).** The template already uses `env(safe-area-inset-*)` in six places, but the viewport meta at line 5 (`width=device-width, initial-scale=1`) has no `viewport-fit=cover`, so on iOS all of them resolve to `0px` and do nothing. The page is mostly safe by accident (letterboxed), but it is not edge to edge, and the existing work is wasted.

**Where it could go** –
- **Line 5**: add `viewport-fit=cover`. That switches on the existing inset code at lines 113 (sticky header top padding), 214-215 and 219 (search overlay and results list), 707 (`.tray` sticky bottom), 1608 (footer bottom padding) and 1633-1634 (`.tos-bar`, the fixed Agree bar).
- **Left/right in landscape**: `--gut` (line 50, `max(16px, 3vw)`) is the side gutter of `.top-in` (line 116), `.sf-in` (1608) and `.tos-bar`. Wrap it in `max(var(--gut), env(safe-area-inset-left/right))`. This must ship in the same change as `cover`.
- **Line 2452 `.freshbar`**: fixed at `bottom: 1.2rem`, with no inset. Add `+ env(safe-area-inset-bottom)` so it clears the home indicator.
- **Line 1504 `.sdlg`**: `calc(100vh - 24px)` is the one `100vh` left. Change it to `100dvh` (or `svh`), as line 1619 already does for `.sdlg.tos`, so a tall dialog isn't cut off behind Safari's toolbar.
- Lines 68 and 2233 (fixed full-screen background layers, `inset: 0`) are fine and, with `cover`, fill the notch area.

**Effort & risks** – **S.** About 1 meta attribute and 5 CSS lines. Risk: once `cover` is on, any edge element that was missed will sit under the notch in landscape. Check a landscape and a portrait screenshot on an iPhone-sized emulation with the insets simulated (or a real device). No CLAUDE.md clash: there's no new origin, no script, no CSP hash change (CSS only), no storage, so no Privacy Policy update and no measurable page-size cost. It is a visible behaviour, so it gets a one-line ARCHITECTURE.md change-log entry.

**Sources**
- https://developer.mozilla.org/en-US/docs/Web/CSS/env
- https://webkit.org/blog/7929/designing-websites-for-iphone-x/
- https://web.dev/blog/viewport-units
- https://developer.mozilla.org/en-US/docs/Web/HTML/Viewport_meta_tag


---

## 15. One-time code autofill
**What it is** – Marking a verification-code field so the phone or browser offers the code it just received (by SMS, or by email in Apple Mail on iOS 17+/macOS Sonoma+) as a one-tap keyboard suggestion. The core is `autocomplete="one-time-code"` plus a numeric keypad; optionally the message ends with an origin-bound line (`@faceoffcs.com #123456`) so the code is offered only on the right site, and Chrome on Android can read SMS codes via the WebOTP API.

**Why it helps** – No switching to the Mail/Messages app, memorising six digits and switching back. Sign-in becomes "tap the suggestion, done", which matters most on mobile where most visitors are. The origin-bound line also blunts phishing: the code is not suggested on a look-alike domain.

**How it's built on the web** – One plain `<input>`; no framework, no third party.
- `autocomplete="one-time-code"`: Safari iOS 12+/macOS (SMS; email from iOS 17), Chrome Android keyboard suggestions.
- `inputmode="numeric"` (not `type="number"`: it strips leading zeros and adds spinners), `pattern="\d{6}"`, `maxlength="6"`.
- WebOTP (`navigator.credentials.get({otp:{transport:["sms"]}})`): Chrome/Edge Android only; SMS only, so optional.
- Use **one** input, not six split boxes: split boxes break autofill, paste, password managers and screen readers (each box announced separately). If a split look is wanted, style one input with letter-spacing.
- Strip spaces/dashes on paste/input; auto-submit when 6 digits arrive.

```html
<label for="otp">6-digit code from your email</label>
<input id="otp" name="code" autocomplete="one-time-code"
       inputmode="numeric" pattern="\d{6}" maxlength="6" required>
<!-- email body, last line:  @faceoffcs.com #123456 -->
<script>/* in the page's CSP-hashed bundle, no inline handlers */
otp.addEventListener("input", e => {
  e.target.value = e.target.value.replace(/\D/g, "").slice(0, 6);
  if (e.target.value.length === 6) e.target.form.requestSubmit();
});</script>
```

**Fit for Face-Off** – **Later.** The site has no code-entry field today. The only secret entry is the beta key, a long `token_urlsafe` bearer secret handed out by Jack, not a short code sent to the user, so `one-time-code` would be wrong there (it would invite iOS to paste an unrelated SMS code). It becomes a Strong fit the day accounts ship: `docs/security/README.md` line 35 prefers "passwordless (email code + Google)" and lines 34/52 already fix a 6-digit, 10-minute, 5-try OTP.

**Where it could go** – Nowhere today. Inputs checked:
- `viewer/template.html:5955-5956` beta-key form (`type="password"`, `autocomplete="off"`): leave as is; it is not an OTP.
- `:4044` Discord webhook, `:4048`/`:4068` passphrase (correctly `new-password`/`current-password`), `:4035` alert lead time (already `inputmode="numeric"`): not codes.
- Future: the email-code step of the planned sign-in (an `api/auth/*` endpoint per README line 50). Add the field above, put `@faceoffcs.com #<code>` as the email's last line, accept pasted "123 456", and offer "Resend" under the send limits of README line 34.

**Effort & risks** – **S** once the auth flow exists (one input, ~10 lines of JS). Clashes: none with CSP if the handler lives in the hashed script (no `oninput=`). WebOTP adds no third party but reads SMS, and Face-Off plans email, so skip it. The origin line must use the canonical domain only (README line 37), or Safari will not offer the code on `www.`. Privacy Policy update belongs to the account work (email collected, codes not logged per README line 56), not to this attribute.

**Sources**
- [web.dev – Best practices for SMS OTP forms](https://web.dev/articles/sms-otp-form)
- [MDN – WebOTP API](https://developer.mozilla.org/en-US/docs/Web/API/WebOTP_API)
- [Chrome for Developers – Verify phone numbers with WebOTP](https://developer.chrome.com/en/articles/web-otp/)
- [W3C TAG review – origin-bound one-time codes](https://tag-github-bot.w3.org/gh/w3ctag/design-reviews/604)


---

## 16. Tabular numbers
**What it is** – Fonts usually draw digits with *proportional* widths (a "1" is narrow, a "0" or "8" wide). *Tabular* figures give every digit the same advance width, so numbers line up in columns and don't change width as they change value. In CSS it is `font-variant-numeric: tabular-nums` (the high-level form of the OpenType `tnum` feature). The opposite, `proportional-nums` (`pnum`), reads better in running text.

**Why it helps** – Columns of probabilities, Elo ratings, records and scores line up digit-for-digit, so the eye can compare rows at a glance. Values that update in place (scores, timers, live percentages) stop "jittering" sideways when a 1 becomes an 8. Numbers in fixed-width slots (score boxes, probability bars) don't shift their neighbours.

**How it's built on the web** – One CSS property, supported in all current browsers (Chrome 52+, Firefox 34+, Safari 9.1+). It only works if the font ships a `tnum` feature; otherwise it does nothing. Usual pattern: turn it on for data (tables, stats, counters), and leave or switch prose to proportional.
```css
body { font-variant-numeric: tabular-nums; }      /* data-heavy site: default on */
.prose, .sdlg.tos { font-variant-numeric: proportional-nums; } /* long text reads better */
```

**Fit for Face-Off** – **Already done.** I checked the self-hosted font with fontTools: `saira-latin-normal.woff2` and `saira-latin-italic.woff2` both ship `tnum` and `pnum` (GSUB features: ccmp, dnom, frac, liga, locl, numr, pnum, rvrn, tnum). Saira's default digits are proportional: the "1" is 365 units wide against 676 for "0", so without `tnum` the jitter would be large. The page already sets `font-variant-numeric: tabular-nums` on `body` (`viewer/template.html` line 83). Every digit on the site inherits it, and nothing switches back to `proportional-nums`. On top of that there are about 80 rule-level repeats: match rows (325, 331), map scores (510, 519), score/team tables (1262, 1281), the home hero score (1800), event tables and the countdown chip (2728, 2759), the match card (3062–3141), rankings (3234), the player page (3293–3315), track-record tiles and tables (3338–3424), the team page (3520–3580), H2H (3852, 3869) and map stats (3933).

**Where it could go** – Nowhere new. Two optional refinements:
1. **Proportional figures in prose.** The Privacy/Terms dialogs (`#privDlg`, line 4248) and other long text panels inherit tabular digits, so dates like "2026-10-29" or "11 teams" get loose gaps around each "1". Setting `proportional-nums` on those prose containers would read slightly better. This is cosmetic only.
2. **Drop the redundant repeats.** The ~80 per-selector declarations do nothing, because the value is inherited from `body`. Removing them would trim a few KB of CSS, but it changes nothing visible, so it is low priority. (The `countdown()` text at line 7406 only changes hourly, so it can't jitter.)

**Effort & risks** – S. It is pure CSS and doesn't clash with any CLAUDE.md rule: no third party, no CSP impact, no page-size concern, no hover change. The one risk is when cleaning up repeats: an element that sets the `font` shorthand to a value other than `inherit` would reset `font-variant-numeric` to `normal`. Keep the declaration on any such element.

**Sources**
- MDN, `font-variant-numeric`: https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric
- Can I use, font-variant-numeric: https://caniuse.com/font-variant-numeric
- Microsoft OpenType feature registry, `tnum`/`pnum`: https://learn.microsoft.com/en-us/typography/opentype/spec/features_pt#tag-tnum
- Saira (Omnibus-Type) on Google Fonts: https://fonts.google.com/specimen/Saira


---

## 17. Balanced headlines
**What it is** – A CSS line-breaking hint. `text-wrap: balance` spreads a short block's words so every line is about the same length, which stops a long first line followed by a single word on the second. `text-wrap: pretty` is for body copy: it only adjusts the last few lines, mainly so a paragraph doesn't end on one stranded word (an orphan). Neither one changes the font, the size or the layout box. The only thing that changes is where lines break.

**Why it helps** – Headings that wrap look deliberate rather than broken, especially on phones where a 1.3-2 rem uppercase title often runs to two lines. Paragraphs with `pretty` lose the single-word last line, so short explanatory text under a heading looks tidier.

**How it's built on the web** – Plain CSS, no JS, no polyfill needed. In 2026 `balance` works in Chrome/Edge 114+, Firefox 121+ and Safari 17.5+. Chromium stops balancing after 6 lines (Firefox after 10); past that the text wraps normally, so it suits only headings. `pretty` works in Chrome 117+ and Safari 26+. Firefox support is still patchy, and where it is missing the text just wraps as usual, so nothing breaks. Both cost a little CPU, which only matters on long text, so keep them to headings and short paragraphs. Pitfalls:
- they do nothing on `white-space: nowrap` / ellipsis text;
- balanced lines can leave a visible gap at the right edge of a box sized to its content;
- with `-webkit-line-clamp`, balancing works on the whole text, so the clamped cut can look uneven.
```css
h1, h2, h3, h4 { text-wrap: balance; }
.ho-unt, .si-title, .tz-ttl b { text-wrap: balance; }
.ho-h p, .sdlg-b p, .tz-hd p { text-wrap: pretty; }
```

**Fit for Face-Off** – **Already done** (partly). Line 89 already sets `h1, h2, h3 { margin: 0; text-wrap: balance; }`, so every page heading (`pageHead` at line 8880), panel `<h2>` and dialog heading is covered. What remains are a few heading-like elements that aren't `h1`-`h3`, plus `pretty` for short paragraphs. Both are small optional additions.

**Where it could go**
- **h4** (line 1061, `.si-t .ev h4`): add it to the line-89 selector for consistency. The current h4 labels are one-line uppercase captions, so nothing would visibly change.
- **`.tz-ttl b`** (lines 2856, 2924, 3861-3862): tournament titles that wrap on phones (`white-space: normal` under 760px). They aren't headings, so balance doesn't reach them yet. This is the best visible gain: a two-line event name would split evenly instead of leaving one word on line two.
- **Wrapping event/team names** in the line-3861 group (`.res .ev`, `.ho-fxl b`, `.mc-ev b`, `.nextm .tt em`…): balance would help two-line names. They are small, though, and in grid cells, so the gain is small. Test first.
- **`text-wrap: pretty`** on short descriptions: `.ho-h p` (line 1675, e.g. the "This browser"/"Simulate" blurbs at lines 5895-5907), `.tz-hd p` (line 2830), and the Terms/Privacy body in `.sdlg-b` (line 1513, about 4080-4360).
- **Leave alone**: `.nx-hl` (line 2503, clamped to 2 lines) and `.pick .pn` (line 624, clamped). Mixing them with line-clamp gives uneven cuts. Also leave every `nowrap`+ellipsis cell (lines 310, 509, 776, etc.), where these properties do nothing.

**Effort & risks** – **S**: a few selectors added to existing rules, no JS, no change to page weight, CSP or third parties, and no clash with the hover rule. The one risk is cosmetic: `.ho-h h2` (line 1673) is `display:flex; flex-wrap:wrap` with a `<small>` child, and balance only acts on the text inside each flex item. Check a phone-width screenshot after the change.

**Sources**
- [MDN – text-wrap](https://developer.mozilla.org/docs/Web/CSS/text-wrap)
- [MDN – text-wrap-style](https://developer.mozilla.org/docs/Web/CSS/text-wrap-style)
- [LogRocket – text-wrap: balance vs pretty](https://blog.logrocket.com/?p=209188)
- [bleech.de – ups and downs of text-wrap: balance](https://bleech.de/blog/the-ups-and-downs-of-text-wrap-balance-and-a-polyfill/)


---

## 18. Continuous corners
**What it is** – A circular `border-radius` joins a straight edge to a quarter-circle, so the curvature jumps from zero to full in one step. Apple's "continuous corners" (squircles, superellipses) ramp the curvature up gradually, so the edge flows into the corner with no visible join. On the web this is now the CSS `corner-shape` property (`squircle` = `superellipse(2)`), which changes the shape of the curve that `border-radius` draws.

**Why it helps** – Larger rounded shapes such as app icons, big cards and dialogs look softer and more "finished", with no hard shoulder where the edge meets the arc. The benefit is purely aesthetic and subtle. Below roughly 12-16 px of radius on a dark UI, most people can't see any difference.

**How it's built on the web** – Native `corner-shape` ships in Chrome/Edge 139+ (Aug 2025). Safari and Firefox still have no support and no public timeline in 2026. It is a pure progressive enhancement: unsupported browsers keep the circular radius. The native property is the only clean route. Borders, `box-shadow`, outlines and backgrounds all follow the new shape. The fallbacks are worse:
- An SVG `clip-path`/`mask` cuts off the border and the outer shadow, and needs a path per size, or JS that resizes it.
- A Houdini paint worklet is Chromium-only too, and needs `addModule` (a CSP `worklet-src`, plus usually a CDN library).

A squircle at the same radius looks *less* round, so raise the radius about 1.5-2x when you enable it:
```css
@supports (corner-shape: squircle) {
  .hero, .tcard, .evcard, .sdlg { corner-shape: squircle; }
  :root { --rp: 20px; }            /* was 12px */
  .sdlg { border-radius: 22px; }   /* was 14px */
}
```

**Fit for Face-Off** – **Low.** The page has about 250 `border-radius` declarations (tokens `--r: 6px` and `--rp: 12px` at lines 45-46). Most are small: 8px (35), 3px (25), 6px (23), 4px (21), 2-5px chips/flags, plus 20 `999px` pills and 14 `50%` circles. In that range continuous corners can't be seen. Only a handful of surfaces are ≥10px, and the dark theme with 1px lines hides the curve further. iPhone visitors (Safari) would never see it.

**Where it could go** – Only the few large surfaces, as an `@supports` block:
- The panel group at line 1485 (`.hero, .thead, .tcard, .evcard, .onair, .vs, .pcard, .crown, .tray, .board` → `var(--rp)`) and the card at line 244.
- Dialogs: `.tdlg` (1495) and `.sdlg` (1504, 14px).
- The big team-logo placeholder `.tm-logo .logo-ph.xl` (3503, 14px). This is the most icon-like shape, where a squircle reads best.
- The 10-12px boxes: `.nx` (2468, 12px), `.dtabs` (980, 11px), the popovers at 168/361/2438.
- Not small buttons, chips, flags, the 50% avatars (a circle stays a circle), or the 999px pills.

**Effort & risks** – **S.** About 10 lines of CSS with no JS, no fetch and no CSP change. It adds nothing to page size and doesn't touch the "no pill hover" rule. Risks:
- It changes how a radius looks, so it needs a screenshot check in Chrome against Safari. With radii raised, corners now differ slightly between browsers.
- `overflow: hidden` children (e.g. `.board` at 1212, court art at 1017) clip to the new shape in Chrome only.
- Do **not** use the clip-path or worklet routes: clip-path kills the 1px borders and `box-shadow` (361, 2438), and a worklet clashes with the CSP and the no-third-party rule.

**Sources**
- [Smashing Magazine – Beyond border-radius: CSS corner-shape (2026)](https://www.smashingmagazine.com/2026/03/beyond-border-radius-css-corner-shape-property-ui/)
- [Web-features explorer – corner-shape support](https://web-platform-dx.github.io/web-features-explorer/features/corner-shape)
- [Squircles in CSS: corner-shape, superellipse() and browser support](https://squircle.js.org/blog/squircles-in-css)
- [MDN-backed caniuse entry – corner-shape squircle](https://caniuse.com/mdn-css_properties_corner-inline-start-shape_squircle)


---

## 19. Idempotency keys
**What it is** – A unique token the client creates once per user *intent* (one "Subscribe" click, one chat question) and sends with every attempt of that request, usually as an `Idempotency-Key` header. The server stores the key with the first result; a repeat with the same key gets that saved result back instead of running the action again. Stripe made the pattern popular, and the IETF HTTPAPI draft `draft-ietf-httpapi-idempotency-key-header` standardises it for POST/PATCH (409 while the first try is still running, 422 when a key is reused with a different body).

**Why it helps** – A double tap, a retry after a mobile timeout, or a page that resends a request never charges twice, posts the same message twice or burns a quota twice. Because the client knows retrying is safe, it can retry quietly instead of showing "Something went wrong, try again?".

**How it's built on the web** – The client makes the key when the action starts (not on each try) and reuses it on every retry. The server keeps `(user_id, key) -> request hash, status, response` with a unique constraint and a TTL (Stripe uses 24 h). The insert happens before the work, so two requests racing on the same key cannot both run.
```js
const key = crypto.randomUUID();            // one per intent, kept across retries
async function send(body, tries = 3) {
  for (let i = 0; i < tries; i++) {
    try { const r = await fetch("/api/x", { method: "POST", body,
            headers: { Authorization: auth, "Idempotency-Key": key } });
          if (r.status !== 409) return r; } catch {}
    await new Promise(r => setTimeout(r, 500 * 2 ** i));
  }
}
```
Pitfalls: a fresh key on every retry, so nothing is deduped; keys scoped globally rather than per user, which lets one user read another's response; saving the response only after doing the work, which leaves a race; caching 5xx responses; no TTL, so the table grows forever.

**Fit for Face-Off** – **Later.** Nothing on the site sends a state-changing request to our own server today. Both API endpoints are GET-only and answer POST with 405 (`api/edge_api.py:88-89`, `api/notes_api.py:255-256`). All fetches in `viewer/template.html` are GETs (lines 4721, 5927, 5986, 7234, 7433, 7455, 9822). The only POST goes from the browser to the user's own Discord webhook (`template.html:9777`), and it doesn't retry, so it can't send a duplicate. Server-side writes come from workflows and are already idempotent by design: `ON CONFLICT` upserts in `db/queries.py` (lines 258, 386, 649, 707, 731, 783) and `market_prices ... ON CONFLICT DO NOTHING` (`db/queries.py:886`, `db/migrations/0006_market_prices.sql:13`).

**Where it could go** – Nowhere today. Once accounts and payments ship (`docs/security/README.md:21-38`):
- Stripe Checkout creation: send Stripe's `Idempotency-Key` on the server-to-Stripe call, keyed per user and plan. The "event ids stored once" rule for webhooks (README line 38) already covers the incoming side.
- The planned Ask/chat mode: a key per question, so a retry doesn't add a second row to `llm_spend` (`db/queries.py:850`) or count twice against the $5/month cap or the chat quota.
- Server-stored alerts and follows, if they move off `localStorage`.

**Effort & risks** – **M**: one table in a new migration (`user_id, key, req_hash, status, response, created_at`, unique on `user_id, key`, a 24 h purge), a helper in `api/_*.py`, and the client retry wrapper. Rule clash: `checks/header_trust.py:74-76` allows only `authorization` in `ALLOWED_HEADERS`, so reading `Idempotency-Key` needs a new allowlist entry with its reason. That fits the rule's spirit, because the key only dedupes and never grants access, but it must always be scoped to the authenticated user id and never trusted by itself. The other option is to put the key in the JSON body. CORS preflight (`edge_api.py:84`) would need to allow the header too. Stdlib only: `uuid` and `hashlib` are enough. Growth: one row per write per user, capped by the TTL purge.

**Sources**
- https://docs.stripe.com/api/idempotent_requests
- https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/
- https://stripe.com/blog/idempotency
- https://developer.mozilla.org/en-US/docs/Web/API/Crypto/randomUUID


---

## 20. Amazon safe triangle
**What it is** – With a hover-opened menu, moving the pointer diagonally from a parent item to its submenu crosses neighbouring items, and those items steal the hover. Amazon's mega-menu, written up by Ben Kamens in 2013 with the jQuery-menu-aim plugin, fixes this. It treats the triangle between the cursor and the submenu's near corners as a "safe" zone. While the pointer moves inside that triangle and heads for the submenu, the active item doesn't change. The same idea is also called a safe polygon or prediction cone.

**Why it helps** – Submenus stop flickering or closing on a slight diagonal, and the user doesn't have to wait out a blanket hover delay (the older "hover intent" fix, usually 300-500 ms). Hover cards and tooltips with links in them also stay open while the pointer crosses the gap to them.

**How it's built on the web** – There are two vanilla versions:
- **JS version:** On `pointermove`, store the last few points. If the pointer is inside the triangle and moving toward the submenu, hold the switch for about 300 ms and check again.
- **CSS version:** A `::before` on the open submenu shaped with `clip-path: polygon()`, with the cursor position fed in through custom properties. It is supported in every evergreen browser.

Floating UI's `safePolygon()` does the same job in libraries. Apply it only to mouse input, because touch has no hover:
```js
item.addEventListener("pointermove", e => {
  if (e.pointerType !== "mouse") return;
  sub.style.setProperty("--x", e.offsetX + "px");
  sub.style.setProperty("--y", e.offsetY + "px");
});
/* .sub::before { content:""; position:absolute; inset:0 100% 0 auto; width:var(--gap);
   clip-path: polygon(var(--x) var(--y), 100% 0, 100% 100%); } */
```

**Fit for Face-Off** – **Low.** I read through `viewer/template.html`, and the page has no hover-opened menu, nested menu or interactive hover card. Every popup opens on click:
- the custom select dropdowns (`.dd-btn` / `.mc-menu`, lines 8568-8615 and 8217-8219);
- the Matches filter boxes;
- the Record "Filters" pop (`.rfpop`, line 8075);
- the "Evidence" popover (`.fxev-pop`, lines 5775-5776, toggled by click at 9242-9243 and closed by Escape at 9313);
- the team chooser and the Terms and Privacy dialogs.

The hover-driven pieces are all display-only:
- **Chart tooltips** for the team Elo chart (7631-7652), the sparklines (9339-9360) and the Stats season chart (9363-9384). They follow the pointer inside the chart and hide on `pointerout`/`pointerleave`. Nothing in them needs to be reached.
- **The CSS `th[data-tip]::after` header tooltip** on the every-team table (3962-3968, rendered at 8033). It sits 6px below the header and holds plain text, so it doesn't matter if it closes on the way to it. It also opens on keyboard focus.
- **Many native `title=` tooltips.**

Diagonal travel can't close anything the user needs to reach.

**Where it could go** – Nowhere today. If the site later adds a hover-opened header nav with submenus (for example Events > tournament list) or a team or player hover card with links, apply it there. In that case the CSS `clip-path` version fits the CSP: it needs no inline handlers, and the listener lives in the existing script block. On touch, keep the click-to-open pattern the page already uses.

**Effort & risks** – Effort is **S** for one future menu. The main risk is adding a hover-only feature, which leaves touch users and mobile (a priority) without it. Any hover menu would also need click and keyboard fallbacks, and the triangle itself must stay invisible so it doesn't break the no-pill/box-hover rule. It has no effect on page size or CSP.

**Sources**
- https://bjk5.com/post/44698559168 (Ben Kamens, "Breaking down Amazon's mega dropdown")
- https://github.com/kamens/jQuery-menu-aim
- https://www.smashingmagazine.com/2023/08/better-context-menus-safe-triangles/
- https://ics.media/en/entry/260803/ (CSS clip-path safe triangle)


---

