# 15. Path traversal

**Verdict:** Not exposed (but must stay that way). No request from a visitor reaches a file path anywhere: the
two API functions only look values up in dictionaries already in memory, and every file name the build makes
from a scraped name is cut down to `[a-z0-9-]` first. Two internal trust gaps let someone who can already
**write to the Neon database** steer a file path. One reads any file on the Vercel build machine (including
`/proc/self/environ`, the build's secrets) into the public `img/` folder. The other writes outside `data/`,
on Windows only. Neither can be reached by an anonymous visitor.

**Severity if exploited:** High. The build-time read publishes every Vercel build environment variable to the
public site; a write outside `data/` would overwrite code the CI and the build then run.

## In plain English

Path traversal is when a program builds a file name out of something an outsider controls, and the outsider
slips in `../` ("go up one folder") or a full path such as `/etc/passwd`. The program then opens a file it was
never meant to touch. The attacker can **read** files (source code, config, the process's environment
variables with its passwords) or **write** them (replace a script that runs later).

On Face-Off, nothing a visitor types reaches a file name. Team and event names in a request are only looked up
in a list held in memory. The live site's API answered `../../etc/passwd` with "No team named ... in the
bundle". The weaker spots sit deeper. A few file paths come from data stored in our own Neon database. So if
someone ever got the database password, they could use those paths to grab the build server's secrets or to
plant files. Closing that means checking those paths as well, the same way the request inputs are checked.

## How the attack works

- **Mechanism (CWE-22).** Code joins a fixed base folder with an outside value (`base + "/" + name`) and opens
  the result. If `name` is `../../secret`, the operating system resolves the dots and the path leaves the base.
  If `name` is absolute, many path APIs simply throw the base away. Python's `os.path.join("/repo", "/proc/self/environ")`
  returns `/proc/self/environ`. On Windows, a component such as `C:` resets the drive:
  `os.path.join(r"D:\Face-Off\data", "C:", "Users")` gives `C:Users`, a drive-relative path on another disk.
- **Encoded variants** get past filters that check the raw string. These are `%2e%2e%2f` (`../`), `..%5c` (`..\`),
  double encoding `%252e%252e%252f` (decoded twice, by two layers), overlong UTF-8 `..%c0%af`, and a NUL byte
  `%00` that cuts off an appended extension (OWASP).
- **Real incidents.** Apache HTTP Server 2.4.49 (CVE-2021-41773) normalised a path before decoding it fully, so
  `/cgi-bin/.%2e/.%2e/etc/passwd` escaped the document root. With CGI on, it became remote code execution, and
  it was exploited in the wild within days. The 2.4.50 fix was incomplete (CVE-2021-42013: `%%32%65`).
- **Data-driven traversal.** The input does not have to come from an HTTP request. Any value from a less trusted
  store (a scraped page, a database row, an archive entry: "zip slip") that becomes a file name is the same bug.
- **Client-side path traversal (CSPT).** Page JavaScript builds a `fetch()` URL from a URL fragment, and
  `../` redirects the request to another endpoint on the same origin, sending along the visitor's credentials.
  This matters once the site has authenticated endpoints.

## Does it apply to Face-Off?

### 1. `api/notes_api.py` (public, GET): safe

- No request value is used as a path. `_answer` (`api/notes_api.py:120-159`) reads `v, team, a, b, asof, day,
  event, limit`. Every one is capped at 80 characters (`_param`, `:102-110`). `v` must match `^[0-9a-f]{12}$`
  (`:53`, `:124`), and `asof`/`day` must match `^\d{4}-\d{2}-\d{2}$` (`:52`, `:130`, `:138`).
- Team names are resolved against the in-memory snapshot only (`insights/notes.py:506-521` `_resolve`: set
  membership, case-folded dict, alias dict, `difflib`). `event` is compared and echoed (`insights/notes.py:216`,
  `:576`), never opened.
- The only files the function opens are fixed: `SNAPSHOT = viewer/notes-inputs.json` (`:49`, `:66-71`). The
  fallback fetch `https://{VERCEL_URL}/notes/inputs-{version}.json` (`:80`) uses `version` only after it
  passes the 12-hex regex. The host comes from Vercel's environment, not from the request.
- `do_GET` uses only `urlparse(self.path).query` (`:178-180`). The request path is ignored, so
  `/%2e%2e/%2e%2e/api/_beta.py` cannot select a file.
- The function bundle excludes `data/**`, `public/**` and the rest (`vercel.json` `functions`). Even a future
  bug would find little to read beyond the code itself.

### 2. `api/edge_api.py` and `api/_beta.py`: safe

They read only the `Authorization` header and the `FACEOFF_BETA_KEYS` env var (`api/_beta.py:46-80`). No file
access per request. `_beta.py`'s CLI writes nothing to disk.

### 3. Local `--serve` modes: safe

Both use `BaseHTTPRequestHandler` with a custom `do_GET` that serves JSON from the handler, not files. They bind
`127.0.0.1` only (`api/notes_api.py:209`, `api/edge_api.py:88`). Repo-wide, there is no
`SimpleHTTPRequestHandler`, `send_file` or static file server (grep of `*.py`, `*.sh`, `*.yml`).

### 4. Build scripts that make file names from data values: safe today

| Writer | File name from | Why it cannot escape |
|---|---|---|
| `viewer/build_viewer.py:1045-1049` `pair_shards` | team slug, event slug | `events.slug` = `re.sub(r"[^a-z0-9]+", "-", s.lower())` (`collectors/events.py:154-155`); slug collisions abort (`:1022-1024`) |
| `viewer/sim_build.py:136-138` | `E.slug(team)` | same slug function |
| `context/context_export.py:101-110` | index slug | explicit guard: skips a slug that is empty, contains a separator or starts with `.` |
| `viewer/build_viewer.py:112-120` `ImageWriter.put` | SHA-256 of the bytes | content hash only |
| `viewer/build_viewer.py:1124-1129` notes copy | `notes['v']` | the version hash |
| `collectors/lpfetch.py:70-85`, `pipeline/lower_refresh.py:287` | SHA-1 of the query | hash only |
| `collectors/fetch_assets.py:208-216` `download` | `teams/<file_slug>`, `maps/<file_slug>`, `events/<file_slug>`, `flags/<cc>` | `file_slug` is the same slug function; ext is taken from the URL's last segment, so it holds no `/` |

A crafted team or player name in scraped data (e.g. a Liquipedia page called `../../api/x`) therefore cannot
write outside `public/` or `data/raw/media/`. It becomes `api-x`.

One weak spot here: **flags** use the raw scraped value. `flag = p.get("flag", "").strip().lower()`
(`collectors/fetch_assets.py:107`) becomes `"flags/" + c` (`:369`) without slugging. Today this is safe only
indirectly:
(a) a file is downloaded only if Liquipedia returns an image URL for `File:<Cc> hd.png` (`:330`, `:348`), and
MediaWiki rejects titles that start with `../` or contain `/../` (Manual:Page title);
(b) the extension is glued on after the join (`:213`), so a trailing `..` becomes `...png`.
That relies on another site's rules. And on Windows, a flag such as `c:x` would reset the drive in
`os.path.join`. The fix is to validate it (Fix plan step 3).

### 5. Gap A: a database value becomes a file the public build reads (any file on the build machine)

The chain:

1. `data/team_logos.json` lives in Neon (`db/datastore.py` `managed`; ARCHITECTURE.md data table). Each entry's
   `"file"` is a free-form path.
2. `fetch_assets.local_logos` (`collectors/fetch_assets.py:246-253`) keeps any entry whose
   `os.path.exists(os.path.join(ROOT, v["file"]))` is true. An absolute path (`/proc/self/environ`, `/etc/passwd`)
   or a `../` path passes, because `join` drops `ROOT` for an absolute component.
3. That raw string is written into `viewer/assets.json` as the team's icon `path`/`dark_path`
   (`collectors/fetch_assets.py:361-362`, `:399-401`). The daily refresh runs this (`pipeline/daily_refresh.py:593-595`)
   and **commits and pushes `viewer/assets.json` automatically** (`.github/workflows/daily-refresh.yml:266-279`),
   which triggers a Vercel deploy.
4. On Vercel, `build_viewer.team_logos` calls `imw.url(path)` (`viewer/build_viewer.py:154-161`).
   `ImageWriter.url` opens `os.path.join(ROOT, rel)` and copies the bytes to `public/img/<hash>.png`
   (`viewer/build_viewer.py:102-110`). It checks the extension only to pick a suffix, not to refuse.
   The page's `DATA` then links that file as the team's logo.

Result: anyone with write access to the `data_files` table could publish
`/proc/self/environ` of the Vercel build. That is every build environment variable, including `DATABASE_URL`
(the build runs `datasync pull`, `scripts/vercel-build.sh:2`) and `FACEOFF_BETA_KEYS` (hashes). In future it
would include any payment or LLM key. Today that attacker already holds `DATABASE_URL`, so the gain is
everything else in the Vercel environment, plus a way to keep access after the database password is rotated.
A person with push access to the repo could do the same by editing `assets.json`, but they can also edit code.
So the repo is not the boundary that matters. The database is, because more systems hold its credential (every
workflow and Vercel).

### 6. Gap B: database `path` column becomes a local write (Windows only)

`datasync pull` writes every row the database lists. `DS.write_local(p, data)` (`db/datasync.py:60-76`,
`db/datastore.py:110-118`) uses `local(relpath) = os.path.join(paths.DATA, *relpath.split("/"))`
(`db/datastore.py:58-60`). It also deletes paths (`db/datasync.py:81-83`). The code itself does no
containment check. The database does one: the table's `CHECK (path <> '' AND path !~ '(^/|\\|\.\./|^\.\.$)')`
(`db/migrations/0004_data_files.sql:12`) blocks a leading `/`, any backslash, any `../` and a bare `..`.
I tested the same regex in Python: `../a`, `a/../b`, `/etc` and `a\b` are blocked. That closes traversal on the
Linux runners and on Vercel. It does **not** block a drive letter. On Jack's Windows machine, a row named
`raw/C:/Users/Jack/AppData/.../x` maps to `C:Users\Jack\AppData\...\x` (checked with `ntpath.join`), outside
the repo, on another drive. It also allows `name:stream` (NTFS alternate data streams). Exploiting this needs
database write access and a local `datasync pull` on Windows. I could not confirm that the live Neon table
actually has the CHECK (I did not connect to the database). The verify query is in the Fix plan.

### 7. Page JavaScript (client-side path traversal): safe

Lazy fetches build URLs only from values the page's own index lists. `pairCode` (`viewer/template.html:4818-4826`)
requires `ix.p` / `ix.e[ev]` to contain the team. `viewTeam` (`:7839-7847`) requires the URL-hash slug to be in
`BY_SLUG` or `ctx/index.json`'s `bySlug` before it fetches `ctx/teams/<slug>.json`. The notes query string uses
`encodeURIComponent` (`:7319`). And the only authenticated call (`/api/edge_api`) uses a fixed URL (`:6020`).

### 8. Live checks against https://faceoffcs.com (8 requests)

Every request, including a plain `GET /` and `GET /api/notes_api?team=Vitality`, returned the Vercel Security
Checkpoint. This happened with curl's default User-Agent and with a browser User-Agent:

```
GET /api/notes_api?team=../../etc/passwd
HTTP/1.1 403 Forbidden
Server: Vercel
X-Vercel-Mitigated: challenge
<title>Vercel Security Checkpoint</title>
```

The same 403 challenge came back for `team=%2e%2e%2f%2e%2e%2fetc%2fpasswd`, `a=..%2F..%2Fapi%2F_beta.py&b=Vitality`,
`team=..%5c..%5cvercel.json`, `team=Vitality&event=../../../proc/self/environ`, `v=../../../../x&team=Vitality`
and `team=%252e%252e%252f`. Vercel's bot protection or Attack Challenge Mode is on (possibly set off by the
parallel audit traffic), so the function was never reached from a script. I did not try to get past it.

To test the same handler code, I ran it locally (`python api/notes_api.py --serve --port 8799`) and sent the
same parameters, then stopped the server:

| Query | Status | Body |
|---|---|---|
| `team=../../etc/passwd` | 404 | `UNKNOWN_TEAM: No team named '../../etc/passwd' in the bundle.` |
| `team=%2e%2e%2f%2e%2e%2fetc%2fpasswd` | 404 | same (decoded once, then a dict lookup) |
| `a=..%2F..%2Fapi%2F_beta.py&b=Vitality` | 404 | `No team named '../../api/_beta.py'` |
| `team=..%5c..%5cvercel.json` | 404 | `No team named '..\\..\\vercel.json'` |
| `team=%252e%252e%252f` (double) | 404 | `No team named '%2e%2e%2f'` (no second decode) |
| `team=%00../../x` | 404 | `No team named '\x00../../x'` |
| `team=C:%5cWindows%5cwin.ini` | 404 | `UNKNOWN_TEAM` |
| `team=Vitality&event=../../../proc/self/environ` | 200 | normal Team Vitality notes; `event` echoed as text |
| `v=../../../../x&team=Vitality`, `v=..%2f..%2f..%2fx1234&...` | 400 | `v must be the 12-hex inputs_version.` |
| `team=Vitality&day=../../x` | 400 | `BAD_DATE` |
| `team=Vitality&asof=..%2f..%2f` | 400 | `BAD_DATE` |
| path `/../../vercel.json` (`--path-as-is`) | 400 | `Pass a and b (a matchup) or team.` (path ignored) |
| path `/%2e%2e/%2e%2e/api/_beta.py?team=Vitality` | 200 | normal notes JSON (path ignored) |

No response contained file contents. (Echoing `event` and the bad team name back is a reflection issue for the
XSS/output-encoding item, not a traversal: the response is `application/json` with `nosniff`.)

## Fix plan

1. **Contain `ImageWriter.url` (closes Gap A at the reader).** In `viewer/build_viewer.py:102-110`, resolve the
   path and refuse anything outside `data/raw/media/` or the repo's known image folders, or with a non-image
   extension. A sketch: `p = os.path.realpath(os.path.join(ROOT, rel))`, then require
   `os.path.commonpath([p, MEDIA_ROOT]) == MEDIA_ROOT` and `ext in EXTS`, else `raise SystemExit(f"image path
   outside data/raw/media: {rel!r}")`. Failing the build is right: it is a data integrity error.
   *Verify:* a throwaway script calls `ImageWriter(tmp).url("/etc/passwd")`, `url("../vercel.json")` and
   `url("data/raw/media/teams/x.txt")`, and each raises. A normal build still writes the same `img/` set
   (diff the file list before and after).
2. **Validate `team_logos.json` at the source.** In `collectors/fetch_assets.local_logos` (`:246-253`), accept only
   entries whose `file` matches `^data/raw/media/teams/[a-z0-9-]+\.(png|jpg|jpeg|svg|webp)$`, and warn and skip
   the rest. The same rule fits `checks/` (e.g. alongside `roster_overrides_check.py`) so CI catches a bad entry
   before the daily refresh commits `assets.json`. *Verify:* a scratch copy with `"file": "/proc/self/environ"`
   is skipped and the check fails on it.
3. **Validate flag codes.** In `collectors/fetch_assets.py:107` (and the event-participant flags at `:329`), keep
   a flag only if it matches `^[a-z]{2,3}(-[a-z]{2,3})?$` (or slug it with `file_slug`), so the download name
   never depends on MediaWiki's title rules. *Verify:* a scratch call with `flag="../x"` or `"c:x"` yields no
   download and no path outside `data/raw/media/flags/`.
4. **One containment helper for database paths (closes Gap B).** In `db/datastore.py`, make `local(relpath)`
   reject anything that is not a safe relative posix path. For each component: no `""`, `.` or `..`, no `:`,
   no `\`, and no leading drive. Then assert that `os.path.commonpath([abspath(result), paths.DATA]) == paths.DATA`.
   `write_local`, `fetch`, `fetch_all` and `datasync.pull`'s delete loop all go through `local()`, so one change
   covers them. *Verify:* scratch calls `local("raw/C:/x")`, `local("../api/x")` and `local("a/../../b")` raise,
   and `datasync pull` on a clean copy downloads the same number of files as before.
5. **Tighten the database constraint to match**, in a new migration
   (`db/migrations/00NN_data_files_path.sql`): `ALTER TABLE data_files ADD CONSTRAINT data_files_path_safe CHECK
   (path ~ '^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$' AND path !~ '(^|/)\.\.?(/|$)')`. That allows exactly the
   characters real data paths use and forbids `:`, spaces, `.` and `..` segments. First run
   `SELECT path FROM data_files WHERE path !~ '<new pattern>'` to confirm no existing row breaks it.
   *Verify:* `SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'data_files'::regclass;`
   shows both the 0004 CHECK and the new one (this also answers whether 0004's CHECK is live, which I could
   not check).
6. **Keep the API's shape.** `api/notes_api.py` is safe because it never opens request-derived paths. Keep it so:
   any future endpoint that serves files maps an ID to a file through an index (as `DATA.pshard` does), and never
   joins a request value into a path. A small guardrail script in `checks/` could flag
   `open(`/`os.path.join(` in `api/*.py` that is not on a short allowlist (today: `SNAPSHOT`). Add it only if
   Jack wants the extra check.

## Future risk

- **Accounts and paid tier.** Avatars, uploads or per-user exports are the classic traversal surface. Store them
  under server-generated IDs (UUID or content hash), never the user's file name. Keep them in object storage, not
  the function filesystem. Check the extension and size, and serve them from a separate origin.
- **Chatbot ("Ask" mode).** If the model gets tools that read data files ("open team X's file"), the tool must
  take a team name, resolve it through the same allowlist as `_resolve` / `BY_SLUG`, and build the path itself.
  A prompt-injected `../../.env` must hit a dictionary lookup, not `open()`. Never give the model a generic
  "read file" tool.
- **Live Edge and authenticated endpoints.** Once `/api/edge_api` returns data per beta key, client-side path
  traversal starts to matter. Keep fetch URLs built from index-listed values (as the page does now), and never
  from `location.hash` text directly.
- **More scraped sources (HLTV handles, bo3.gg, Polymarket slugs).** Any new per-player, per-market or
  per-event file must go through `events.slug` / `file_slug` (or a hash), with the collision check `pair_shards`
  has. Never use the raw scraped string as a name.
- **More systems holding `DATABASE_URL`.** Each new workflow or host that holds the credential widens Gap A and B.
  That is why steps 1, 2, 4 and 5 should land before the paid tier.

## Sources

- OWASP, Path Traversal: https://owasp.org/www-community/attacks/Path_Traversal
- OWASP Input Validation Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html
- MITRE CWE-22, Improper Limitation of a Pathname to a Restricted Directory: https://cwe.mitre.org/data/definitions/22.html
- Rapid7, CVE-2021-41773 analysis: https://www.rapid7.com/blog/post/ra-cve-2021-41773-analysis/
- Qualys, Apache CVE-2021-41773 and CVE-2021-42013: https://blog.qualys.com/vulnerabilities-threat-research/2021/10/27/apache-http-server-path-traversal-remote-code-execution-cve-2021-41773-cve-2021-42013
- Python docs, `os.path.join` (absolute components and drives reset the path): https://docs.python.org/3/library/os.path.html#os.path.join
- Microsoft, File path formats on Windows (drive-relative paths): https://learn.microsoft.com/en-us/dotnet/standard/io/file-path-formats
- MediaWiki, Manual:Page title (relative-path title restrictions): https://www.mediawiki.org/wiki/Manual:Page_title
- Snyk, Zip Slip (data-driven traversal): https://security.snyk.io/research/zip-slip-vulnerability
- Doyensec, Client-Side Path Traversal: https://blog.doyensec.com/2024/07/02/cspt2csrf.html
