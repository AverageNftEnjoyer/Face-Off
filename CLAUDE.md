# Working in this repo

Read `ARCHITECTURE.md` first: it is the map of folders, modules, data files and
workflows.

## Keep ARCHITECTURE.md current (every change)

In the same change as the code:

1. **Module map**: add, move, rename or remove the file's row when a module
   is added, moved, renamed or deleted, or when its role changes.
2. **Data files / Data flow / Automation**: update when a data file, a
   pipeline step or a workflow step is added, removed or changes owner.
3. **Change log**: add one dated line at the top (`- **YYYY-MM-DD**: ...`) for
   anything that touches structure, data flow, a data file, a workflow or a
   visible behaviour of the site. Pure refactors inside one module and test-only
   changes need no entry.

`python -m unittest tests.test_architecture` checks the module map and layout.

## Keep the Privacy Policy and Terms current

The site's Privacy Policy (`#privDlg`) and Terms of Service (`#tosDlg`) live in
`viewer/template.html`. Each one describes exactly what the site collects and
where data goes, so they must change in the same change as the code:

1. **Privacy Policy**: update it whenever a change adds, removes or changes:
   - data the site collects or receives;
   - a cookie, browser storage key or IndexedDB store;
   - analytics or tracking, or a third-party script, font, embed or API the
     browser calls;
   - where data is sent, or how long it is kept;
   - ads, accounts, sign-ups, payments or email collection.
   When you change it:
   - set its "Effective" and "Last updated" dates;
   - name the new data or service in Sections 2 to 7.
2. **Terms of Service**: update the Terms when the change touches what the
   Terms describe. That includes features, paid plans, ads or affiliate links,
   data sources, and the chat or alerts.
3. **Re-acceptance**: on a material change to the Terms, bump `TOS_VERSION` in
   the acceptance-bar script so every visitor sees the Agree bar again.
4. **Never** claim in either document something the code does not do.

## Conventions

- Code lives only in the folders listed in `paths.CODE_DIRS`; `data/` holds
  data only. Module names are unique across folders (one flat import
  namespace). New scripts and tests start with the two-line `paths` bootstrap
  (see ARCHITECTURE.md, "Imports").
- Data paths come from `paths.DATA` / `paths.RAW`, never from a module's own location.
- Stdlib only (Vercel installs nothing).
- Don't add tests to the suite. Check a change once with a throwaway script
  in your own scratch space, then delete it. Never pin exact values from live
  data (counts, records, dates) in `tests/`: they go stale with the next
  refresh. Add a test only when Jack asks for one, or when an existing check
  requires it (e.g. registering a new data file).
- Before handing work back: `python -m unittest discover -s tests`, and for
  site changes `python viewer/build_bundle.py viewer/data-bundle.json &&
  python viewer/build_viewer.py out/index.html`.
- UX / visual changes: no test suite. Rebuild the page and check a screenshot
  of it, nothing more.
- No pill / box hover effects and no Tailwind-style UI. An icon or text control
  (close X, arrows, links) reacts on hover by changing colour (white, or an
  underline for links), never by growing an outline, a border, a rounded
  background or a "pill" around it. A dialog closes from its X alone: no extra
  "Close" button.
