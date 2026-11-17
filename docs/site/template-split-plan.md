# Splitting viewer/template.html into source files

Status: **superseded** (2026-11-16). The split was done on 2026-11-16 to a newer plan, and this
file is kept as a dated record only: its sizes, its `viewer/src/` layout and its steps are out of date.
The page source now lives in `viewer/web/`: the shell `page.html` with one `<!--#include ...-->` line
per part, and 31 CSS parts in `css/`, 40 JS parts in `js/` and 4 HTML parts in `html/` (Terms in
`html/terms.html`, Privacy Policy in `html/privacy.html`). `build_viewer.read_template()` joins them
into the same text the old `viewer/template.html` held. See ARCHITECTURE.md, `viewer/` ("Non-code viewer
files"), and its change log for 2026-11-16 (template split P1 to P6).

Original status: planned (2026-11-10). Run it when no other change is touching the template: after the
current batch (P1 fixes, plays record, round-tendency notes) lands, and before the simulator views
(sim cards, typical-series replay) are built.

## Why

`viewer/template.html` is one file of 11,038 lines and 868 KB: about 317 KB of CSS (one `<style>`),
495 KB of JavaScript (3 `<script>` blocks, 331 functions) and 56 KB of HTML.

- **Parallel work collides.** Several agents or sessions editing one file have to work around each
  other's edits; most of a change's risk is in the file, not the change.
- **Review is hard.** A diff in an 11,000-line file hides which view changed.
- **CSS is scattered.** Rules for one view sit thousands of lines apart and later rules override
  earlier ones. The blank Overview bug of 2026-11-09 came from exactly that (a `flex: 1 1 0` rule
  from 2026-11-04 meeting the recap's `height: auto` elsewhere in the file).

## What does not change

- **The page.** It stays one `index.html` with inline CSS and inline scripts. The split exists only
  in the source; the build joins the files back into the same page.
- **Security.** The Content-Security-Policy hashes are still computed by `viewer/build_viewer.py`
  over the final inline scripts (`csp_meta`), so they cover the joined result. No inline handlers,
  no new hosts.
- **The build.** Stdlib only, no bundler, nothing for Vercel to install. `fill_template` and its
  markers (`/*__DATA__*/null`, `<!--__CSP__-->` and the rest) stay as they are.
- **Data.** The lazy-file pattern, `DATA`, and `drift_check` (which reads the template for bundle
  fields) keep working on the joined template.

## Layout

```
viewer/src/
  page.html            the HTML shell, with include markers in place of the style and script bodies
  styles/              one file per area, in today's order
    base.css           tokens, reset, top bar, footer, dialogs
    home.css           the dashboard, court, tabs
    match.css          match page, recap, maps played
    market.css         the Market tab
    events.css         Tournaments list and event pages, bracket
    team.css           team page
    stats.css          Stats / track record, plays record
    rankings.css       rankings, player page
    responsive.css     the media-query blocks that today sit at the end
  scripts/
    core.js            DATA access, helpers ($, esc, pct, dates), lazy-file readers (PAIRS, CTX, SIM, LAZY)
    router.js          route(), go(), show(), rerender, scroll restore, fit functions
    home.js  match.js  market.js  events.js  team.js  stats.js  rankings.js  player.js  search.js
    notes.js           notes panels, rule-written recap and read
    dialogs.js         ToS / Privacy dialogs, acceptance bar
```

Order matters for CSS (later rules win) and for scripts that run at load, so each file keeps its
lines in today's order and a manifest lists the files in join order:

```
viewer/src/manifest.json   {"styles": [...], "scripts": [[...], [...], [...]]}   (3 script blocks)
```

`build_viewer.py` gets one function, `read_template()`, that joins `page.html` with the manifest's
files and returns the same string `open("template.html").read()` returns today. Everything after it
is unchanged.

## Steps

1. **Freeze.** No other open change touches `viewer/template.html`.
2. **Baseline.** Build `out/index.html` from the current template and keep a copy.
3. **Mechanical split.** A one-off script cuts `template.html` at chosen boundaries (section comments
   already mark most areas, e.g. `/* ---------- team page ...`) into the files above. No line is
   edited, added or moved out of order.
4. **Join in the build.** Add `read_template()`; point `build_viewer.main`, `drift_check` and the
   other readers of `template.html` (`collectors/events.py`, `tests/test_pair_shards.py`; grep for
   `template.html`) at it.
5. **Prove it.** The joined template must equal the old file byte for byte, and the built
   `out/index.html` must equal the baseline byte for byte. Any difference means the split moved
   something: fix the cut, never the expectation.
6. **Delete `viewer/template.html`.** Update ARCHITECTURE.md (module map rows for `viewer/src/`,
   the "Imports" and layout notes, the change log), CLAUDE.md (the Privacy Policy and Terms now
   live in `viewer/src/page.html` or a `dialogs` file: update the path it names), and
   `python -m unittest tests.test_architecture`.
7. **Checks.** `python -m unittest discover -s tests`, `checks/page_smoke.py`, `checks/public_files.py`,
   a screenshot pass of every view.

Only after that, and as separate changes: merge duplicate CSS rules, move a view's media queries next
to it, remove dead code (e.g. the `data-epick` / `data-addpick` handlers nothing renders). The one open item from the 2026-10-29 UX review also fits here: replace the
native `confirm()` on "Clear picks" (and maybe "Reset filters") with an undo toast. Each of
those is a normal visual change with its own screenshot check.

## Rules after the split

- One view's markup, styles and script live in that view's files; shared helpers go in `core.js`.
- A new view gets its own files and a manifest entry.
- CLAUDE.md's references to `viewer/template.html` (Privacy Policy, Terms, `extHref`, `pairCode`)
  point at the new files.

## Effort and risk

About half a day for one agent. The risk is low because step 5 proves the output is identical: if the
built page is byte-for-byte the same, nothing a visitor sees or runs has changed.
