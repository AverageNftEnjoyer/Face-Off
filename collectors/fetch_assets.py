#!/usr/bin/env python3
"""
Fetch the viewer's visual assets and roster data from Liquipedia, politely.

  * team pages (wikitext): logo file names (light + dark), location, active
    CS2 roster (id, real name, flag, IGL / coach), stand-ins table rows
  * map pages: the map's infobox image
  * Template:Flag/<cc>: flag image per nationality
  * imageinfo with iiurlwidth: Liquipedia serves a server-side thumbnail URL,
    so we download small images (logos ~160px, maps ~640px, flags ~36px)

All API calls go through collectors/lpfetch.py (descriptive UA, >= 2.5 s apart,
cached under data/raw/pages/). Image downloads are cached under
data/raw/media/ and spaced >= 1.5 s apart. Writes
viewer/assets.json (no image bytes; the build step embeds them).

Logos and map images are the property of their owners (team trademarks,
Valve). Used here in a non-commercial fan page with attribution to Liquipedia.

USAGE:
    python collectors/fetch_assets.py [--offline]
"""

import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import collect_liquipedia as C  # noqa: E402
import lpfetch  # noqa: E402
import netsafe  # noqa: E402

OFFLINE = "--offline" in sys.argv
MEDIA = os.path.join(ROOT, "data", "raw", "media")
EVENT = "ESL/Pro League/Season 24"
# dataset map name -> Liquipedia map page, only where the two differ
# (any other map is looked up under its own name)
MAP_PAGES = {"Dust2": "Dust II"}
# square icons whose names don't follow the " full" pattern (found on Liquipedia
# commons; each is the same mark as the team's current full logo). Vitality is
# left on its 2026 wordmark: the only square icons predate the 2026 rebrand.
ICON_OVERRIDES = {
    "FURIA": "FURIA Esports allmode.png",
    "Team Falcons": "Team Falcons 2022 allmode.png",
    "Legacy": "Legacy allmode.png",
    # Liquipedia has no text-free icon under the infobox file name for these two;
    # use their emblem files (no wordmark) instead
    "G2 Esports": "G2 Esports 2020 lightmode.png",
    "Team Vitality": "Team Vitality 2023 darkmode.png",
    "HEROIC": "HEROIC 2024 allmode.png",
    "Luminosity Gaming": "Luminosity Gaming 2018 allmode.png",
    "BC.Game Esports": "BC.Game Esports nov 2025 allmode.png",
    "Nemiga Gaming": "Nemiga Gaming 2020logo.png",
    # the CS2 team plays as "100 Thieves Roobet" (Liquipedia); its own mark, not the 100T template icon
    # (Jack, 2026-11-17: "their new logo"), one file for both themes
    "100 Thieves": "100 Thieves Roobet allmode.png",
}
# Hand-picked logos (data/team_logos.json: team -> file in data/raw/media/teams/ +
# where it came from) replace whatever Liquipedia gives that team, in both themes:
# a team whose Liquipedia files are all wordmarks, or whose template has only the
# default silhouette while a real logo exists elsewhere.
TEAM_LOGOS = os.path.join(ROOT, "data", "team_logos.json")
_last_dl = [0.0]


def batched(xs, n):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def strip_markup(s):
    s = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", s or "", flags=re.S)
    s = re.sub(r"\{\{abbr\|([^|}]*)\|[^}]*\}\}", r"\1", s, flags=re.I)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    return s.replace("&nbsp;", " ").strip()


def infobox(txt, name="Infobox team"):
    # editors write both "Infobox team" and "Infobox Team"
    for variant in (name, name[:8] + name[8:].capitalize(), name[:8] + name[8:].lower()):
        for _, body in C.find_templates(txt, variant):
            return C.split_params(body)[1]
    return {}


def active_roster(txt):
    """Players + coach from the first `{{Squad|status=active` block (the CS2 tab
    comes first on Liquipedia team pages)."""
    out = []
    for _, body in C.find_templates(txt, "Squad"):
        pos, nm = C.split_params(body)
        # a staff squad (owners, managers) is not a lineup: a team with only staff
        # listed has no current roster
        if nm.get("status", "").lower() != "active" or nm.get("type", "").lower() == "staff":
            continue
        for _, pb in C.find_templates(body, "Person"):
            _, p = C.split_params(pb)
            out.append({
                "id": strip_markup(p.get("id", "")),
                "name": strip_markup(p.get("name", "")),
                "flag": p.get("flag", "").strip().lower(),
                "igl": p.get("igl", "").strip().lower() in ("y", "yes", "true"),
                "role": strip_markup(p.get("role", "")),
                "joined": strip_markup(p.get("joindate", ""))[:10],
            })
        break
    return out


def team_record(title, txt):
    ib = infobox(txt)
    return {
        "page": title,
        "logo": ib.get("image", "").strip(),
        "logo_dark": ib.get("imagedark", "").strip() or ib.get("image", "").strip(),
        "location": strip_markup(ib.get("location", "")),
        "region": ib.get("region", "").strip(),
        "roster": active_roster(txt),
    }


def cached_event_text(title=EVENT):
    """Tournament pages were cached by collectors/collect_liquipedia.py in batches of 8
    from lp_titles_selected.txt; read them back the same way (no network)."""
    titles = [l.strip() for l in open(os.path.join(ROOT, "data", "raw", "lp_titles_selected.txt"),
                                      encoding="utf-8") if l.strip() and not lpfetch.excluded(l.strip())]
    for b in batched(titles, 8):
        if title in b:
            return lpfetch.wikitext(b, offline=True)[title]
    raise SystemExit(f"{title} is not in lp_titles_selected.txt")


def event_teams():
    txt = cached_event_text()
    codes = set()
    for _, body in C.find_templates(txt, "Match"):
        _, nm = C.split_params(body)
        for k in ("opponent1", "opponent2"):
            kind, code, _ = C.parse_opponent(nm.get(k))
            if kind == "TeamOpponent" and code:
                codes.add(code)
    alias = C.cached_aliases()
    return sorted(alias.get(c, c) for c in codes)


def cached_imageinfo(width):
    """Every cached imageinfo response at this thumbnail width, newest fetch
    last. Offline runs read files from these whatever batch they were fetched
    in (a shorter team list shifts the batches of 50, and so the cache keys)."""
    out = []
    if os.path.isdir(lpfetch.CACHE):
        for fn in os.listdir(lpfetch.CACHE):
            with open(os.path.join(lpfetch.CACHE, fn), encoding="utf-8") as f:
                rec = json.load(f)
            url = rec.get("url", "")
            if "prop=imageinfo" in url and f"iiurlwidth={width}&" in url + "&":
                out.append(rec)
    return [r["response"] for r in sorted(out, key=lambda r: r.get("fetched", ""))]


def imageinfo(files, width):
    """{file title: thumb url} for File: names, one API call per 50."""
    out = {}
    for b in batched(sorted(set(f for f in files if f)), 50):
        resp = lpfetch.query({"action": "query", "prop": "imageinfo", "iiprop": "url",
                              "iiurlwidth": str(width), "redirects": "1",
                              "titles": "|".join("File:" + f for f in b)}, offline=OFFLINE)
        if resp is None:
            # offline batch miss: answer from every cached response at this width
            seen = {}
            for r in cached_imageinfo(width):
                seen.update(_imageinfo_urls(r))
            missing = [f for f in b if f not in seen]
            if missing:
                raise SystemExit("offline: imageinfo not cached for %r" % missing)
            out.update({f: seen[f] for f in b if seen[f]})
            continue
        out.update({k: v for k, v in _imageinfo_urls(resp).items() if v})
    return out


LOGO_FILE = re.compile(r"^data/raw/media/teams/[A-Za-z0-9][A-Za-z0-9._-]*\.(png|jpe?g|svg|webp)$")
IMAGE_HOSTS = {"liquipedia.net"}
IMAGE_PATH = "/commons/images/"
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def image_url(url):
    """`url` when it is a Liquipedia image (https://liquipedia.net/commons/images/...), else None
    with a warning: the address comes from the wiki's API, so it is checked before anything is
    fetched (docs/security/14-ssrf.md). None is treated like a missing image."""
    if not url:
        return None
    try:
        netsafe.check(url, IMAGE_HOSTS)
        ok = urllib.parse.urlsplit(url).path.startswith(IMAGE_PATH)
    except netsafe.NetRefused:
        ok = False
    if not ok:
        print(f"::warning::fetch_assets: image address refused (not a Liquipedia image): {url[:120]!r}")
        return None
    return url


def _imageinfo_urls(resp):
    """{file title (as requested and as resolved): thumb url, or None for a
    file the response says does not exist} from one imageinfo response."""
    out = {}
    q = resp.get("query", {})
    norm = {n["to"]: n["from"] for n in q.get("normalized", [])}
    for p in q.get("pages", {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        url = image_url(ii.get("thumburl") or ii.get("url"))
        title = norm.get(p["title"], p["title"])
        for t in (title, p["title"]):
            if url or not out.get(t[len("File:"):]):
                out[t[len("File:"):]] = url
    return out


_GOT = {}   # url -> file already downloaded this run (a shared image is fetched once)
LEGACY = re.compile(r"^[0-9a-f]{16}\.\w+$")   # the old <url hash>.<ext> names
# what the bytes of each raster type start with: the URL's extension names the file (and so the
# type the site serves it as), so a download is kept only when its bytes are that type
MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
         ".gif": (b"GIF87a", b"GIF89a")}


def image_problem(data, ext):
    """Why downloaded bytes may not be saved as a `ext` image, or None when they may. An SVG
    must be a safe <svg> document (page_assets.ImageWriter.svg_problem, the same check the
    build applies before publishing one)."""
    if ext == ".svg":
        import page_assets as PA
        return PA.ImageWriter.svg_problem(data)
    if ext == ".webp":
        ok = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    elif ext in MAGIC:
        ok = data.startswith(MAGIC[ext])
    else:
        return f"{ext or 'no'} extension is not an image type the site publishes"
    return None if ok else f"the bytes are not a {ext[1:].upper()} image"


def download(url, name):
    """data/raw/media/<name>.<ext> for `url`, e.g. name "teams/bbl-esports-dark".
    Reuses a file already on disk under this name, under another name this run,
    or under the old <url hash> name, before asking the network. None when the
    downloaded bytes are not the image type the name says (image_problem): the
    caller treats that like a missing image."""
    ext = os.path.splitext(url.split("?")[0])[1].lower() or ".png"
    path = os.path.join(MEDIA, *name.split("/")) + ext
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        _GOT.setdefault(url, path)
        return path
    for old in (_GOT.get(url), os.path.join(MEDIA, hashlib.sha1(url.encode()).hexdigest()[:16] + ext)):
        if old and os.path.exists(old):
            shutil.copyfile(old, path)
            _GOT.setdefault(url, path)
            return path
    if OFFLINE:
        raise SystemExit("offline: media not cached: " + url)
    wait = 1.5 - (time.time() - _last_dl[0])
    if wait > 0:
        time.sleep(wait)
    if not image_url(url):
        raise netsafe.NetRefused(f"not a Liquipedia image: {url[:120]!r}")
    with netsafe.open(url, IMAGE_HOSTS, headers={"User-Agent": lpfetch.UA}, timeout=60,
                      max_bytes=MAX_IMAGE_BYTES) as r:
        data = r.read()
    _last_dl[0] = time.time()
    why = image_problem(data, ext)
    if why:
        print(f"::warning::fetch_assets: image {url[:120]!r} not saved: {why}")
        return None
    with open(path, "wb") as f:
        f.write(data)
    _GOT[url] = path
    return path


def file_slug(name):
    """A file name for a team / map / event: events.slug with accents folded
    ("Honvéd Esport" -> "honved-esport"); the page's own slugs are untouched."""
    import unicodedata
    import events as E
    return E.slug(unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode())


def local_logos(path=TEAM_LOGOS):
    """{team: repo-relative file} from data/team_logos.json (files that exist)."""
    try:
        with open(path, encoding="utf-8") as f:
            logos = json.load(f).get("logos", {})
    except (OSError, ValueError):
        return {}
    ok = {t: v["file"] for t, v in logos.items() if LOGO_FILE.match(str(v.get("file") or ""))}
    for t in sorted(set(logos) - set(ok)):
        print(f"::warning::fetch_assets: data/team_logos.json entry for {t!r} refused: the file must match "
              f"data/raw/media/teams/<name>.<png|jpg|svg|webp> (docs/security/15)")
    return {t: f for t, f in ok.items() if os.path.exists(os.path.join(ROOT, f))}


def prune_media(assets):
    """Delete old <url hash>-named files that assets.json no longer points at."""
    used = set(re.findall(r'"(data/raw/media/[^"]+)"', json.dumps(assets)))
    for fn in os.listdir(MEDIA):
        rel = "data/raw/media/" + fn
        if LEGACY.match(fn) and rel not in used:
            os.remove(os.path.join(MEDIA, fn))


def site_teams(ms, evs, as_of):
    """Every team the page can name: S/A teams, every event team (participants
    and match slots), and the opponents in the lower-tier results the team
    pages list (build_viewer.lower_results)."""
    import backtest as bt
    import build_viewer as bv
    sa = {t for m in ms for t in (m["team_a"], m["team_b"])}
    ev = {m[k] for e in evs for m in e["matches"] for k in ("t1", "t2") if m.get(k)}
    ev |= {p for e in evs for p in e["participants"]}
    lres = bv.lower_results(bt.read_lower(), as_of, bv.N_TEAM_RESULTS)
    return sa | ev | {r["opp"] for t in sa | ev for r in lres.get(t, [])}


def template_icons(teams):
    """{team: {"lightmode", "darkmode"}} for `teams`, from the {{Team|code}}
    expansions in the cache (collect_liquipedia.cached_team_icons). Online, a
    team with no cached expansion is looked up once as {{Team|<lower-case name>}}."""
    icons = C.cached_team_icons()
    unknown = sorted(t for t in teams if t not in icons)
    if unknown and not OFFLINE:
        C.resolve_codes([t.lower() for t in unknown])
        icons = C.cached_team_icons()
    return {t: icons[t] for t in teams if t in icons}


def main():
    import backtest as bt
    from datetime import timedelta

    # teams: everyone in the event + every team in the site's ranking
    ms = bt.load_matches()
    as_of = max(bt._d(m["date"]) for m in ms) + timedelta(days=1)
    # the same history the site rates teams with (lower-tier series included
    # at bt.LOWER_TIER_ELO_WEIGHT), so the same top teams get their assets
    h = bt.Replay(ms, bt.load_lower()).until(as_of)
    import events as E
    evs = E.discover()
    # every ranked team (events.ranked_teams, the site's ranking) gets a page
    teams = sorted(set(E.event_teams(evs)) | set(E.ranked_teams(h, bt.read_lower(), as_of)))

    texts = {}
    for b in batched(teams, 8):
        texts.update(lpfetch.wikitext(b, offline=OFFLINE))
    recs = {t: team_record(t, texts[t]) for t in teams if texts.get(t)}

    # every map that appears in the results or in a tournament's map pool gets its
    # Liquipedia page (picture, location): a map entering the pool is picked up on
    # the next refresh. Only names that differ from the page title need MAP_PAGES.
    seen = {x["map"] for m in ms for x in m.get("maps", []) if x.get("map")}
    seen |= {mp for e in evs for mp in e.get("pool", [])}
    map_pages = {mp: MAP_PAGES.get(mp, mp) for mp in sorted(seen | set(MAP_PAGES))}
    maps_txt = lpfetch.wikitext(list(map_pages.values()), offline=OFFLINE, strict=False)
    map_files, map_info = {}, {}
    for mp, page in map_pages.items():
        ib = infobox(maps_txt.get(page) or "", "Infobox map")
        f = ib.get("image", "").strip()
        if f:
            map_files[mp] = f
            map_info[mp] = {"theme": strip_markup(ib.get("theme", "")),
                            "location": strip_markup(ib.get("location", ""))}

    # flags are rendered by a Lua module, so Template:Flag/<cc> has no wikitext;
    # Liquipedia's flag files follow the "<Cc> hd.png" naming instead
    flags = sorted({p["flag"] for r in recs.values() for p in r["roster"] if p["flag"]}
                   | {cc for e in evs for v in e["participants"].values() for cc in v["flags"].values()})
    flag_files = {c: c.capitalize() + " hd.png" for c in flags}

    # square icons usually share the infobox file name minus " full"
    # ("Team Spirit 2022 full lightmode.png" -> "Team Spirit 2022 lightmode.png");
    # fall back to the full wordmark when no icon exists
    for r in recs.values():
        r["icon"] = r["logo"].replace(" full", "")
        r["icon_dark"] = r["logo_dark"].replace(" full", "")
        if r["page"] in ICON_OVERRIDES:
            r["icon"] = r["icon_dark"] = ICON_OVERRIDES[r["page"]]
    logo_urls = imageinfo([r[k] for r in recs.values()
                           for k in ("logo", "logo_dark", "icon", "icon_dark") if r[k]], 160)
    ev_urls = imageinfo([e["logo_file"] for e in evs if e["logo_file"]], 240)
    for r in recs.values():
        for k in ("icon", "icon_dark"):
            if r[k] not in logo_urls:
                r[k] = r["logo" if k == "icon" else "logo_dark"]
    map_urls = imageinfo(list(map_files.values()), 640)
    flag_urls = imageinfo(list(flag_files.values()), 36)

    def fetch(url, name):
        path = download(url, name) if url else None    # None: no image, or one refused by image_problem
        return os.path.relpath(path, ROOT).replace(os.sep, "/") if path else None

    def pair(slug, light, dark):
        """Readable names for a light/dark pair: one file when both are the same image."""
        if light == dark:
            return f"teams/{slug}", f"teams/{slug}"
        return f"teams/{slug}-light", f"teams/{slug}-dark"

    local = local_logos()
    for r in recs.values():
        if r["page"] in local:      # hand-picked: nothing to download
            r["logo_path"] = r["logo_dark_path"] = local[r["page"]]
            continue
        nl, nd = pair(file_slug(r["page"]), logo_urls.get(r["icon"]), logo_urls.get(r["icon_dark"]))
        r["logo_path"] = fetch(logo_urls.get(r["icon"]), nl)
        r["logo_dark_path"] = fetch(logo_urls.get(r["icon_dark"]), nd)
    maps = {mp: {"file": f, "path": fetch(map_urls.get(f), "maps/" + file_slug(mp)), **map_info[mp]}
            for mp, f in map_files.items()}
    flag_paths = {c: fetch(flag_urls.get(f), "flags/" + c.lower()) for c, f in flag_files.items()
                  if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z]{2,3})?", c)}      # a wiki value as a file name (docs/security/15)

    # every other team the page names gets the icon its Liquipedia team
    # template shows (teams with no team page, or no current lineup)
    extra = template_icons(site_teams(ms, evs, as_of) - set(local)
                           - {t for t, r in recs.items() if r.get("logo_dark_path")})
    # optional: an icon that is not cached (offline) or fails to download is skipped
    files = sorted({f for v in extra.values() for f in v.values()})
    try:
        icon_urls = imageinfo(files, 160)
    except SystemExit:
        icon_urls = {}
        for r in cached_imageinfo(160):
            icon_urls.update({k: u for k, u in _imageinfo_urls(r).items() if u and k in files})

    def soft_fetch(url, name):
        try:
            return fetch(url, name)
        except (SystemExit, OSError) as e:
            print(f"WARNING team icon skipped ({e})", file=sys.stderr)
            return None
    icons = {}
    for t, v in sorted(extra.items()):
        ul, ud = icon_urls.get(v.get("lightmode")), icon_urls.get(v.get("darkmode"))
        nl, nd = pair(file_slug(t), ul, ud)
        light = soft_fetch(ul, nl)
        dark = soft_fetch(ud, nd) or light
        if light or dark:
            icons[t] = {"file": v.get("darkmode") or v.get("lightmode"), "path": light or dark, "dark_path": dark}
    # a logo kept in the repo wins over the template icon (or stands in for none)
    for t in site_teams(ms, evs, as_of) - set(recs):
        if t in local:
            icons[t] = {"file": "data/team_logos.json", "path": local[t], "dark_path": local[t]}

    out = {"fetched_for": as_of.isoformat(), "event": EVENT,
           "event_logos": {e["slug"]: fetch(ev_urls.get(e["logo_file"]), "events/" + file_slug(e["slug"])) for e in evs},
           "teams": recs, "icons": dict(sorted(icons.items())),   # sorted: set order varies per run
           "maps": maps, "flags": flag_paths}
    with open(os.path.join(paths.VIEWER, "assets.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    prune_media(out)
    missing = [t for t, r in recs.items() if not r["logo_path"]]
    print(f"teams {len(recs)} (no logo: {missing}), roster sizes "
          f"{sorted(len(r['roster']) for r in recs.values())}, maps {sorted(k for k, v in maps.items() if v['path'])}, "
          f"flags {len([p for p in flag_paths.values() if p])}/{len(flags)}")


if __name__ == "__main__":
    main()
