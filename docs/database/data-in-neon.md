# The data lives in Neon

Since 2026-10-22 Neon (Postgres) is the record for every data file. Git holds code, the
images (`data/raw/media/`) and `data/SOURCES.md`; nothing else under `data/` is committed.

## The model

- **One table, every file.** `data_files` (migration `db/migrations/0004_data_files.sql`)
  holds each file under `data/` by its path (`matches.json`, `raw/pages/<key>.json`, ...):
  the bytes gzip-compressed, the sha256 and size of the uncompressed bytes, who wrote it
  and when. About 700 files, 80 MB raw, 15 MB stored.
- **`data/` is a working copy.** Code reads and writes files exactly as before (the model,
  the gates, the bundle, the tests). `db/datasync.py pull` brings the working copy to what
  Neon holds; `db/datasync.py push` publishes what a run changed.
- **Compare and set.** The working copy remembers the sha256 of every file as of its last
  sync (`data/.datasync.json`). A push writes a file only if Neon still holds that version;
  if another run changed it meanwhile the file is skipped and named (exit 3) and the rest is
  published. Nothing is ever overwritten unseen.
- **Queryable tables stay.** `series` / `maps` (written by `db/pgsync.py` after every
  refresh), the prediction ledger and the context store are unchanged. `data_files` holds
  the files the pipeline works on; `series` / `maps` are the same results as rows, for
  queries.
- **What stays out.** The images (git), the Valve page cache `data/raw/valve/` (local,
  re-fetched from GitHub), candidates and local research reports. Research reports worth
  keeping go to `archive/` in the table (`docs/database/data-archive.md`).

## Who reads and writes what

| Where | Pull | Push | Database wake-ups |
|---|---|---|---|
| Daily refresh | `pull --reset` (after restoring the Actions cache of the working copy: only what changed is downloaded) | everything it changed, after the gates pass | every run |
| Live refresh (15 min) | only when there is no cached copy | only when the run changed a file (`datasync local` tells, without the database) | only when something changed |
| Notes workflow | `pull --reset` | `--only notes_` | every run (daily) |
| Validate (hourly) | only when there is no cached copy | never | normally none |
| CI | `pull --reset` | never | every code push |
| Vercel build | `pull --build` (everything but the page cache: about 1.5 MB) | never | every deploy |

A site build reads Liquipedia's cached pages on demand (`FACEOFF_DATA_STORE=neon`): the
title index `data/raw/pages_index.json` (written by `lpfetch.write_index` before every
push) says which cache file holds each page, and carries the small tables the whole-cache
scans make (team-code aliases, team icons, page redirects: `collect_liquipedia.scan_tables`),
so a build opens only the pages it reads text from: 42 of 878 (2.1 MB) on 2026-10-26, where
the older index, which listed the files the scans needed, had grown to 757 (16.9 MB). The
tables grow with team codes, not with the page count. File bodies are read in binary
(`queries.data_get`): text format sends bytea as hex, twice the size. Measured: the bundle
built that way is byte-identical to one built from the full working copy, and to one built
with the older index (a build falls back to scanning when the index has no tables).

The refreshes no longer push to git (only new images are committed), so they start the
site build themselves with the Vercel deploy hook after publishing.

## Working locally

```sh
python db/datasync.py pull      # first: the data from Neon (DATABASE_URL in .env)
...                             # build, run checks, edit a hand-kept file
python db/datasync.py status    # what differs between this copy and Neon
python db/datasync.py push      # publish a file changed by hand (roster_overrides.json, ...)
```

Hand-kept files (`roster_overrides.json`, `inactive_teams.json`, `team_logos.json`,
`hltv_players.json`, `ledger_dispositions.json`) are edited in the working copy and
published with `push`. Pull before editing: a push of a file Neon changed since your last
pull is refused for that file.

## Cut-over (once)

The workflows, `vercel.json` and `.gitignore` in this change assume the data is in Neon.
Order matters, so no refresh writes JSON to git after the import:

1. **Secrets.**
   - GitHub, Settings → Secrets and variables → Actions: `DATABASE_URL` (already set) and
     `VERCEL_DEPLOY_HOOK` (Vercel → Project → Settings → Git → Deploy Hooks → create one for
     `main`, copy its URL).
   - Vercel, Project → Settings → Environment Variables: `DATABASE_URL`, Production only,
     marked Sensitive. Since 2026-10-27 this is **not** the owner URL: it is the read-only
     `faceoff_build_reader` login (migration 0008, `python db/roles.py url reader --out
     .env.reader`), because the build only reads (docs/security/03-supabase-storage.md).
   - GitHub secrets, since 2026-10-27 (docs/security/06-open-database.md): `DATABASE_URL_READ`
     (the reader: ci, validate), `DATABASE_URL` (the writer `faceoff_writer`, `python db/roles.py
     url writer --out .env.writer`: the refresh workflows) and `DATABASE_URL_ADMIN` (the owner:
     migrate steps only). The owner URL is nowhere else but the local `.env`.
2. **Pause the refreshes.** In the Actions tab, disable `Daily data refresh`,
   `Live tournament refresh` and `Notes facts` (or wait until none is running and push
   right after step 3).
3. **Import the newest data** (the last refresh's commit) and check it:
   ```sh
   git fetch origin
   python db/migrate.py                              # 0004 (already applied on Neon)
   python db/datasync.py import --from-git origin/main
   python db/datasync.py status                      # 0 differ
   ```
4. **Untrack the data and push** (the files stay on disk as the working copy):
   ```sh
   git rm -r --cached data -q
   git add data/raw/media data/SOURCES.md .gitignore
   git add -A                                        # the code of this change
   git commit -m "Data lives in Neon"
   git push
   ```
5. **Re-enable the workflows** and run `Daily data refresh` by hand once. It pulls from
   Neon, publishes, calls the deploy hook; the Vercel build pulls from Neon. Check the run
   and the site.
6. Later, and only if wanted: rewrite git history to drop the old data blobs (the repo
   keeps every past version of the data until then).

## Rollback

Revert the cut-over commit and run `python db/datasync.py pull` then commit `data/`: the
files in Neon are exactly the files git used to hold.
