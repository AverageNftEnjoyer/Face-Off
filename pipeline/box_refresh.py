#!/usr/bin/env python3
"""
box_refresh.py -- the live tournament refresh on the Lightsail box (docs/major/tech.md 1.4, P1).

The same steps as .github/workflows/live-refresh.yml, run every 3 minutes by
engine/deploy/faceoff-liverefresh.timer in its own writable checkout
(/var/lib/faceoff-refresh/app; the engine's /opt/faceoff/app stays read-only), at 0 Actions
minutes. One run:

  0. A lock (state/lock, flock): a run still going makes the next one exit at once.
  1. The pending deploy hook (step 7's debounce) is sent first, even by an idle run.
  2. Gate (a child process, so its memory is returned): the live refresh's own rule,
     refresh_scope.live_titles (events.watch_windows: 30 min before a match until it is
     finished or 12 / 24 h after its start), plus market_record's --live window (a match
     starting within 6 h or started within 4 h). Neither open: one "idle" line, nothing else
     (no Liquipedia, no Neon, no Polymarket).
  3. Base: `datasync pull` (live) / `pull --reset` (shadow) when the copy was never synced or
     the site's status.json (Vercel's CDN, no database) shows a matches.json this copy never
     held (the daily refresh published: new events, moved times), both checked before the
     gate; and at most every PULL_EVERY_MIN inside a window (pages the daily refresh pushed).
  4. `daily_refresh.py --live` (Liquipedia through collectors/lpfetch.py: its cache, 2.5 s gap,
     one short retry), only while a watch window is open.
  5. Changed? live: `datasync local` (no database); shadow: the files before and after step 4.
     `checks/results_complete.py` (warnings only; its report is put back when nothing changed,
     as the Actions run discards it, so it never makes a run "changed" by itself).
  6. Only when changed: `checks/data_gates.py --old-store` -> live: `db/pgsync.py` (soft),
     `datasync push` (rc 3: `pull --reset`, the next run redoes it).
  7. The Vercel deploy hook, only when the push wrote something: at most one per
     HOOK_GAP_MIN and HOOK_DAY_CAP a UTC day (Vercel Hobby: 60 hook triggers an hour, 100
     deployments a day, Jack's pushes and the Actions deploys included); a held one is sent by
     a later run. Through collectors/netsafe.py (https, api.vercel.com only); the URL is never
     printed.
  8. `edge/market_record.py --live --no-wait` (mapping of new pairings, moved starts, one book
     snapshot, price windows; the engine records in-play books every 5 s) inside its window,
     right after a published change, else at most every MARKET_EVERY_MIN.
  9. `daily_refresh.py --check-status --max-stale-minutes 30` (a warning only).
 10. One summary line to the journal (stdout) and state/last.json. Exit 1 (the unit shows
     "failed" until the next good run) when the refresh, the gates or the push failed.

Modes (FACEOFF_REFRESH_MODE in /etc/faceoff/refresh.env, or a flag; default shadow):
  live    publishes: pgsync, push, deploy hook, market_record writes.
  shadow  builds and gates (reads Neon), never writes it and never calls the hook:
          market_record --dry-run (Polymarket reads only); "would publish" / "would deploy"
          lines show when a live run would have done so (the dry runs of 2026-11-15 and
          2026-11-17 to 20).
  --offline  shadow with no database at all (local checks): the gates compare with this
          run's starting matches.json, no pull, market_record --dry-run.

Growth: the state folder is fixed size (lock, hook.json, last.json, a 100-entry hash list);
the journal gets one line a run (480 a day at most, journald keeps 14 days, 200 MB).

USAGE (repo root):  python pipeline/box_refresh.py [--live | --shadow | --offline] [--force]
                    [--state DIR]        (default FACEOFF_REFRESH_STATE, else a temp folder)
         box:       systemctl start faceoff-liverefresh   (engine/deploy/refresh-install.sh)
Stdlib only (the steps it runs use psycopg, as on Actions).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

HOOK_GAP_MIN = 10        # at most one Vercel build per this many minutes...
HOOK_DAY_CAP = 75        # ...and this many a UTC day (Hobby: 100 deployments a day, all sources)
MARKET_EVERY_MIN = 15    # market_record pass inside its window when nothing was published
PULL_EVERY_MIN = 30      # inside a window: take what other runs (the daily refresh) published
SEEN_CAP = 100           # matches.json hashes this copy has held (status.json pull trigger)
SITE = os.environ.get("FACEOFF_SITE_URL", "https://faceoffcs.com").rstrip("/")
HOOK_HOSTS = {"api.vercel.com"}
STEP_TIMEOUT = {"gate": 120, "pull": 600, "repull": 600, "refresh": 300, "local": 120, "complete": 120, "gates": 180,
                "pgsync": 180, "push": 300, "market": 240, "status": 60}
COVERAGE = os.path.join(paths.DATA, "results_coverage.json")
MATCHES = os.path.join(paths.DATA, "matches.json")


def _now():
    return datetime.now(timezone.utc)


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s):
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _mins_since(s, now):
    t = _parse(s)
    return (now - t).total_seconds() / 60 if t else float("inf")


# ------------------------------------------------------------------ state (fixed size)

def _load(state, name):
    try:
        with open(os.path.join(state, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(state, name, obj):
    path = os.path.join(state, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _lock(state):
    """An exclusive flock on state/lock (Linux), or None when another run holds it. Off Linux
    (a local check on Windows) there is no lock."""
    try:
        import fcntl
    except ImportError:
        return open(os.path.join(state, "lock"), "a")
    f = open(os.path.join(state, "lock"), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


# ------------------------------------------------------------------ steps

def _env(out_file=None):
    env = dict(os.environ)
    env["FACEOFF_DATA_BY"] = "box live refresh"
    for k in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_ACTIONS", "GITHUB_RUN_ID"):
        env.pop(k, None)
    if out_file:
        env["GITHUB_OUTPUT"] = out_file      # datasync's dirty= / changed= outputs, read back below
    return env


def run(step, args, log, outputs=False):
    """Run one repo script as a child (python -I -B, cwd = the repo root). -> (rc, output text,
    {key: value} of its GITHUB_OUTPUT lines). The output goes to the journal only on failure."""
    out_file = None
    if outputs:
        fd, out_file = tempfile.mkstemp(prefix="box-refresh-", suffix=".out")
        os.close(fd)
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, "-I", "-B", *args], cwd=paths.ROOT, env=_env(out_file),
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=STEP_TIMEOUT.get(step, 300))
        rc, text = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        rc, text = 124, f"{e.stdout or ''}{e.stderr or ''}\n{step}: timed out after {STEP_TIMEOUT.get(step)} s"
    kv = {}
    if out_file:
        try:
            with open(out_file, encoding="utf-8") as f:
                kv = dict(line.strip().split("=", 1) for line in f if "=" in line)
        finally:
            os.remove(out_file)
    log["steps"][step] = {"rc": rc, "s": round(time.time() - t0, 1)}
    if rc != 0:
        tail = [ln for ln in text.strip().splitlines() if ln.strip()][-12:]
        for ln in tail:
            print(f"  {step}: {ln}")
    return rc, text, kv


def gate(force=False):
    """The windows (printed as one JSON line by --gate, in a child): watch-window titles and the
    number of matches inside market_record's --live window."""
    import refresh_scope as RS
    import events as E
    import market_record as MR
    now = _now()
    evs = E.discover()                       # one parse of the page cache (~3 s) for both rules:
    E.discover = lambda *a, **k: evs         # this child process only, which exits right after
    live = sorted(RS.live_titles(date.today(), now=now, force=force))
    n_due = MR.due(MR._local_events(None), now, MR.WINDOW_BEFORE, MR.BOOK_BACK)
    return {"live": live, "market_due": n_due}


def matches_hash():
    """sha1-12 of data/matches.json, as the page's data_hash (checks/validate_freshness.local_hash)."""
    try:
        with open(MATCHES, "rb") as f:
            return hashlib.sha1(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]
    except OSError:
        return None


def site_hash():
    """data_hash of the deployed status.json (Vercel's CDN: no database), None on any failure."""
    import netsafe
    from urllib.parse import urlsplit
    try:
        url = SITE + "/status.json"
        with netsafe.open(url, {urlsplit(url).hostname}, headers={"User-Agent": "faceoff-box-refresh"},
                          timeout=20, max_bytes=512 * 1024) as r:
            return json.loads(r.read().decode("utf-8")).get("data_hash")
    except Exception:  # noqa: BLE001  (a trigger only: no answer = no pull)
        return None


def fingerprint():
    import datastore as DS
    return DS.scan()


def send_hook(url):
    """POST the Vercel deploy hook. -> None on success, else a short reason (never the URL)."""
    import netsafe
    try:
        with netsafe.open(url, HOOK_HOSTS, data=b"", method="POST", timeout=30, max_bytes=64 * 1024) as r:
            r.read()
        return None
    except netsafe.NetRefused as e:
        return f"refused: {str(e).split(':')[0]}"
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {getattr(e, 'code', '')}".strip()


def hook_due(h, now):
    """(may send now, reason when held) for a pending deploy."""
    day = now.date().isoformat()
    n = h.get("n", 0) if h.get("day") == day else 0
    if n >= HOOK_DAY_CAP:
        return False, f"held (day cap {HOOK_DAY_CAP})"
    gap = _mins_since(h.get("last"), now)
    if gap < HOOK_GAP_MIN:
        return False, f"held ({HOOK_GAP_MIN - gap:.0f} min of debounce left)"
    return True, None


def deploy(state, now, mode, want):
    """Step 1 / 7: mark a deploy pending when `want`, then send the pending one if the debounce
    allows. Shadow keeps its own file and only says what it would do. -> a short status."""
    name = "hook.json" if mode == "live" else "hook-shadow.json"
    h = _load(state, name)
    if want and not h.get("pending"):
        h["pending"], h["pending_since"] = True, _iso(now)
    if not h.get("pending"):
        return "none"
    ok, why = hook_due(h, now)
    if not ok:
        _save(state, name, h)
        return why
    if mode == "live":
        url = os.environ.get("VERCEL_DEPLOY_HOOK", "").strip()
        if not url:
            _save(state, name, h)
            return "held (VERCEL_DEPLOY_HOOK is not set)"
        err = send_hook(url)
        if err:
            _save(state, name, h)
            return f"failed ({err}); retried next run"
    day = now.date().isoformat()
    h["n"] = (h.get("n", 0) if h.get("day") == day else 0) + 1
    h.update({"day": day, "last": _iso(now), "pending": False, "pending_since": None})
    _save(state, name, h)
    return ("sent" if mode == "live" else "would send") + f" ({h['n']} today)"


# ------------------------------------------------------------------ one run

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--gate" in argv:
        print(json.dumps(gate(force="--force" in argv)))
        return 0
    offline = "--offline" in argv
    mode = ("shadow" if offline or "--shadow" in argv else "live" if "--live" in argv
            else (os.environ.get("FACEOFF_REFRESH_MODE") or "shadow").strip().lower())
    if mode not in ("live", "shadow"):
        print(f"box refresh: FACEOFF_REFRESH_MODE must be live or shadow, not {mode!r}")
        return 2
    force = "--force" in argv
    state = (argv[argv.index("--state") + 1] if "--state" in argv
             else os.environ.get("FACEOFF_REFRESH_STATE") or os.path.join(tempfile.gettempdir(), "faceoff-box-refresh"))
    os.makedirs(state, exist_ok=True)
    lock = _lock(state)
    if lock is None:
        print("box refresh: skipped, the previous run is still going")
        return 0
    try:
        return _run(state, mode, offline, force)
    finally:
        lock.close()


def _run(state, mode, offline, force):
    t0, now = time.time(), _now()
    log = {"at": _iso(now), "mode": mode + (" offline" if offline else ""), "steps": {}}
    st = _load(state, "state.json")
    say = []
    if not offline and not os.environ.get("DATABASE_URL"):
        say.append("no DATABASE_URL: offline shadow run")
        offline, mode = True, "shadow"
        log["mode"] = "shadow offline"

    # 1. a deploy held back by the debounce goes out even when nothing else runs
    hook = deploy(state, now, mode, False)
    seen = st.setdefault("seen", [])

    def pull(reason, site=None):
        rc, _, _ = run("pull", ["db/datasync.py", "pull"] + (["--reset"] if mode == "shadow" else []), log)
        say.append(f"pull ({reason}): {'ok' if rc == 0 else f'FAILED rc {rc}'}")
        if rc == 0:
            st["pulled"] = _iso(now)
            if site:            # taken (or kept a local edit over it: the next push settles that): never again
                seen.append(site)

    # 2. the base, before the gate reads it: a copy never synced, or one the site shows is behind
    #    (another run published a matches.json this copy never held: new events, moved times)
    if not offline:
        import datastore as DS
        if not DS.load_state():
            pull("never synced")
        else:
            sh = site_hash()
            if sh and sh != matches_hash() and sh not in seen:
                pull(f"the site shows matches.json {sh}, which this copy never held", sh)

    # 3. the windows
    rc, text, _ = run("gate", ["pipeline/box_refresh.py", "--gate"] + (["--force"] if force else []), log)
    try:
        g = json.loads(text.strip().splitlines()[-1])
    except (ValueError, IndexError):
        g = None
    if rc != 0 or g is None:
        return _finish(state, log, st, t0, "; ".join(say + [f"gate FAILED (rc {rc})", f"hook {hook}"]), rc or 1)
    in_window = bool(g["live"])
    if not in_window and not g["market_due"]:
        return _finish(state, log, st, t0, "; ".join(say + ["idle: no match in a window", f"hook {hook}"]), 0,
                       quiet=not say)
    # inside a window: what other runs (the daily refresh) pushed meanwhile, e.g. its new pages
    if not offline and in_window and "pull" not in log["steps"] and _mins_since(st.get("pulled"), now) >= PULL_EVERY_MIN:
        pull(f"{PULL_EVERY_MIN} min since the last pull")

    # 4. Liquipedia
    changed, lp, bad = False, None, False
    baseline = os.path.join(state, "baseline-matches.json")
    if in_window:
        before = fingerprint() if mode == "shadow" else None
        if offline and os.path.exists(MATCHES):
            shutil.copyfile(MATCHES, baseline)
        rc, text, _ = run("refresh", ["pipeline/daily_refresh.py", "--live"] + (["--force"] if force else []), log)
        for ln in text.splitlines():
            if "Liquipedia API requests sent:" in ln:
                lp = ln.rsplit(":", 1)[1].strip()
        if rc != 0:
            say.append(f"refresh FAILED rc {rc}")
            bad = True
        # 5. changed? (a failed refresh publishes nothing, as the workflow stops at that step)
        if rc != 0:
            changed = False
        elif mode == "live":
            _, _, kv = run("local", ["db/datasync.py", "local"], log, outputs=True)
            changed = kv.get("dirty") == "true"
        else:
            changed = fingerprint() != before
        cov = None
        if os.path.exists(COVERAGE):
            with open(COVERAGE, "rb") as f:
                cov = f.read()
        if rc == 0:
            rcc, _, _ = run("complete", ["checks/results_complete.py"], log)
            if rcc != 0:
                say.append("results_complete: finished matches missing (warning)")
        if not changed and cov is not None:
            with open(COVERAGE, "wb") as f:     # as Actions: the report alone is never a data change
                f.write(cov)
    say.insert(0, f"Liquipedia {'requests ' + lp if lp is not None else 'not asked'}")

    # 6. gates and publish
    published = False
    if changed:
        old = ["--old", baseline] if offline and os.path.exists(baseline) else ["--old-store"]
        rc, text, _ = run("gates", ["checks/data_gates.py", *old], log)
        if rc != 0:
            say.append("data changed; gates FAILED: nothing published (the last good data stays)")
            bad = True
        elif mode == "shadow":
            say.append("data changed; gates ok; would publish")
            published = True
        else:
            rcs, _, _ = run("pgsync", ["db/pgsync.py"], log)
            if rcs != 0:
                say.append(f"pgsync rc {rcs} (soft)")
            rc, _, kv = run("push", ["db/datasync.py", "push"], log, outputs=True)
            published = kv.get("changed") == "true"
            if rc == 3:
                rcp, _, _ = run("repull", ["db/datasync.py", "pull", "--reset"], log)
                st["pulled"] = _iso(now) if rcp == 0 else st.get("pulled")
                say.append("push: another run changed a file meanwhile; re-pulled, the next run redoes it")
            elif rc != 0:
                say.append(f"push FAILED rc {rc}")
                bad = True
            else:
                say.append("published" if published else "push: nothing new for the database")
    elif in_window:
        say.append("no data change")

    # 7. the deploy hook (debounced)
    if published:
        hook = deploy(state, now, mode, True)
    say.append(f"hook {hook}")

    # 8. market mapping and books
    if g["market_due"] and (published or _mins_since(st.get("market"), now) >= MARKET_EVERY_MIN):
        args = ["edge/market_record.py", "--live", "--no-wait"] + (["--dry-run"] if mode == "shadow" or offline else [])
        rc, text, _ = run("market", args, log)
        line = next((ln.split("market_record: ", 1)[-1] for ln in reversed(text.splitlines())
                     if ln.startswith("market_record: mapping ") or "nothing to record" in ln), "")
        mapped = line.split(";")[0].replace("mapping ", "") if line.startswith("mapping ") else line[:80]
        say.append(f"market_record {'ok' if rc == 0 else f'FAILED rc {rc}'}" + (f" ({mapped})" if mapped else ""))
        st["market"] = _iso(now)

    # 9. live pages current?
    if in_window:
        rc, text, _ = run("status", ["pipeline/daily_refresh.py", "--check-status", "--max-stale-minutes", "30"], log)
        if rc != 0 or "warning" in text:
            say.append("live pages STALE (Liquipedia refused; the next run retries)")

    return _finish(state, log, st, t0, "; ".join(say), 1 if bad else 0,
                   windows=f"{len(g['live'])} live pages, {g['market_due']} market-due")


def _peak_mb():
    """The largest resident size of this process or any one step (Linux; None elsewhere)."""
    try:
        import resource
    except ImportError:
        return None
    kb = max(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return round(kb / 1024)


def _finish(state, log, st, t0, text, rc, windows=None, quiet=False):
    log["took_s"] = round(time.time() - t0, 1)
    log["peak_mb"] = _peak_mb()
    log["summary"] = text
    st["last"] = log["at"]
    seen = st.setdefault("seen", [])
    h = matches_hash()
    if h and h not in seen:
        seen.append(h)
    st["seen"] = seen[-SEEN_CAP:]
    _save(state, "state.json", st)
    _save(state, "last.json", log)
    steps = " ".join(f"{k}={v['s']}s" for k, v in log["steps"].items()) if not quiet else ""
    peak = f", max RSS {log['peak_mb']} MB" if log["peak_mb"] else ""
    print(f"box refresh [{log['mode']}]{' (' + windows + ')' if windows else ''}: {text} "
          f"[{log['took_s']} s{peak}{'; ' + steps if steps else ''}]")
    return rc


if __name__ == "__main__":
    sys.exit(main())
