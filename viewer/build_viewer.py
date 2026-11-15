#!/usr/bin/env python3
"""
Build the Faceoff CS2 hub: one static HTML page with

  * every 2026 tournament on the cached Liquipedia pages: info, prize pool,
    map pool, participants with their event lineups, schedule and results
    with per-map round scores, group tables and playoff brackets
  * the engine's PRE-MATCH call for every match with two known teams
    (features from series dated strictly before that match day)
  * a matchup builder inside each tournament: every ordered pair of its
    participants. Finished events use ratings as of the event's first day;
    live and upcoming events use today's ratings.
  * a global head-to-head comparer, team pages, and the held-out track record

Inputs: data/matches.json, cached event pages (viewer/events.py),
viewer/assets.json (python viewer/fetch_assets.py) and predictor.py.
Nothing is estimated by hand.

Output, next to OUT.html (all names content-hashed, so they can be cached forever):
  * OUT_DIR/img/<hash>.<ext>      every logo, map image and flag the page uses
                                  (stale files in OUT_DIR/img are removed)

USAGE:
    python viewer/build_viewer.py OUT.html
"""

import base64
import hashlib
import json
import os
import re
import shutil
import sys
import time
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

HERE =os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import calibration as CAL  # noqa: E402  (the raw -> published map, ADR-L5)
import champion as CH  # noqa: E402  (the champion's predictor config, ADR-L6)
import event_art as EA  # noqa: E402  (generated per-tournament key art)
import events as E  # noqa: E402
import major_data as MJ  # noqa: E402  (the Major section's stage files, docs/major/data-contract.md)
import map_record as MR  # noqa: E402  (map records with provenance: counted vs reference, display only)
import notes_data as ND  # noqa: E402  (the page's copy of the matchup notes)
import predictor as pr  # noqa: E402
import sim as SIM  # noqa: E402  (the published score split: sim.published_split, one engine with the simulator)
import ledger_contract as LC  # noqa: E402  (match_key: the identity market_map is keyed by)
import lineup_features as LF  # noqa: E402  (data/lineups.json reader)
import roster_flags as RF  # noqa: E402
import round_tendencies as RTD  # noqa: E402  (round tendencies vs the map odds, display only)
import stats_build as SB  # noqa: E402  (data.stats: records, maps, sides, eras, players)
import team_colors as TC  # noqa: E402
import veto_cache as vc  # noqa: E402
import walkforward as wf  # noqa: E402  (fit date + calibration buckets for the track record)

N_RECENT_CALLS = 20
# teams the model makes no call for: too little known about them for a fair pick. Their matches
# stay on the tournament pages but carry no prediction, so they are left out of the record on Stats.
NO_CALL_TEAMS = {"PRIVATE"}
# Form guardrails (docs/fixes/fix-form-windows.md; evidence in data/form_ablation_report.json,
# out-of-fold calls 2024-11 .. 2026-10). They print in the build output (GitHub warnings
# in Actions) and show on the match card; they never change a number.
#   thin      either team has fewer than FORM_MIN_SERIES_30 rated series in the 30 days
#             before the call. Where one side had exactly one (a team just back from a
#             gap, n=142) favourites won 61% when the model said 67% (log loss 0.687 vs
#             0.618 overall); with none on either side (n=130) the calls held (70% / 70%).
#   disagree  opponent-adjusted form favours the rating's underdog by >= FORM_DISAGREE
#             wins per series (18% of calls). Context, not a warning: in those calls the
#             rating's favourite won MORE often than stated (74% vs 70%, n=230).
FORM_MIN_SERIES_30 = 2
FORM_DISAGREE = 0.15
N_TEAM_RESULTS = 10
# Rows of the "What moves the number" panel, in order. "stakes" is not shown:
# no source has stakes data, so it is always "none". "map_depth" (shown, not
# counted; see predictor.py w_depth) takes its place.
FACTORS = ["base_strength", "form_30d", "form_last5", "head_to_head", "map_veto", "roster", "map_depth"]
ROSTER_CODE = {(False, False): 0, (True, False): 1, (False, True): 2, (True, True): 3}


IMG_DIR = "img"                   # beside the output html


def _short_hash(raw):
    return hashlib.sha256(raw).hexdigest()[:16]


MEDIA_ROOT = os.path.realpath(os.path.join(ROOT, "data", "raw", "media"))


class UnsafeSvg(ValueError):
    """An SVG that could run script if opened at its /img/ URL (ImageWriter.svg_problem)."""


class ImageWriter:
    """Copies each image the page uses to OUT_DIR/img/<content hash>.<ext> and
    hands back its relative URL. Same bytes -> same file, so a logo used twice
    is written once, and a changed logo gets a new name (safe to cache forever)."""

    EXTS = {".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif"}
    # An SVG opened directly at /img/<hash>.svg is a document of our origin, so script in it
    # would run as the site. Two layers: vercel.json's /img/ CSP (no script, sandbox), and this
    # check, which refuses anything active before it is published.
    SVG_BAD_TAGS = {"script", "foreignobject", "iframe", "embed", "object", "handler", "listener"}
    SVG_ANIMATE = {"animate", "set", "animatemotion", "animatetransform", "animatecolor"}
    SVG_SAFE_HREF = re.compile(r"#|data:image/(?:png|jpe?g|gif|webp)[;,]")
    # element namespaces an SVG may use: SVG itself plus the metadata real logos carry (Inkscape,
    # Sodipodi, RDF / Dublin Core / Creative Commons). Anything else (XHTML <meta http-equiv>,
    # <form>, an element with no namespace) is refused.
    SVG_NAMESPACES = {"http://www.w3.org/2000/svg", "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
                      "http://purl.org/dc/elements/1.1/", "http://creativecommons.org/ns#",
                      "http://web.resource.org/cc/", "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
                      "http://www.inkscape.org/namespaces/inkscape"}
    # CSS that loads something (in a style attribute, a presentation attribute or <style>): url( is
    # checked against SVG_SAFE_HREF; @import, image-set( and a CSS escape (\) are refused outright
    SVG_CSS_URL = re.compile(r"url\(['\"]?([^)'\"]*)")
    SVG_CSS_BAD = re.compile(r"@import|image-set\(|\\")
    # the byte-level fallback: catches what the parse below might miss (an odd encoding, a
    # parser quirk, an <?xml-stylesheet?> instruction, which the parser drops); <!ENTITY also
    # keeps entity-expansion bombs away from the parser
    SVG_BAD_BYTES = re.compile(rb"<\s*(?:[\w.-]+:)?(?:script|foreignobject|iframe|embed|object|handler)\b"
                               rb"|<\?xml-stylesheet|javascript\s*:|vbscript\s*:|<!entity|<[^<>]*[\s\"'/]on[a-z]+\s*=", re.I)

    @staticmethod
    def svg_problem(raw):
        """Why these SVG bytes may not be published (a short reason), or None when they are safe:
        an XML document with an <svg> root and no script, event handler (on...=), javascript:
        URL, foreignObject / iframe / embed / object, or link (href, xlink:href) other than a
        #fragment or an embedded raster data:image; every element in SVG_NAMESPACES, and no CSS
        that loads anything but a #fragment or raster data:image (url(, @import)."""
        import xml.etree.ElementTree as ET
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in raw:
            return "not UTF-8 (the byte checks read UTF-8 only)"
        m = ImageWriter.SVG_BAD_BYTES.search(raw)
        if m:
            return f"holds {m.group(0)[:40].decode('latin-1')!r}"
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as e:
            return f"not well-formed XML ({e})"
        local = lambda n: n.rsplit("}", 1)[-1].lower()    # "{namespace}name" -> "name"
        flat = lambda v: re.sub(r"[\x00-\x20]+", "", v).lower()   # browsers drop these inside a URL
        if not isinstance(root.tag, str) or local(root.tag) != "svg":
            return "the root element is not <svg>"
        def css_problem(val):     # val: flat()
            if ImageWriter.SVG_CSS_BAD.search(val):
                return ImageWriter.SVG_CSS_BAD.search(val).group(0)
            bad = [u for u in ImageWriter.SVG_CSS_URL.findall(val) if not ImageWriter.SVG_SAFE_HREF.match(u)]
            return f"url({bad[0][:60]})" if bad else None

        for el in root.iter():
            if not isinstance(el.tag, str):
                continue        # a comment or processing instruction (fromstring drops both)
            tag = local(el.tag)
            ns = el.tag[1:].split("}", 1)[0] if el.tag.startswith("{") else ""
            if ns not in ImageWriter.SVG_NAMESPACES:
                return f"<{el.tag[:80]}> is not an SVG element (namespace {ns or 'none'!r})"
            if tag in ImageWriter.SVG_BAD_TAGS:
                return f"<{tag}> element"
            for k, v in el.attrib.items():
                name, val = local(k), flat(v)
                if css_problem(val):
                    return f"{css_problem(val)!r} in {name}= on <{tag}>"
                if name.startswith("on"):
                    return f"event handler {name}= on <{tag}>"
                if name == "base":      # xml:base re-roots every relative link
                    return f"xml:base on <{tag}>"
                if name == "href" and not ImageWriter.SVG_SAFE_HREF.match(val):
                    return f"link {v[:60]!r} on <{tag}> (only #fragment or data:image)"
                if "javascript:" in val or "vbscript:" in val:
                    return f"script URL in {name}= on <{tag}>"
                if tag in ImageWriter.SVG_ANIMATE and name == "attributename" and (
                        val.rsplit(":", 1)[-1] == "href" or val.startswith("on")):   # "xlink:href" too
                    return f"<{tag}> rewrites {v!r}"
            # the text inside an element and the tail after it: a <style>'s CSS is all of its
            # direct text, including text after a child element (ElementTree keeps that as .tail)
            for text in (flat(el.text or ""), flat(el.tail or "")):
                if "javascript:" in text:
                    return f"script URL in the text of <{tag}>"
                if css_problem(text):
                    return f"{css_problem(text)!r} in the text of <{tag}>"
        return None

    def __init__(self, out_dir):
        self.dir = os.path.join(out_dir, IMG_DIR)
        os.makedirs(self.dir, exist_ok=True)
        self.names = set()
        self.bytes = 0

    def url(self, rel):
        if not rel:
            return None
        path = os.path.realpath(os.path.join(ROOT, rel))
        ext = os.path.splitext(path)[1].lower()
        # only an image file inside data/raw/media/ is published: a path in the data (team_logos.json,
        # assets.json) cannot copy /proc/self/environ or .env into public/ (docs/security/15)
        if os.path.commonpath([path, MEDIA_ROOT]) != MEDIA_ROOT or ext not in self.EXTS:
            print(f"::warning::build_viewer: image {str(rel)[:120]!r} refused: not an image under data/raw/media/")
            return None
        with open(path, "rb") as f:
            raw = f.read()
        try:
            return self.put(raw, ext)
        except UnsafeSvg as e:
            # a downloaded or hand-supplied file: skip it (the page shows no image, as for a
            # missing one) so one bad logo cannot stop a refresh; the warning names it
            print(f"::warning::build_viewer: image {str(rel)[:120]!r} refused: {e}")
            return None

    def put(self, raw, ext):
        """Write bytes made at build time (e.g. generated art) under their content hash.
        An unsafe SVG raises UnsafeSvg: generated art fails the build loudly (it is our own
        code, so a refusal is a bug to fix), and url() turns it into a skipped file."""
        if ext.lower() == ".svg":
            why = self.svg_problem(raw)
            if why:
                raise UnsafeSvg(f"unsafe SVG: {why}")
        name = _short_hash(raw) + ext
        if name not in self.names:
            dst = os.path.join(self.dir, name)
            if not (os.path.exists(dst) and os.path.getsize(dst) == len(raw)):
                with open(dst, "wb") as f:
                    f.write(raw)
            self.names.add(name)
            self.bytes += len(raw)
        return f"{IMG_DIR}/{name}"

    def prune(self):
        """Remove files in OUT_DIR/img this build did not write (only that folder)."""
        n = 0
        for fn in os.listdir(self.dir):
            p = os.path.join(self.dir, fn)
            if fn not in self.names and os.path.isfile(p):
                os.remove(p)
                n += 1
        return n


FONTS_CSS = os.path.join("data", "raw", "media", "fonts", "saira.css")
FONT_PRELOAD = ("saira-latin-normal.woff2", "saira-latin-italic.woff2")   # what first paint uses


def font_faces(imw):
    """The page's fonts, self-hosted (docs/security/07-polyfill-io.md): each Saira file in
    FONTS_CSS goes to img/<hash>.woff2 like an image, and the @font-face rules point at those
    names. Returns the preload links and the <style> block for the template's <!--__FONTS__-->."""
    folder = os.path.dirname(os.path.join(ROOT, FONTS_CSS))
    urls = {}

    def put(m):
        with open(os.path.join(folder, m.group(1)), "rb") as fh:
            urls[m.group(1)] = imw.put(fh.read(), ".woff2")
        return f"url({urls[m.group(1)]})"

    with open(os.path.join(ROOT, FONTS_CSS), encoding="utf-8") as fh:
        css = re.sub(r"url\(([a-z0-9-]+\.woff2)\)", put, re.sub(r"/\*.*?\*/\s*", "", fh.read(), flags=re.S))
    pre = "".join(f'<link rel="preload" href="{urls[n]}" as="font" type="font/woff2" crossorigin>\n'
                  for n in FONT_PRELOAD)
    return pre + "<style>\n" + css + "</style>"


# The page's Content-Security-Policy (docs/security/07-polyfill-io.md): a script runs only if it
# is served by the site or is one of the page's own inline scripts, matched by its SHA-256 (the
# inline app script holds DATA, so its hash is computed per build). Hosts the browser may call:
# the site itself and the visitor's own Discord webhook (match alerts).
CSP_CONNECT = ("'self'", "https://discord.com", "https://discordapp.com", "https://ptb.discord.com",
               "https://canary.discord.com")
CSP_LOCAL = ("http://127.0.0.1:*", "http://localhost:*")   # the ?notesapi= dev override, local builds only
# The live engine (engine/live_engine.py, docs/live-edge/d-engine.md): the Market tab fetches its prices
# from this origin, set at build time by FACEOFF_LIVE_ORIGIN (Vercel env). Only this host (named in the
# Privacy Policy, approved in checks/page_smoke.ALLOWED_ORIGINS) or, in a local build, a localhost port.
LIVE_ORIGIN = "https://live.faceoffcs.com"
LIVE_LOCAL = re.compile(r"http://(?:127\.0\.0\.1|localhost):\d{2,5}")
INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
# Escapes for JSON inlined into a <script>: with no raw < > & in the data, a scraped string can
# never close the script ("</script"), open an HTML comment that hides the real end ("<!--<script")
# or write a template marker; U+2028/2029 are line ends to older JS parsers. JSON.parse and JS
# read every \uXXXX back as the same character, so the values are unchanged.
JS_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", "\u2028": "\\u2028", "\u2029": "\\u2029"}
JS_UNSAFE = re.compile("[<>&\u2028\u2029]")


def js_json(obj, ascii_only=False):
    """`obj` as compact JSON that is safe to inline into a <script> (JS_ESCAPES)."""
    return JS_UNSAFE.sub(lambda m: JS_ESCAPES[m.group()],
                         json.dumps(obj, separators=(",", ":"), ensure_ascii=ascii_only))


def fill_template(tpl, fills, csp_marker, csp):
    """The template with every marker in `fills` replaced in ONE pass over the template (text
    put in for one marker is never searched for another, so a marker string inside data stays
    data), then `csp_marker` set to csp(page): the policy hashes the inline scripts of the
    filled page exactly as written. Each marker must appear exactly once."""
    keys = list(fills) + [csp_marker]
    parts = re.split("(" + "|".join(map(re.escape, keys)) + ")", tpl)
    for k in keys:
        if parts.count(k) != 1:
            raise SystemExit(f"template: marker {k} appears {parts.count(k)} times, expected 1")
    at = parts.index(csp_marker)
    parts = [fills.get(p, p) if i % 2 else p for i, p in enumerate(parts)]
    parts[at] = csp("".join(parts))     # the marker is outside any script: the hashes see the final text
    return "".join(parts)


def csp_meta(html, local=False, live=""):
    """The <meta> policy for this page: the hashes of its inline scripts, exactly as written;
    `live` (live_origin) is added to connect-src when set."""
    hashes = " ".join("'sha256-%s'" % base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii")
                      for body in INLINE_SCRIPT.findall(html))
    connect = " ".join(CSP_CONNECT + (CSP_LOCAL if local else ()) + ((live,) if live and not LIVE_LOCAL.fullmatch(live) else ()))
    policy = ("default-src 'none'; "
              f"script-src 'self' {hashes}; "
              "style-src 'self' 'unsafe-inline'; "
              "font-src 'self'; "
              "img-src 'self' data:; "
              f"connect-src {connect}; "
              "manifest-src 'self'; base-uri 'none'; object-src 'none'; form-action 'self'"
              + ("" if local else "; upgrade-insecure-requests"))     # a local http build is not upgraded
    return f'<meta http-equiv="Content-Security-Policy" content="{policy}">'


def round_floats(o: Any, n: int) -> Any:
    """Copy of `o` with every float rounded to n decimals (page payload only)."""
    if isinstance(o, float):
        return round(o, n)
    if isinstance(o, list):
        return [round_floats(x, n) for x in o]
    if isinstance(o, dict):
        return {k: round_floats(v, n) for k, v in o.items()}
    return o


# Decimals kept for the probabilities in the page payload. The page shows at
# most two decimals of a percentage (1e-4 of a probability) via largest
# remainder; 9 decimals moves a value by at most 5e-10, so a shown figure can
# only change if the exact value sits within 5e-10 of a rounding edge. It cuts
# about 0.5 MB of compressed transfer. None keeps full precision.
PAGE_DECIMALS = 9


def team_logos(assets, imw):
    """{team: logo url} for every team the page can name: the team page's logo
    (assets "teams", also for teams left off the site for having no current
    lineup), else the icon its Liquipedia team template shows (assets "icons",
    fetch_assets.template_icons). A team in neither keeps the initials badge."""
    out = {t: imw.url(i["dark_path"] or i["path"]) for t, i in assets.get("icons", {}).items()
           if i.get("dark_path") or i.get("path")}
    out.update({t: imw.url(r["logo_dark_path"]) for t, r in assets["teams"].items() if r.get("logo_dark_path")})
    return out


def hltv_profiles(path=None):
    """{lowercase handle: "<hltv id>/<slug>"} from data/hltv_players.json, the
    link target of a player's name on the page. Missing file -> {}."""
    path = path or os.path.join(paths.DATA, "hltv_players.json")
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["players"]
    except (OSError, ValueError, KeyError):
        return {}
    return {k.lower(): f"{int(v['id'])}/{v['slug']}" for k, v in rows.items() if v.get("id") and v.get("slug")}


SITE_BG = "data/raw/media/backgrounds/site-background.webp"   # page background, repo-relative
MAJOR_BG = "data/raw/media/backgrounds/pgl-major.png"         # Major tab only: the official PGL artwork, one fixed file
MAJOR_CREST = "data/raw/media/backgrounds/pgl-major-crest.png"  # Major tab crest: the gold lion shield only, one fixed file
# The link-preview card (X, Discord, iMessage, Slack read og:image / twitter:image from the page head):
# 1200 x 630, published as img/<hash>.png like any image, so a new card gets a new address no cache
# holds. A preview needs an absolute address, so the site's canonical origin (www redirects to it).
OG_CARD = "data/raw/media/og/faceoff-card.png"
SITE_ORIGIN = "https://faceoffcs.com"
OG_TITLE = "Faceoff Analytics"
OG_DESC = "CS2 match predictions: win chances, predicted scores and map vetoes for every S- and A-tier match."


def og_tags(card_url):
    """The <head> tags for link previews: description, Open Graph and the X large-image card.
    card_url: the card's img/<hash>.png (None when the file is missing: no image tags)."""
    from html import escape
    e = lambda s: escape(s, quote=True)
    tags = [f'<meta name="description" content="{e(OG_DESC)}">',
            '<meta property="og:type" content="website">',
            f'<meta property="og:site_name" content="{e(OG_TITLE)}">',
            f'<meta property="og:title" content="{e(OG_TITLE)}">',
            f'<meta property="og:description" content="{e(OG_DESC)}">',
            f'<meta property="og:url" content="{SITE_ORIGIN}/">',
            '<meta name="twitter:card" content="summary_large_image">',
            f'<meta name="twitter:title" content="{e(OG_TITLE)}">',
            f'<meta name="twitter:description" content="{e(OG_DESC)}">']
    if card_url:
        img = f"{SITE_ORIGIN}/{card_url}"
        tags += [f'<meta property="og:image" content="{img}">', '<meta property="og:image:type" content="image/png">',
                 '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
                 '<meta property="og:image:alt" content="Faceoff Analytics: CS2 match predictions">',
                 f'<meta name="twitter:image" content="{img}">']
    return "\n".join(tags)

VMAPS = []                    # map names referenced by the coded BO1 / BO5 vetoes
_VCODE = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_VSTEP = {("A", "bans"): "a", ("B", "bans"): "b", ("A", "picks"): "A", ("B", "picks"): "B"}


def veto_code(log):
    """A veto log as two characters per step: the step kind (a / b = A / B ban,
    x / y = A / B permaban, A / B = A / B pick, D = decider) then the map as
    one character indexing DATA.vmaps. 'A bans Dust2', ... -> 'a0b1A2...D6'."""
    out = []
    for step in log:
        if step.startswith("decider: "):
            kind, mp = "D", step[len("decider: "):]
        else:
            side, verb, mp = step.split(" ", 2)
            kind = _VSTEP[(side, verb)]
            if mp.endswith(" (permaban)"):
                kind, mp = ("x" if side == "A" else "y"), mp[:-len(" (permaban)")]
        if mp not in VMAPS:
            VMAPS.append(mp)
        out.append(kind + _VCODE[VMAPS.index(mp)])
    return "".join(out)


def _rescale(s, p, q):
    """Scoreline chances for one side's total moved from p to q (each side kept in proportion)."""
    return [x * q / p if p else q / len(s) for x in s]


def compact(r, bo=3, cal=CAL.IDENTITY):
    """Engine output trimmed to what the page draws.

    Published map probabilities are marginals of the same calibrated,
    shared-shock distribution as the series score. ls / l5 retain latent
    parameters for the simulator; vp / p5 condition on that slot being played.
    The page formats a set (the two
    teams, a map, the four scorelines) with largest-remainder rounding so the
    labels add to 100.00. v1 / v5 are the BO1 / BO5 vetoes in veto_code form;
    the BO1 map chance is p, and the BO5 maps are v5's picks and decider.

    `cal` is the calibration version in force (model/calibration.py): the
    series win chances (p, pf) and their bands are its map of the engine's raw
    values, and the scorelines are re-solved at the mapped chance on the point
    veto's maps with the shared match-day shock (sim.published_split, the
    simulator's and props pricer's math; owner 2026-11-10), so the page's split
    and a simulated card always match. pmf holds a hypothetical forced-play
    pool per format, aligned to that format's own selected map parameters.
    """
    s = r["series_probs_exact"]
    fac = {f["factor"]: f["marginal_pp"] for f in r["factor_breakdown"]}
    v5 = r.get("veto_bo5")
    m = lambda x: CAL.apply(cal, x)  # noqa: E731
    p, s, s5 = r["p_a_exact"], [s["p_2_0"], s["p_2_1"], s["p_1_2"], s["p_0_2"]], None
    pool = r.get("pool_map_probs_exact") or {}
    pub3 = SIM.published_maps(r["map_probs_exact"], m(p), pool=pool,
                              anchor=(r["veto_maps"][0], 0))
    maps1 = r["veto_bo1"]["maps"]
    # BO1 has one played map. Keep its published chance exactly pf[0];
    # hypothetical other maps retain their map-specific relative logits.
    pub1 = SIM.published_maps([pool.get(maps1[0], r["p_a_bo1_exact"])],
                              m(r["p_a_bo1_exact"]), pool=pool,
                              anchor=(maps1[0], 0))
    pub5 = None
    if v5:
        pub5 = SIM.published_maps(v5["map_probs_exact"], m(r["p_a_bo5_exact"]),
                                  pool=pool, anchor=(v5["maps"][0], 0))
    if bo == 5:
        s5 = [r["series_probs_bo5_exact"][k] for k in pr.BO5_KEYS]
    if r.get("veto_dist") is None:
        s = pub3["score"]
        if s5:
            s5 = pub5["score"] if pub5 else SIM.published_maps(
                [r["map_prob_bo5_exact"]] * 5, m(r["p_a_bo5_exact"]))["score"]
    elif not cal["identity"]:
        s = _rescale(s[:2], p, m(p)) + _rescale(s[2:], 1 - p, 1 - m(p))
        if s5:
            p5 = r["p_a_bo5_exact"]
            s5 = _rescale(s5[:3], p5, m(p5)) + _rescale(s5[3:], 1 - p5, 1 - m(p5))
    band = lambda b: b if cal["identity"] else [round(m(x), 3) for x in b]  # noqa: E731
    return {
        "p": m(p),
        "b": band(r["confidence_interval"]),
        "r": r["reliability"][0],
        "s": s,
        "vm": r["veto_maps"], "vp": pub3["map_p"], "ls": r["map_probs_exact"],
        # Bounded per call (~7 maps x 3 formats); pair grids are lazy shards.
        # lp preserves the raw diagnostic parameters; pm / pmf are published
        # forced-play estimates, distinct from later-slot given-played odds.
        **({"lp": {_vcode(mp): round(q, 4) for mp, q in sorted(pool.items())},
            "pm": {_vcode(mp): round(q, 4) for mp, q in sorted(pub3["pool_p"].items())},
            "pmf": {str(n): {_vcode(mp): round(q, 4) for mp, q in sorted(pub["pool_p"].items())}
                    for n, pub in ((1, pub1), (3, pub3), (5, pub5)) if pub}}
           if pool else {}),
        "v": [re.sub(r"^(A|B) (bans|picks) ", lambda m: m.group(1) + ("-" if m.group(2) == "bans" else "+"), x)
              .replace(" (permaban)", "").replace("decider: ", "D") for x in r["veto_log"]],
        "f": [round(fac.get(k, 0.0), 1) for k in FACTORS],
        "w": r["warnings"],
        "v1": veto_code(r["veto_bo1"]["veto_log"]),
        # win chance and likely range by series length: [BO1, BO5] (p / b above are BO3)
        "pf": [round(m(r["p_a_bo1_exact"]), 6), round(m(r["p_a_bo5_exact"]), 6)],
        "bf": [band(r["confidence_interval_bo1"]), band(r["confidence_interval_bo5"])],
        **({"v5": veto_code(v5["veto_log"]), "p5": pub5["map_p"], "l5": v5["map_probs_exact"]} if v5 else {}),
        # best-of-five matches also carry the exact BO5 scorelines (3-0 .. 0-3)
        **({"s5": s5} if bo == 5 else {}),
    }


# ---- veto distribution (pick / ban chances per map) -------------------------
# predictor.veto_distribution is called here, beside predict_match: the engine's
# veto_mode stays "point", so predict_match's own veto_dist is None. Per format
# (BO3, BO1) the page gets, for each pool map, five chances in thousandths (two
# base-32 characters each) in pool order: picked by A, picked by B, decider,
# banned by A, banned by B ("played" is picks + decider). A BO1 has no picks, so
# it carries only decider, banned by A, banned by B. BO5 has no
# fitted distribution (predictor.CONFIG), so the page shows only its point veto.
_B32 = "0123456789abcdefghijklmnopqrstuv"
VD_FORMATS = (3, 1)
VD_JOBS = []                  # (prediction dict, engine input), filled by predict()
# event match id -> {"day", "input"}: the engine input behind each unplayed match's call, as
# predicted (a JSON copy); build_bundle writes it beside the bundle for the prediction ledger
PUBLISHED_INPUTS = {}
# the calibration version every call of this build is published under: read once, at the
# start of build_data (no mid-build swaps); the identity until then (ADR-L5)
CALIBRATION = CAL.IDENTITY
MARG_KEYS = {3: ("picked_a", "picked_b", "decider", "banned_a", "banned_b"),
             1: ("decider", "banned_a", "banned_b")}


def _vd_run(inp):
    """{bo: raw veto distribution summary} for one engine input; a format the
    engine cannot model (pool too small, a VetoError) is left out."""
    out = {}
    for bo in VD_FORMATS:
        try:
            d, _, _ = pr.veto_distribution(inp, bo)
        except ValueError:      # VetoError is a ValueError
            continue
        pool = sorted(d["marginals"])
        out[bo] = (pool, d["starter_a"], d["masked"], d["cold_start"], d["warnings"],
                   [[d["marginals"][mp][k] for k in MARG_KEYS[bo]] for mp in pool])
    return out


def _vcode(mp):
    if mp not in VMAPS:
        VMAPS.append(mp)
    return _VCODE[VMAPS.index(mp)]


def vd_encode(raw):
    """The compact page form of one format's veto distribution."""
    pool, starter, masked, cold, warns, marg = raw
    q = lambda p: _B32[min(1000, max(0, round(p * 1000))) >> 5] + _B32[min(1000, max(0, round(p * 1000))) & 31]
    return {"pl": "".join(_vcode(mp) for mp in pool),
            "m": "".join(q(p) for row in marg for p in row),
            "st": round(starter * 1000),
            "mk": ["".join(_vcode(mp) for mp in masked[t]) for t in "ab"],
            "cd": "".join(t for t in "ab" if cold.get(t)),
            "w": list(warns)}


def vd_cache_path():
    return os.environ.get("FACEOFF_VD_CACHE_FILE") or os.path.join(ROOT, "data", "veto_dist_cache.json")


def run_vdist():
    """Fill every queued prediction's "vd". Content-addressed cache first, in the
    parent (viewer/veto_cache.py; FACEOFF_NO_VD_CACHE=1 turns it off); only the
    distinct misses go to the workers (fork pool where available, else serial),
    and results are merged back in queue order."""
    t0 = time.time()
    jobs = VD_JOBS
    inps = [i for _, i in jobs]
    on = not os.environ.get("FACEOFF_NO_VD_CACHE")
    cache = vc.VetoCache(vd_cache_path(), vc.fingerprint(pr, pr._veto, VD_FORMATS, MARG_KEYS) if on else "",
                         VD_FORMATS, MARG_KEYS, enabled=on)
    keys = [vc.input_key(i) if on else None for i in inps]
    res: list = [None] * len(inps)
    todo = []                      # input indexes to compute: first of each distinct missing key
    first = {}                     # key -> index in todo
    follow = []                    # (input index, todo index) for repeats of a missing key
    hits = 0
    for n, k in enumerate(keys):
        got = cache.get(k)
        if got is not None:
            res[n] = got
            hits += 1
        elif k is not None and k in first:
            follow.append((n, first[k]))
        else:
            if k is not None:
                first[k] = len(todo)
            todo.append(n)
    work = [inps[n] for n in todo]
    out: list = []
    if work:
        try:
            import multiprocessing as mp
            with mp.get_context("fork").Pool() as pool:
                out = pool.map(_vd_run, work, chunksize=64)
        except (ValueError, OSError, ImportError):
            out = [_vd_run(i) for i in work]
    for n, r in zip(todo, out):
        res[n] = r
        cache.put(keys[n], r)
    for n, t in follow:
        res[n] = out[t]
    for (o, _), raw in zip(jobs, res):
        if raw:
            o["vd"] = {str(bo): vd_encode(r) for bo, r in raw.items()}
    kept = cache.save(set(keys)) if on else 0
    print(f"veto distributions: {len(inps)} inputs, {hits} cache hits, {len(todo)} computed, "
          f"{len(follow)} repeats; cache {'off' if not on else f'{kept} entries'}; {time.time() - t0:.1f}s")
    jobs.clear()


class Timeline:
    """Fold series day by day so a prediction for day D sees only days < D.
    Lower-tier series (rating data only) are folded in after each day's S/A
    series, exactly as backtest.build_dataset does."""

    def __init__(self, matches: Any, lower: Any = ()):
        self.replay = bt.Replay(matches, lower)
        self.h = self.replay.h
        self.day = None

    def at(self, day):
        assert self.day is None or day >= self.day, "days must be requested in order"
        self.replay.until(day)
        self.day = day
        return self.h


def lower_results(lower, before, n):
    """{team: [result]} newest first, at most n per team: the lower-tier series
    dated before `before`, labelled with their event tier (rating data, never
    a tournament on the site)."""
    out = defaultdict(list)
    for m in reversed(lower):
        if m["date"] >= before.isoformat():
            continue
        sc = bt.actual_scoreline(m)
        for t, o in ((m["team_a"], m["team_b"]), (m["team_b"], m["team_a"])):
            if len(out[t]) >= n:
                continue
            s = sc if t == m["team_a"] or not sc else "-".join(reversed(sc.split("-")))
            out[t].append({"date": m["date"], "opp": o, "won": m["winner"] == t,
                           "score": s or ("W" if m["winner"] == t else "L"),
                           "event": m.get("event") or "", "tier": bt.lower_label(m)})
    return out


def evidence(h, inp, day):
    """The raw facts behind each factor row, as small integers (the page
    writes the words). Same point-in-time state as the prediction:
      [Elo gap A-B,
       30-day wins, losses, Elo-expected wins x10 for A, then for B,
       last-5 wins, losses for A, then for B,
       head-to-head wins A, B (365 days),
       strong maps A, B (predictor.map_depth), maps in the pool,
       roster code A * 4 + B (0 none, 1 stand-in, 2 missing IGL, 3 both)]"""
    lo = day - timedelta(days=30)
    out = [round((inp["rating_a"] - inp["rating_b"]) * bt.ELO_PER_RATING)]
    for t in (inp["team_a"], inp["team_b"]):
        g = [r for r in h.games[t] if lo <= r["date"] < day]
        w = sum(1 for r in g if r["won"])
        out += [w, len(g) - w, round(10 * sum(r["exp"] for r in g))]
    for t in (inp["team_a"], inp["team_b"]):
        g = h.games[t][-5:]
        w = sum(1 for r in g if r["won"])
        out += [w, len(g) - w]
    out += [inp["h2h"]["a_wins"], inp["h2h"]["b_wins"]]
    pool = pr._pool(inp)
    out += [pr.map_depth(inp.get("maps_raw_a"), pool), pr.map_depth(inp.get("maps_raw_b"), pool), len(pool)]
    rc = [ROSTER_CODE[(bool(r.get("standin")), bool(r.get("missing_igl")))]
          for r in (inp.get("roster_a") or {}, inp.get("roster_b") or {})]
    out.append(rc[0] * 4 + rc[1])
    return out


def valid_pool(pool):
    """An event's announced map pool, if it can drive a veto; else None (the live pool is used)."""
    pool = sorted({x for x in pool or [] if isinstance(x, str) and x})
    return pool if len(pool) >= 5 else None


def predict(h, a, b, day, title=None, bo=3, elo=False, pool=None, recs=False, keep=None):
    """Engine call with point-in-time features; `title` (the tournament page)
    lets the feature builder attach stand-in / missing-IGL flags. `pool` is the
    event's own map pool: the veto must be played on the maps the event uses,
    not on the pool inferred from recent plays. `recs` attaches each team's
    90-day map record as of `day` (the page shows it beside the veto). `keep`
    (a dict) receives a JSON copy of the engine input under "input"."""
    inp, meta = h.features({"team_a": a, "team_b": b, "date": day.isoformat(), "event_title": title})
    pool = valid_pool(pool)
    if pool and pool != inp["map_pool"]:
        inp["map_pool"] = pool
        inp["veto_ev_a"] = h.veto_evidence(a, day, pool)
        inp["veto_ev_b"] = h.veto_evidence(b, day, pool)
    if keep is not None:
        keep["input"] = json.loads(json.dumps(inp))
    out = compact(pr.predict_match(inp), bo, CALIBRATION)
    out.update(map_evidence(inp))
    out["dy"] = day.isoformat()  # exclusive evidence cutoff, including hypothetical pair grids
    out["fx"] = evidence(h, inp, day)
    if recs:
        out["mr"] = {a: inp["maps_raw_a"], b: inp["maps_raw_b"]}
    VD_JOBS.append((out, inp))
    if elo:   # pre-match Elo of both teams, so the track record can tell favourite from underdog
        out["e"] = [round(bt.ELO_INIT + (inp[k] - 1.0) * bt.ELO_PER_RATING) for k in ("rating_a", "rating_b")]
        # the Elo-only baseline the track record scores the model against: the
        # same point-in-time Elo expectation backtest.py / walkforward.py call
        # "elo_only" (meta["p_elo"], from the same pre-match state as the call)
        out["q"] = meta["p_elo"]
        # event matches only: the evidence behind the form claims, per team, and the guardrail flags
        out["ev"] = [form_ev_row(meta["form_ev_a"]), form_ev_row(meta["form_ev_b"])]
        out["g"] = form_guard(meta)
    return out


def map_evidence(inp):
    """Bounded evidence per call: 2 sides x pool maps; no I/O or model effect.

    A zero count is missing map outcomes, never an observed zero win rate.
    Avoidance uses recorded series with the map in the inferred active pool
    and the existing veto exclusion test. It is a persistent-absence inference,
    not evidence that an actual ban was observed.
    """
    pool = list(inp.get("map_pool") or pr.CONFIG["map_pool"])
    sides = {}
    for side in ("a", "b"):
        ev = inp.get("veto_ev_" + side) or {}
        avoided = pr._veto.exclusion_set(ev, pool, pr.CONFIG.get("veto_excl_alpha", 0.0))
        maps = inp.get("maps_" + side) or {}
        rows = ev.get("maps") or {}
        sides[side] = {_vcode(mp): [int((maps.get(mp) or [0.5, 0])[1]),
                                     int((rows.get(mp) or [0, 0, 0])[1]), mp in avoided]
                       for mp in pool}
    return {"mev": 1, "me": sides}


def form_ev_row(e):
    """[series in 30 days, days since the last series, gap before it (days),
    wins above Elo expectation in the 90-day window, series in that window,
    opponent-adjusted form] for one team (backtest.History.form_evidence)."""
    return [e["n30"], e["days_since"], e["prev_gap"], round(e["resid"], 2), e["n_window"], round(e["adj"], 3)]


def form_guard(meta):
    """Guardrail codes for one call: "thin_a" / "thin_b" (fewer than
    FORM_MIN_SERIES_30 rated series in 30 days), "disagree" (opponent-adjusted
    form favours the rating's underdog by >= FORM_DISAGREE)."""
    ea, eb = meta["form_ev_a"], meta["form_ev_b"]
    out = [f"thin_{s}" for s, e in (("a", ea), ("b", eb)) if e["n30"] < FORM_MIN_SERIES_30]
    gd, rd = ea["adj"] - eb["adj"], meta["elo_a"] - meta["elo_b"]
    if rd * gd < 0 and abs(gd) >= FORM_DISAGREE:
        out.append("disagree")
    return out


def guardrail_lines(events, data_through=None):
    """One line per scheduled match with a call and a guardrail flag. A match still
    unplayed 7 days before data_through is void, not scheduled (build_bundle's stale
    rule: a forfeit Liquipedia marks score=FF, a cancelled match), and is left out."""
    stale = (date.fromisoformat(data_through) - timedelta(days=7)).isoformat() if data_through else ""
    out = []
    for e in events:
        for m in e["matches"]:
            p = m.get("pred")
            if m.get("finished") or not p or not p.get("g") or (m.get("day") or "") < stale:
                continue
            a, b = m["t1"], m["t2"]
            fav = a if p["p"] >= 0.5 else b
            why = []
            for code in p["g"]:
                if code.startswith("thin_"):
                    t, ev = (a, p["ev"][0]) if code == "thin_a" else (b, p["ev"][1])
                    gap = f", back from a {ev[2]}-day gap" if ev[2] and ev[2] >= 30 and (ev[1] or 99) <= 7 else ""
                    why.append(f"{t} has {ev[0]} rated series in 30 days{gap}")
                else:
                    why.append(f"opponent-adjusted form favours {b if fav == a else a} "
                               f"({p['ev'][0][5]:+.3f} vs {p['ev'][1][5]:+.3f})")
            out.append(f"{a} vs {b} ({e['name']}, {m.get('day')}): model favours {fav} at "
                       f"{max(p['p'], 1 - p['p']):.1%}; " + "; ".join(why))
    return out


def track_payload(fit_end, buckets, max_gap, min_n, wf_report):
    """What the Stats page needs to label and grade its call history, all taken
    from the evaluation code (walkforward.py), nothing typed in here:

      fit_end   last series date the shipped weights were fitted on; a call dated
                on or before it is in-sample and is left out of the record
      buckets   favourite-view calibration buckets [[lo, hi], ...], and
      gap/min_n the bucket pass rule (walkforward.py acceptance A3)
      backtest  the walk-forward report's scores on its clean window (series
                after fit_end) for the shipped engine and the Elo-only
                baseline, or None when the report is missing or was written
                for another fit date (a stale report is never shown)."""
    bt_block = None
    if wf_report and wf_report.get("clean_window_start_after") == fit_end:
        c = wf_report.get("clean") or {}
        models = {k: {f: c[k][f] for f in ("n", "accuracy", "brier", "log_loss")}
                  for k in ("shipped", "elo_only") if k in c}
        if len(models) == 2:
            bt_block = {"after": fit_end, "to": (wf_report.get("oof_range") or [None, None])[1],
                        "models": models}
    return {"fit_end": fit_end, "buckets": [[lo, min(hi, 1.0)] for lo, hi in buckets],
            "gap": max_gap, "min_n": min_n, "backtest": bt_block}


def roster_state_row(rs, team, day, display):
    """Compact roster state for the page (roster_state.Index.state), or None:
    {t: [series, maps] this five played together, a: as-of day, c: last squad
    move, d: days since, n: [series since the move, of them lineup unknown],
    m: [[date, player, "in"|"out"]] recent moves (display names)}."""
    st = rs.state(team, day) if rs else None
    if not st:
        return None
    return {"t": st["together"], "a": st["asof"], "c": st["since"], "d": st["days"], "n": st["after"],
            "m": [[d, display.get(p, p), k] for d, p, k in st["moves"][:4]]}


def roster_freshness_data(as_of):
    """Run the roster freshness check as of the site's day and print its verdict
    (loud when a team fails). The build never fails on it: the failing teams go
    to the page instead -> {"asof", "sla", "fail": {team: [reason]}}."""
    import roster_freshness as RFR
    res = RFR.run(as_of)
    RFR.report(res, out=sys.stderr)
    return {"asof": res["asof"], "sla": res["sla_days"], "fail": res["fail"], "absent": res["absent"]}


def roster_flag_data(all_matches, events, teams, players, as_of):
    """Display-only roster caution flags (roster_flags.py). They are attached
    after every prediction is made and are never read by the engine.

    Sets m["rf"] = {"a": [flag], "b": [flag]} on each event match with two
    known teams and a day, when either side has a flag (flags as of that
    match's own day; see roster_flags' point-in-time rule). Returns the
    matchup-tool flags {"now": {team: [flag]}, "ev": {slug: {team: [flag]}}}:
    "now" as of as_of with no event (the global matchup), "ev" per tournament
    for its participants (finished: as of its first day; else as of as_of)."""
    display = {k: v["id"] for k, v in players.items() if v.get("id")}
    fl = RF.load_flagger(all_matches, display=display)
    for e in events:
        for m in e["matches"]:
            if not (m.get("t1") and m.get("t2") and m.get("day")):
                continue
            fa = fl.flags(m["t1"], m["day"], e["title"], finished=bool(m.get("finished")), event_start=e["start"])
            fb = fl.flags(m["t2"], m["day"], e["title"], finished=bool(m.get("finished")), event_start=e["start"])
            if fa or fb:
                m["rf"] = {"a": fa, "b": fb}
            # roster state of both sides as of the match day (roster_state.py; display only)
            sa, sb = roster_state_row(fl.rs, m["t1"], m["day"], display), roster_state_row(fl.rs, m["t2"], m["day"], display)
            if sa or sb:
                m["rs"] = {"a": sa, "b": sb}
    now = {t: f for t in sorted(teams) if (f := fl.flags(t, as_of.isoformat()))}
    ev = {}
    for e in events:
        fin = e["status"] == "finished"
        d = e["start"] if fin else as_of.isoformat()
        got = {t: f for t in sorted(e["participants"]) if t in teams
               and (f := fl.flags(t, d, e["title"], finished=fin, event_start=e["start"]))}
        if got:
            ev[e["slug"]] = got
    return {"now": now, "ev": ev}


def build_data():
    """Compute everything the site needs. Returns (data, info).

    `data` is the page/bundle payload (what used to be inlined as DATA).
    `info` carries build context the HTML writer needs (assets, names, ...).
    Pure function of data/matches.json + cached pages + assets: no model math
    lives here, only orchestration. Deterministic for identical inputs
    (bundle builds pin generated_at via FACEOFF_GENERATED_AT for byte-exact
    reproducibility).
    """
    global CALIBRATION
    CH.apply_in_force()   # version 0 (the production default) changes nothing
    CALIBRATION = CAL.in_force()
    assets = json.load(open(os.path.join(HERE, "assets.json"), encoding="utf-8"))
    all_matches = sorted(bt.load_matches(), key=lambda m: m["date"])
    events = sorted(E.discover(), key=lambda e: e["start"])
    # the page keys every match (its call on Stats, its match page) by id: a
    # shared id would silently drop one event's matches, so it fails the build
    seen_ids = defaultdict(list)
    for e in events:
        for m in e["matches"]:
            seen_ids[m["id"]].append(e["slug"])
    shared = {k: v for k, v in seen_ids.items() if len(v) > 1}
    if shared:
        raise SystemExit(f"match ids shared across events: {sorted(shared.items())[:5]}")
    last_day = max(bt._d(m["date"]) for m in all_matches)
    as_of = last_day + timedelta(days=1)

    # ---- status, champion
    for e in events:
        s, en = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
        e["status"] = "finished" if en < as_of else ("upcoming" if s > as_of else "live")
        done = [m for m in e["matches"] if m["finished"] and m["t1"] and m["t2"]]
        gf = [m for m in done if m["stage"] == "Grand final"]
        last = (gf or sorted(done, key=lambda m: (m["day"] or "", m["when"] or "")))[-1:] if done else []
        e["champion"] = None
        e["runner_up"] = None
        if e["status"] == "finished" and last:
            m = last[0]
            e["champion"] = m["t1"] if m["w1"] > m["w2"] else m["t2"]
            e["runner_up"] = m["t2"] if e["champion"] == m["t1"] else m["t1"]
        # each team's own finish, derived from the results and the prize slots
        e["placements"] = E.placements(e, e["status"])

    # lower-tier series (data/matches_lower.json): shown on team pages with
    # their tier, never as events; they move Elo only when
    # bt.LOWER_TIER_ELO_WEIGHT > 0 (lower = [] otherwise)
    lower_all = bt.read_lower()
    lower = lower_all if bt.LOWER_TIER_ELO_WEIGHT else []

    # ---- teams: every participant, every team in a match, plus every ranked team
    h_now = bt.Replay(all_matches, lower).until(as_of)
    # the site's one ranking (events.ranked_teams): a Faceoff Elo and a series of
    # any tier in the last 90 days, by Elo
    ranked = E.ranked_teams(h_now, lower_all, as_of)
    rank = {t: i + 1 for i, t in enumerate(ranked)}
    # the matchup comparer's pool: every event team and every ranked team (the
    # same teams fetch_assets fetches pages for)
    pool = set(E.event_teams(events)) | set(ranked)
    names = sorted(pool)

    # Elo after every series; a lower-tier step carries its tier label as a
    # third element ([date, elo, "B-tier"])
    trace = defaultdict(list)

    def trace_step(hh, m, is_lower):
        for t in (m["team_a"], m["team_b"]):
            trace[t].append([m["date"], round(hh.elo[t])] + ([bt.lower_label(m)] if is_lower else []))
    bt.Replay(all_matches, lower, on_step=trace_step).until(as_of)
    lres = lower_results(lower_all, as_of, N_TEAM_RESULTS)

    players = {}
    for t, rec in assets["teams"].items():
        for p in rec["roster"]:
            players.setdefault(p["id"].lower(), {"id": p["id"], "name": p["name"], "flag": p["flag"], "igl": p["igl"]})
    for e in events:
        for v in e["participants"].values():
            for pid, cc in v["flags"].items():
                players.setdefault(pid.lower(), {"id": pid, "name": "", "flag": cc, "igl": False})
                if not players[pid.lower()]["flag"]:
                    players[pid.lower()]["flag"] = cc
    # HLTV profile path ("<id>/<slug>") per player, from data/hltv_players.json
    # (hand-maintained); a player without one links to an HLTV search instead
    for k, h in hltv_profiles().items():
        if k in players:
            players[k]["hltv"] = h

    colors = TC.all_team_colors(assets, ROOT)
    def own_squad(t):
        return [p["id"] for p in assets["teams"].get(t, {"roster": []})["roster"] if not E.is_coach(p["role"])]
    # Only teams with a current lineup (at least one player, not just staff, on
    # their Liquipedia team page) get a card, a page and a place in the matchup
    # pickers. Others (national selections, a team whose players all left)
    # keep their results in the rating history and show as plain names.
    def has_lineup(t):
        # a team needs its own Liquipedia team page (logo, roster) with at least one
        # active player; teams with no page at all (e.g. BBL Esports, Haunted House)
        # or no active players (3DMAX after its players left) are left off the site
        return t in assets["teams"] and bool(own_squad(t))
    dropped = sorted(t for t in set(names) if not has_lineup(t))
    names = sorted(t for t in set(names) if has_lineup(t))
    pool = {t for t in pool if has_lineup(t)}
    if dropped:
        # by design: a team with no Liquipedia page or no active players keeps its results in the rating
        # history and shows as a plain name. Only one with a match coming up is worth reading about
        day = as_of.isoformat()
        soon = {t for e in events for m in e["matches"] if not m.get("finished") and (m.get("day") or "") >= day
                for t in (m.get("t1"), m.get("t2"))}
        cur = [t for t in dropped if t in soon]
        print(f"teams left off the site for having no lineup: {len(dropped)}"
              + (f"; with a match coming up (no page or no active players on Liquipedia): {', '.join(cur)}" if cur else "; none has a match coming up"))
    teams = {}
    for t in names:
        rec = assets["teams"].get(t, {"roster": [], "location": "", "region": ""})
        f = h_now.team_feats(t, as_of)
        results = []
        for m in reversed(all_matches):
            if t not in (m["team_a"], m["team_b"]):
                continue
            opp = m["team_b"] if m["team_a"] == t else m["team_a"]
            sc = bt.actual_scoreline(m)
            if sc and m["team_a"] != t:
                sc = "-".join(reversed(sc.split("-")))
            results.append({"date": m["date"], "opp": opp, "won": m["winner"] == t,
                            "score": sc or ("W" if m["winner"] == t else "L"), "event": m["event"]})
            if len(results) >= N_TEAM_RESULTS:
                break
        roster = [{"id": p["id"], "coach": E.is_coach(p["role"])} for p in rec["roster"]]
        teams[t] = {
            # no series in the data -> no Elo (it would only be the 1500 starting value)
            "slug": E.slug(t), "elo": round(h_now.elo[t]) if h_now.games[t] else None, "rank": rank.get(t),
            "color": colors.get(t, [None, None]),
            "series": len(h_now.games[t]),
            # in the all-pairs matchup grid (DATA.pairs)
            "cmp": t in pool and bool(h_now.games[t]),
            "location": rec.get("location", ""), "region": rec.get("region", ""),
            "roster": roster,
            "form30": f.get("form30"), "n30": f.get("n30", 0), "vol": f["volatility"],
            # plain 90-day map win rates for display (the engine reads Elo-adjusted ones)
            "maps": f["maps_raw"], "results": results,
            # a year of Elo steps: the team page charts 7 / 30 / 90 days and the season
            "trace": [p for p in trace[t] if p[0] >= (as_of - timedelta(days=365)).isoformat()][-400:],
            "events": [e["slug"] for e in events if t in e["participants"]
                       or any(t in (m["t1"], m["t2"]) for m in e["matches"])],
        }
        if lres.get(t):
            # lower-tier results, labelled by tier (v2 optional; display only)
            teams[t]["lower"] = lres[t]

    # ---- predictions, in date order so each sees only earlier days
    jobs = defaultdict(list)            # day -> [callable(h, day)]
    for e in events:
        for m in e["matches"]:
            # every match between two teams with results gets its pre-match call,
            # including teams left off the site for having no current lineup, so
            # the record on Stats is not filtered by which teams still exist
            if (m["t1"] and m["t2"] and h_now.games.get(m["t1"]) and h_now.games.get(m["t2"]) and m["day"]
                    and not {m["t1"], m["t2"]} & NO_CALL_TEAMS):
                d = min(date.fromisoformat(m["day"]), as_of)
                jobs[d].append(("match", (m, e)))
        if e["status"] == "finished":
            jobs[date.fromisoformat(e["start"])].append(("event", e))
    epairs, emr = {}, {}
    tl = Timeline(all_matches, lower)
    for d in sorted(jobs):
        h = tl.at(d)
        for kind, obj in jobs[d]:
            if kind == "match":
                m, ev = obj
                keep = {"day": d.isoformat()} if not m.get("finished") else None
                m["pred"] = predict(h, m["t1"], m["t2"], d, ev["title"], m.get("bo") or 3, elo=True,
                                    pool=ev["pool"], recs=True, keep=keep)
                if keep:
                    PUBLISHED_INPUTS[m["id"]] = keep
            else:
                ps = [t for t in obj["participants"] if t in teams]
                epairs[obj["slug"]] = {f"{a}|{b}": predict(h, a, b, d, obj["title"], pool=obj["pool"])
                                       for a in ps for b in ps if a != b}
                # map records as of that day, for the veto panel of a finished event
                emr[obj["slug"]] = {t: h.team_feats(t, d)["maps_raw"] for t in ps}
    h_today = tl.at(as_of)
    rated = [t for t in names if teams[t]["cmp"]]   # a team with no series has nothing to predict from
    pairs = {f"{a}|{b}": predict(h_today, a, b, as_of) for a in rated for b in rated if a != b}
    # live and upcoming tournaments get their own matchup grid too, so that
    # announced stand-ins for that tournament are applied
    for e in events:
        if e["status"] != "finished":
            ps = [t for t in e["participants"] if t in teams]
            epairs[e["slug"]] = {f"{a}|{b}": predict(h_today, a, b, as_of, e["title"], pool=e["pool"])
                                 for a in ps for b in ps if a != b}

    run_vdist()

    rflags = roster_flag_data(all_matches, events, teams, players, as_of)
    rfresh = roster_freshness_data(as_of)

    # the Major section (docs/major/data-contract.md): each Major stage's records, rounds, published calls,
    # pair grid and Swiss simulation, read from what was just published; moved to major/<v>/ by major_shards
    major = MJ.build(events, epairs, teams, rflags, as_of.isoformat(),
                     newcomer=lambda t: h_now.newcomer_prior(t, as_of))

    # records, map/side stats, Elo history, lineup eras, player histories (counting only)
    stats = SB.build(events, teams, all_matches, LF.load(), trace, as_of, players=players,
                     lower_by_team=E.lower_days(lower_all))
    print(f"data.stats: {len(stats['teams'])} teams, {len(stats['players'])} players, "
          f"{len(json.dumps(stats, separators=(',', ':'), ensure_ascii=False).encode('utf-8')) // 1024} KB")

    h2h = defaultdict(list)
    for m in reversed(all_matches):
        a, b = m["team_a"], m["team_b"]
        if a in teams and b in teams:
            key = "|".join(sorted([a, b]))
            if len(h2h[key]) < 30:   # the matchup's Head-to-head tab pages through up to the last 30
                h2h[key].append({"date": m["date"], "event": m["event"], "a": a, "b": b,
                                 "winner": m["winner"], "score": bt.actual_scoreline(m)})

    rows = bt.build_dataset(all_matches, lower)
    ev_rows, _ = bt.select_eval(rows, bt.MIN_HISTORY)
    _, test = bt.chrono_split(ev_rows, 0.6)
    recent = []
    for r in test[-N_RECENT_CALLS:][::-1]:
        res = pr.predict_match(dict(r["input"]))
        m = r["match"]
        recent.append({"date": m["date"], "event": m["event"], "a": m["team_a"], "b": m["team_b"],
                       "winner": m["winner"], "p": round(res["p_a_exact"], 3)})
    wf_path = os.path.join(ROOT, "data", "walkforward_report.json")
    wf_rep = json.load(open(wf_path, encoding="utf-8")) if os.path.exists(wf_path) else None
    if wf_rep and wf_rep.get("clean_window_start_after") != wf.SHIPPED_FIT_END:
        print(f"walkforward report is for fit date {wf_rep.get('clean_window_start_after')}, "
              f"weights are fitted to {wf.SHIPPED_FIT_END}: its backtest scores are left off the Stats page")
    track = track_payload(wf.SHIPPED_FIT_END, wf.FAV_BUCKETS, wf.CAL_MAX_GAP, wf.CAL_MIN_N, wf_rep)
    full = json.load(open(os.path.join(ROOT, "data", "backtest_report.json"), encoding="utf-8"))
    tm = full["test_metrics"]
    report = {
        "data": {k: full["data"][k] for k in ("matches_total", "eval_series", "train", "test",
                                              "train_range", "test_range")},
        "models": {k: {"accuracy": tm[k]["accuracy"], "brier": tm[k]["brier"],
                       "calibration": tm[k].get("reliability_table", [])}
                   for k in ("new_engine", "elo_only")},
    }

    ev_out = []
    for e in events:
        ev_out.append({k: e[k] for k in ("slug", "name", "start", "end", "tier", "tl", "type", "city", "country",
                                         "venue", "prize", "organizer", "swiss", "format", "prizes", "pool",
                                         "status", "champion", "runner_up", "placements")}
                      | {"participants": [{"team": t, **v} for t, v in e["participants"].items()],
                         "matches": e["matches"]})

    if PAGE_DECIMALS is not None:
        pairs = round_floats(pairs, PAGE_DECIMALS)
        epairs = round_floats(epairs, PAGE_DECIMALS)
        for e in ev_out:
            e["matches"] = [m | {"pred": round_floats(m["pred"], PAGE_DECIMALS)} if "pred" in m else m
                            for m in e["matches"]]
    data = {
        "as_of": as_of.isoformat(), "events": ev_out, "teams": teams, "players": players,
        "pairs": pairs, "epairs": epairs, "emr": emr, "h2h": h2h, "recent": recent, "report": report,
        "track": round_floats(track, 6),
        "map_info": {mp: {"location": v.get("location", "")} for mp, v in assets["maps"].items()},
        "factors": FACTORS, "vmaps": VMAPS,
        # veto comfort, so the page can finish a half-chosen veto the way the engine does
        "vcfg": [pr.CONFIG["veto_comfort"], pr.CONFIG["veto_comfort_k"]],
        # the live map pool (maps with recent plays), the fallback when a tournament lists none
        "pool": h_today.map_pool(as_of),
        # display-only roster caution flags for the matchup tools (roster_flags.py)
        "rflags": rflags,
        # roster freshness (checks/roster_freshness.py): teams with an upcoming match
        # whose lineup data failed the check; their match cards say so
        "rfresh": rfresh,
        # Elo weight of lower-tier series (bt.LOWER_TIER_ELO_WEIGHT; 0 = shown, not rated)
        "lower_w": bt.LOWER_TIER_ELO_WEIGHT,
        # (v2, optional) counted stats for the team, player, rankings and stats pages (stats_build.py)
        "stats": stats,
        # map records with provenance (map_record.py): every map each site team played, dated,
        # with its event, counted (S/A main events) or reference only (Liquipedia lower tier);
        # the page labels every map number with its basis. Display only, never a model input.
        "maplog": MR.build(all_matches, lower_all, teams),
        "mapcfg": [MR.WINDOW_DAYS, MR.LOW_COVERAGE, MR.MIN_COUNTED],
        # the Major section's stage and event objects; never inlined (build_viewer.major_shards -> DATA.major index)
        "major": major,
    }
    info = {
        "assets": assets, "names": names, "events": events, "teams": teams,
        "pairs": pairs, "epairs": epairs,
        "as_of": as_of.isoformat(), "data_through": last_day.isoformat(),
    }
    return data, info


SUPPORTED_BUNDLE_VERSION = 4
BUNDLE_NAME = "data-bundle.json"


def load_bundle(path):
    """Load and validate the data bundle. Fails LOUD on any problem.

    The viewer renders exclusively from the bundle (schema: docs/site/bundle-schema.md).
    A missing, corrupt, or foreign-version bundle must never silently fall back to
    inline computation or partial numbers — the build fails and the previously
    deployed page (built from the last good bundle) keeps serving.
    """
    if not os.path.exists(path):
        raise SystemExit(
            f"bundle not found: {path}\n"
            "Run `python viewer/build_bundle.py` first — it emits the versioned bundle. "
            "The viewer renders exclusively from the bundle; inline computation is disabled.")
    try:
        with open(path, encoding="utf-8") as f:
            bundle = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as ex:
        raise SystemExit(f"bundle unreadable: {path}: {ex}\nRefusing to build from a corrupt bundle.")
    ver = bundle.get("bundle_version")
    if ver != SUPPORTED_BUNDLE_VERSION:
        raise SystemExit(
            f"bundle version {ver!r} not understood (this viewer supports v{SUPPORTED_BUNDLE_VERSION}). "
            "Refusing to render a bundle whose schema it doesn't understand.")
    for key in ("generated_at", "data_through", "data_hash", "fixtures", "results", "data"):
        if key not in bundle:
            raise SystemExit(f"bundle missing required key {key!r}. Refusing to build.")
    return bundle


def drift_check(tpl, bundle):
    """Fail if template.html references a top-level bundle field that doesn't exist.

    Catches typos and stale fields at build time instead of shipping undefined
    values to the page.
    """
    problems = []
    for key in sorted(set(re.findall(r"\bDATA\.([A-Za-z_][A-Za-z0-9_]*)", tpl))):
        if key not in bundle["data"]:
            problems.append(f"DATA.{key}")
    for key in sorted(set(re.findall(r"\bMETA\.([A-Za-z_][A-Za-z0-9_]*)", tpl))):
        if key not in ("bundle_version", "generated_at", "data_through", "data_hash"):
            problems.append(f"META.{key}")
    pv = re.search(r"const PAGE_BUNDLE_VERSION = (\d+);", tpl)
    if not pv or int(pv.group(1)) != SUPPORTED_BUNDLE_VERSION:
        problems.append(f"template PAGE_BUNDLE_VERSION {pv.group(1) if pv else 'missing'} "
                        f"!= SUPPORTED_BUNDLE_VERSION {SUPPORTED_BUNDLE_VERSION}")
    for const in ("FIXTURES", "RESULTS", "NOTES"):
        if f"/*__{const}__*/" not in tpl:
            problems.append(f"missing placeholder /*__{const}__*/")
    if problems:
        raise SystemExit("schema drift: template references unknown bundle fields:\n  "
                         + "\n  ".join(problems))


def city_slug(city):
    """'Kraków' -> 'krakow', 'Rio de Janeiro' -> 'rio-de-janeiro' (the page builds the same key)."""
    import unicodedata
    t = unicodedata.normalize("NFKD", str(city or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def media_files(sub):
    """{file stem: repo-relative path} of the hand-supplied images in
    data/raw/media/art/<sub>/ (stem = slug)."""
    d = os.path.join(ROOT, "data", "raw", "media", "art", sub)
    if not os.path.isdir(d):
        return {}
    return {os.path.splitext(fn)[0].lower(): f"data/raw/media/art/{sub}/{fn}" for fn in sorted(os.listdir(d))
            if os.path.splitext(fn)[1].lower() in ImageWriter.EXTS}


def image_ratio(path):
    """width / height of a PNG, from its IHDR header (stdlib only, so it runs on Vercel); None otherwise."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    w, h = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return round(w / h, 3) if w and h else None


OVERRIDES = "data/raw/media/overrides"   # hand-pinned images: the image refresh never writes here


def pinned_logos(kind, logos):
    """{slug: repo-relative path}: each downloaded image, unless a hand-pinned replacement
    data/raw/media/overrides/<kind>/<slug>.<ext> exists. The daily image refresh
    (viewer/fetch_assets.py) re-downloads every logo from Liquipedia and would overwrite a
    hand fix in place (IEM Krakow 2026's black-text logo came back each day); a file here
    always wins, so a pinned logo stays fixed until it is removed."""
    d = os.path.join(ROOT, OVERRIDES, kind)
    have = {os.path.splitext(fn)[0].lower(): f"{OVERRIDES}/{kind}/{fn}" for fn in sorted(os.listdir(d))
            if os.path.splitext(fn)[1].lower() in ImageWriter.EXTS} if os.path.isdir(d) else {}
    return {s: have.get(s.lower(), p) for s, p in logos.items()}


MAP_TINTS = os.path.join(paths.RAW, "media", "maps", "tints.json")


def map_tints(maps):
    """{map: "#rrggbb"}: each map image's average colour (data/raw/media/maps/tints.json, computed
    once, since the build cannot decode JPEG), the tile's background until its picture loads. Only
    maps the page shows and well-formed colours; a map without one keeps the plain tile colour.
    Grows per map in the pool (about ten)."""
    if not os.path.exists(MAP_TINTS):
        return {}
    with open(MAP_TINTS, encoding="utf-8") as f:
        tints = json.load(f).get("tints") or {}
    return {mp: c.lower() for mp, c in tints.items()
            if mp in maps and isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)}


def event_colors(logos):
    """{event slug: "#rrggbb"}: the first saturated colour of each event logo (PNG only);
    an all-white or grey logo has none and the page falls back to its accent."""
    import colorsys
    out, seen = {}, {}
    for slug, p in logos.items():
        if not p or not p.lower().endswith(".png"):
            continue
        if p not in seen:
            seen[p] = None
            for c in TC.logo_colors(os.path.join(ROOT, p)):
                if c and colorsys.rgb_to_hsv(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))[1] >= 0.35:
                    seen[p] = c.lower()
                    break
        if seen[p]:
            out[slug] = seen[p]
    return out


PAIR_DIR = "pairs"   # the matchup grids, one file per team 1, next to the page


SHOWCASE_N = 5          # Home's example matchups: a fixed count, so the page grows by nothing
SHOWCASE_POOL = 8       # drawn from the most-played teams among the top SHOWCASE_TOP
SHOWCASE_TOP = 12


def showcase_pairs(data):
    """Home's example matchups for when no match is coming up: the SHOWCASE_POOL teams with the
    most S/A series among the top SHOWCASE_TOP of the ranking, paired by how often they have met
    (then by rank): every pool team once first, then no team in more than two; better-ranked first. A rule, not names, so it
    follows the ranking. -> [[team 1, team 2], ...], at most SHOWCASE_N, each in DATA.pairs."""
    from itertools import combinations
    teams, h2h, grid = data["teams"], data.get("h2h") or {}, data["pairs"]
    top = [t for t, v in teams.items() if v.get("rank") and v["rank"] <= SHOWCASE_TOP]
    pool = sorted(top, key=lambda t: (-(teams[t].get("series") or 0), teams[t]["rank"]))[:SHOWCASE_POOL]
    met = lambda a, b: len(h2h.get(f"{a}|{b}") or h2h.get(f"{b}|{a}") or [])
    cand = sorted((tuple(sorted(p, key=lambda t: teams[t]["rank"])) for p in combinations(pool, 2)),
                  key=lambda p: (-met(*p), teams[p[0]]["rank"] + teams[p[1]]["rank"], p))
    out, used = [], defaultdict(int)
    for cap in (1, 2):      # first give every pool team a matchup, then fill the rest
        for a, b in cand:
            if len(out) == SHOWCASE_N:
                return out
            if [a, b] in out or used[a] >= cap or used[b] >= cap or f"{a}|{b}" not in grid:
                continue
            out.append([a, b])
            used[a] += 1
            used[b] += 1
    return out


def pair_shards(data, out_dir):
    """Move the matchup grids out of the page: DATA.pairs (every rated pair today) and
    DATA.epairs (each tournament's own grid) are written to
    pairs/<version>/<team slug>.json and pairs/<version>/e/<event slug>/<team slug>.json,
    each {team 2: call} for one team 1, and the page fetches the one file a view needs.

    The page keeps inline only the calls a list reads at first paint: a match with no
    stored call falls back to its pair's call (template mxPB -> matchupPred), so those
    entries stay in DATA.pairs / DATA.epairs, under the same keys. DATA.pshard tells the
    page which files exist. The version is a hash of the grids, so a cached file never
    pairs with a different page. Changes how the calls are served, never a value.
    -> {"version", "files", "bytes", "largest"}."""
    pairs, epairs, teams = data["pairs"], data["epairs"], data["teams"]
    slug = {t: v["slug"] for t, v in teams.items()}
    if len(set(slug.values())) != len(slug):
        raise SystemExit("two teams share a slug: their matchup files would collide")
    keep_p, keep_e = {}, defaultdict(dict)
    for e in data["events"]:
        for m in e["matches"]:
            a, b = m.get("t1"), m.get("t2")
            if m.get("pred") or not a or not b or a not in teams or b not in teams:
                continue
            k = f"{a}|{b}"
            if k in epairs.get(e["slug"], {}):
                keep_e[e["slug"]][k] = epairs[e["slug"]][k]
            elif k in pairs:
                keep_p[k] = pairs[k]
    # Home's example matchups open with no fetch: their calls stay inline too (SHOWCASE_N, fixed)
    data["showcase"] = showcase_pairs(data)
    for a, b in data["showcase"]:
        keep_p[f"{a}|{b}"] = pairs[f"{a}|{b}"]
    grids = {"": pairs} | {ev: g for ev, g in epairs.items()}
    ver = hashlib.sha1(json.dumps(grids, sort_keys=True, separators=(",", ":"),
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    root = os.path.join(out_dir, PAIR_DIR)
    os.makedirs(root, exist_ok=True)
    for old in os.listdir(root):
        if old != ver:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    index = {"v": ver, "p": [], "e": {}}
    files = total = largest = 0
    for ev, grid in grids.items():
        by = defaultdict(dict)
        for k, c in grid.items():
            a, b = k.split("|", 1)
            by[a][b] = c
        d = os.path.join(root, ver, *(("e", ev) if ev else ()))
        os.makedirs(d, exist_ok=True)
        for a in sorted(by):
            raw = json.dumps(by[a], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            with open(os.path.join(d, f"{slug[a]}.json"), "wb") as f:
                f.write(raw)
            files, total, largest = files + 1, total + len(raw), max(largest, len(raw))
        (index["e"].setdefault(ev, []) if ev else index["p"]).extend(sorted(by))
    data["pairs"], data["epairs"], data["pshard"] = keep_p, dict(keep_e), index
    return {"version": ver, "files": files, "bytes": total, "largest": largest}


H2H_DIR = "h2h"   # head-to-head meetings, one file per team, next to the page
VD_DIR = "vd"     # finished matches' pick / ban chances, one file per tournament, next to the page
LAZY_MAX = 500 * 1024   # no lazy file past this (CLAUDE.md, "Build for scale")


def lazy_files(out_dir, folder, files):
    """Write `files` ({file name: object}) to <folder>/<v>/<name>.json beside the page, <v> a hash
    of their content (a cached file never pairs with another page), and remove older versions.
    Fails the build when a file passes LAZY_MAX. -> {"version", "files", "bytes", "largest"}."""
    raw = {k: json.dumps(v, separators=(",", ":"), ensure_ascii=False).encode("utf-8") for k, v in files.items()}
    h = hashlib.sha1()
    for k in sorted(raw):
        h.update(k.encode("utf-8") + b"\0" + raw[k] + b"\0")
    ver = h.hexdigest()[:12]
    root = os.path.join(out_dir, folder)
    os.makedirs(os.path.join(root, ver), exist_ok=True)
    for old in os.listdir(root):
        if old != ver:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    for k, b in raw.items():
        if len(b) > LAZY_MAX:
            raise SystemExit(f"{folder}/{ver}/{k}.json is {len(b) // 1024} KB, over {LAZY_MAX // 1024} KB: shard it finer")
        with open(os.path.join(root, ver, f"{k}.json"), "wb") as f:
            f.write(b)
    sizes = [len(b) for b in raw.values()]
    return {"version": ver, "files": len(sizes), "bytes": sum(sizes), "largest": max(sizes, default=0)}


def h2h_shards(data, out_dir):
    """Move the head-to-head meetings (DATA.h2h, {"A|B" sorted: [meeting, newest first]}) out of
    the page: only the matchup's Head-to-head and Analytics tabs read them, after a click. Each
    team's file h2h/<v>/<team slug>.json is {opponent: meetings} for every pair it is in (a pair
    sits in both teams' files, so one file answers any pair of that team). DATA.h2hix = {"v",
    "t": [teams with a file]}; the page reads them through one accessor (template h2hOf).
    Growth: per pair that has met (grows with the square of the team count), capped at the last
    30 meetings each; a file holds one team's own pairs (opponents met x 30 rows x ~110 bytes),
    ~5-40 KB today. Run after pair_shards (showcase_pairs reads DATA.h2h). Changes how the
    meetings are served, never a value. -> lazy_files' stats."""
    h2h, teams = data.pop("h2h", None) or {}, data["teams"]
    by = defaultdict(dict)
    for k, rows in h2h.items():
        a, b = k.split("|", 1)
        by[a][b] = rows
        by[b][a] = rows
    if any(t not in teams for t in by):
        raise SystemExit("a head-to-head pair names a team without a page slug")
    st = lazy_files(out_dir, H2H_DIR, {teams[t]["slug"]: by[t] for t in sorted(by)})
    data["h2hix"] = {"v": st["version"], "t": sorted(by)}
    return st


def vd_shards(data, out_dir):
    """Move a finished match's pick / ban chances (its call's "vd", build_viewer.vd_encode) out of
    the page: only the matchup's Veto tab reads them (template vdFor), and a finished match shows
    that tab only after a click. One file per tournament, vd/<v>/<event slug>.json = {match id: vd};
    DATA.vdix = {"v", "e": [event slugs with a file]}; the page reads them through one accessor
    (template vdWait). Unfinished matches keep theirs inline (Home's court and the Matches list
    open on them). Growth: per finished match (~1 KB each), one file per finished tournament
    (~10-130 KB, the largest a 100-match Major); the index grows by one slug per tournament.
    Changes how the chances are served, never a value. -> lazy_files' stats."""
    files = {}
    for e in data["events"]:
        for m in e["matches"]:
            c = m.get("pred")
            if m.get("finished") and c and c.get("vd"):
                files.setdefault(e["slug"], {})[m["id"]] = c.pop("vd")
    st = lazy_files(out_dir, VD_DIR, files)
    data["vdix"] = {"v": st["version"], "e": sorted(files)}
    return st


MAJOR_DIR = "major"   # the Major section's event and stage files (major_data.py), next to the page


def major_shards(data, out_dir):
    """Move the Major section (data["major"], major_data.build) out of the page: the #major view reads it
    only after the visitor opens it. major/<v>/<event slug>.event.json and <event slug>.<stage key>.json
    (contract 3.1 / 3.2); DATA.major = {"v", "e": [{"s": event slug, "k": [[stage key, status]], "now"}]}
    (contract 2), which the page builds every URL from. Growth: per Major in the window (2-3), one event
    file and one per stage (4), each bounded by a stage's 16 teams and 33 series (~15-25 KB before the
    simulation, which is fixed size); the index ~150 bytes an event. -> lazy_files' stats."""
    files, idx = MJ.files_and_index(data.pop("major", None) or {})
    st = lazy_files(out_dir, MAJOR_DIR, files)
    data["major"] = {"v": st["version"], "e": idx}
    return st


RT_DIR = "rt"     # round tendencies (model/round_tendencies.py), one file per team, next to the page


def rt_shards(data, out_dir):
    """Each team's round tendencies as of the site's day (model/round_tendencies.py: how its S/A maps ran
    against what its map odds give; display only, never a model input) beside the page: only the team
    page's Maps panel and an upcoming match's read show them, after a click. rt/<v>/<team slug>.json =
    {"all", "maps", "lean", "flags", "s": sentences, "a": as of, "w": window days}; DATA.rtix = {"v", "t":
    [teams with a file], "c": the two curves the match line reads (round_tendencies.curve_payload, fixed
    41 + 41 numbers)}. Read from the season's S/A maps with each match's own pre-match call
    (notes_data.map_rows). Growth: per team (an all-maps summary + one row per map played, bounded by
    the map pool: ~1-2 KB a team); the index by one name per team with a map in the last year.
    -> lazy_files' stats."""
    rows = ND.map_rows(data["events"], data.get("vmaps"))
    base, tt = RTD.by_team(rows, data["as_of"], set(data["teams"]))
    files = {}
    for t, x in tt.items():
        files[data["teams"][t]["slug"]] = {"a": x["as_of"], "w": x["window_days"], "all": x["all"], "maps": x["maps"],
                                           "lean": x["lean"], "flags": x["flags"], "s": RTD.sentences(x)}
    st = lazy_files(out_dir, RT_DIR, files)
    data["rtix"] = {"v": st["version"], "t": sorted(tt), "c": RTD.curve_payload(base)}
    st["flagged"] = sum(1 for x in tt.values() if x["flags"])
    return st


def live_origin(local):
    """The engine origin the Market tab calls (FACEOFF_LIVE_ORIGIN), "" when unset (the tab then shows
    its no-data state). Anything but LIVE_ORIGIN (or a localhost port in a local build) fails the build:
    the page may only call a host the Privacy Policy names."""
    v = (os.environ.get("FACEOFF_LIVE_ORIGIN") or "").strip().rstrip("/")
    if not v or v == LIVE_ORIGIN or (local and LIVE_LOCAL.fullmatch(v)):
        return v
    raise SystemExit(f"FACEOFF_LIVE_ORIGIN must be {LIVE_ORIGIN} (or a localhost port in a local build); "
                     "a new host needs build_viewer.LIVE_ORIGIN, page_smoke.ALLOWED_ORIGINS and the Privacy Policy")


PM_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,119}")


PLAYS_DIR = "plays"   # the graded live calls for the Stats page's call log (ledger/plays_record.py), next to the page


def plays_file(data, out_dir):
    """The live engine's graded plays (edge_alerts graded by ledger/plays_record.py, read with the build's read-only
    DATABASE_URL) as lazy files plays/<v>/<YYYY>m<MM>.json (that month's plays, newest first, ~400 bytes a play),
    read by the Stats page's Calls tab when it opens. The record's summary (windows, splits, moments) is not
    published: dev only, `python ledger/plays_record.py`. DATA.playix = {"v", "m": [month files, newest first]}
    (one short name a month); null without a database, with FACEOFF_MARKET_INDEX=off, or when Neon cannot be reached
    (the log then shows only the prior calls). Each play carries the one price it was posted at (the Discord post's
    own price after the fee) and, pre-match, the close it is measured against: no book, no depth, no token, no price
    series. Changes no value."""
    if (os.environ.get("FACEOFF_MARKET_INDEX") or "").lower() == "off":
        data["playix"] = None
        return None
    import pgconn
    import plays_record as PR
    if not pgconn.configured():
        data["playix"] = None
        return None
    try:
        inp = PR.read_inputs()
    except Exception as e:  # noqa: BLE001  (a missing table, a sleeping or unreachable Neon: no record this build)
        print(f"plays record: not read ({pgconn.redact(f'{type(e).__name__}: {e}')[:300]}); the call log shows only the prior calls")
        data["playix"] = None
        return None
    summary, months = PR.record(inp, data["events"])
    st = lazy_files(out_dir, PLAYS_DIR, months)
    data["playix"] = {"v": st["version"], "m": [m["m"] for m in summary["months"]]}
    st["plays"] = summary["windows"]["all"]["n"]
    return st


def market_rows():
    """market_map's mapped rows for upcoming and in-play matches (queries.market_site_index), read
    with the build's read-only DATABASE_URL. [] when no database is configured, when
    FACEOFF_MARKET_INDEX=off, or when Neon cannot be reached: the build never fails on it."""
    if (os.environ.get("FACEOFF_MARKET_INDEX") or "").lower() == "off":
        return []
    import pgconn
    import queries
    if not pgconn.configured():
        return []
    try:
        conn = pgconn.connect(timeout=10, retry_wait=3)
        try:
            conn.read_only = True
            return queries.market_site_index(conn=conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001  (a missing table, a sleeping or unreachable Neon: no index)
        msg = pgconn.redact(f"{type(e).__name__}: {e}")[:300]
        print(f"market index: not read ({msg}); the Market tab is hidden in this build")
        return []


def market_index(events, rows, origin):
    """DATA.mkt: which page matches have a mapped Polymarket market, so the Market tab appears only
    there and the page never guesses. {"o": engine origin or "", "m": {page match id: {"k": match_key,
    "ev": Polymarket event slug (the source link), "n": [kinds]}}}. Identity only, never a price or a
    token (prices change every second and grow with time: the tab fetches them from the engine).
    Growth: per upcoming or in-play mapped match (market_map maps 14 days ahead; finished matches are
    dropped), ~100 bytes each: ~150 matches at most today, ~15 KB, bounded by the horizon, never by
    history."""
    by_key = {k: m for k, _e, m in LC.bundle_match_keys(events)}
    out = {}
    for r in rows:
        m = by_key.get(r.get("match_key"))
        kind = r.get("market_kind")
        if not m or m.get("finished") or not (kind == "series" or re.fullmatch(r"map[1-9]", kind or "")):
            continue
        ev = r.get("pm_event_slug") or ""
        ent = out.setdefault(m["id"], {"k": r["match_key"], "ev": ev if PM_SLUG.fullmatch(ev) else "", "n": []})
        if kind not in ent["n"]:
            ent["n"].append(kind)
    for ent in out.values():
        ent["n"].sort(key=lambda k: (k != "series", k))
    return {"o": origin, "m": out}


def predicted_score(c, bo, p):
    """The page's predicted series score for the pick (template scoreSet + predictedIdx), winner's maps first: the most
    likely scoreline among those the pick wins. "1-0" for a BO1; None when the page has no scorelines for the format."""
    if bo == 1:
        return "1-0"
    if bo == 3 and len(c.get("s") or []) == 4:
        lines, mine = [(2, 0), (2, 1), (1, 2), (0, 2)], c["s"]
    elif bo == 5 and len(c.get("s5") or []) == 6:
        lines, mine = [(3, 0), (3, 1), (3, 2), (2, 3), (1, 3), (0, 3)], c["s5"]
    else:
        return None
    pick_a = p >= .5
    best = max((i for i, (x, y) in enumerate(lines) if (x > y) == pick_a), key=lambda i: mine[i], default=None)
    if best is None:
        return None
    x, y = lines[best]
    return f"{max(x, y)}-{min(x, y)}"


def market_calls(events, index):
    """mkt-calls.json: each mapped match's published chance and likely range, the model's input to the live engine's
    pre-match estimate (engine/live_ev.py, read by engine/live_engine.py), the same numbers the page shows, for its own
    format. {"v": 1, "calls": {match_key:
    {"a", "b", "p", "lo", "hi", "score", "event"}}}, for team a; score is the page's predicted series score for the
    pick (winner's maps first) and event its tournament, both for the engine's results post. No price. Growth: per upcoming mapped match, ~100 bytes each, bounded
    by market_map's 14-day horizon, never by history."""
    keyed = LC.bundle_match_keys(events)
    by_key = {k: m for k, _e, m in keyed}
    by_ev = {k: e for k, e, _m in keyed}
    calls = {}
    for ent in index["m"].values():
        m = by_key.get(ent["k"])
        c = m.get("pred") if m else None
        if not c or not m.get("t1") or not m.get("t2"):
            continue
        bo = m.get("bo") or 3
        i = {1: 0, 5: 1}.get(bo)
        if i is not None and not c.get("pf"):
            continue
        p, band = (c["p"], c["b"]) if i is None else (c["pf"][i], c["bf"][i])
        calls[ent["k"]] = {"a": m["t1"], "b": m["t2"], "p": p, "lo": band[0], "hi": band[1],
                           "score": predicted_score(c, bo, p), "event": _e.get("name") if (_e := by_ev.get(ent["k"])) else None}
    return {"v": 1, "calls": calls}


def main(out_path):
    # --- bundle contract -----------------------------------------------------
    # The viewer renders EXCLUSIVELY from viewer/data-bundle.json (schema:
    # docs/site/bundle-schema.md). build_data() is kept for the bundle emitter
    # (viewer/build_bundle.py); this writer never computes inline. If the bundle
    # is missing, corrupt, or a version we don't understand, load_bundle() FAILS
    # LOUD — a broken build must never silently publish stale or partial numbers.
    # The previously deployed page (built from the last good bundle) keeps serving.
    bundle = load_bundle(os.path.join(HERE, BUNDLE_NAME))
    data = bundle["data"]
    # teams that no longer compete (data/inactive_teams.json): hidden from team lists,
    # pickers, search and standings; their past matches stay in the record
    inactive_path = os.path.join(ROOT, "data", "inactive_teams.json")
    if os.path.exists(inactive_path):
        with open(inactive_path, encoding="utf-8") as f:
            for row in json.load(f):
                t = row.get("team") if isinstance(row, dict) else None
                if t in data["teams"]:
                    data["teams"][t]["inactive"] = True
    meta = {k: bundle[k] for k in ("bundle_version", "generated_at",
                                   "data_through", "data_hash")}
    assets = json.load(open(os.path.join(HERE, "assets.json"), encoding="utf-8"))
    names = sorted(data["teams"])
    events, teams = data["events"], data["teams"]
    pairs, epairs = data["pairs"], data["epairs"]
    out_dir = os.path.dirname(os.path.abspath(out_path))
    imw = ImageWriter(out_dir)
    media_dir = lambda sub: {k: imw.url(v) for k, v in media_files(sub).items()}
    ev_logos = pinned_logos("events", assets["event_logos"])   # a hand-pinned logo wins over the download
    images = {
        "logos": team_logos(assets, imw),
        "maps": {mp: imw.url(v["path"]) for mp, v in assets["maps"].items()},
        "flags": {c: imw.url(p) for c, p in assets["flags"].items() if p},
        "events": {s: imw.url(p) for s, p in ev_logos.items() if p},
        # each event logo's width / height: the page sizes logos by area, not by one box (template evHead)
        "evar": {s: r for s, p in ev_logos.items() if p and (r := image_ratio(os.path.join(ROOT, p)))},
        # tournament art: data/raw/media/art/events/<event slug>.<ext> supplied by hand for one event,
        # else key art generated from the event logo's colours (event_art), else map art from the pool
        "evart": media_dir("events"),
        "evgen": {s: imw.put(svg.encode("utf-8"), ".svg") for s, svg in EA.all_event_art(assets, ROOT).items()},
        # each event logo's first saturated colour (tints the tournament art), from team_colors' decoder
        "evcolor": event_colors(ev_logos),
        "maptint": map_tints(assets["maps"]),
        # the site background (data/raw/media/backgrounds/: a dark arena with teal fog).
        # major: one fixed PGL artwork, fetched only while the Major tab is open.
        # crest: the gold lion beside the stage title, fetched when that tab renders
        "site": {k: imw.url(p) for k, p in (("bg", SITE_BG), ("major", MAJOR_BG), ("crest", MAJOR_CREST)) if os.path.exists(os.path.join(ROOT, p))},
    }
    fonts = font_faces(imw)
    og = og_tags(imw.url(OG_CARD) if os.path.exists(os.path.join(ROOT, OG_CARD)) else None)
    pruned = imw.prune()
    shards = pair_shards(data, out_dir)
    h2st = h2h_shards(data, out_dir)    # after pair_shards: Home's example matchups read DATA.h2h
    vdst = vd_shards(data, out_dir)
    rtst = rt_shards(data, out_dir)
    mjst = major_shards(data, out_dir)
    print(f"major section in {MAJOR_DIR}/{mjst['version']}/: {mjst['files']} files, {mjst['bytes'] // 1024} KB, "
          f"largest {mjst['largest'] // 1024} KB; index {len(json.dumps(data['major'], separators=(',', ':')))} bytes")
    # correlated maps (predictor.correlated_scorelines): the shared shock's fixed quantile nodes, so the page's one
    # fallback that builds scorelines from per-map chances (template corrScorelines: a BO5 view from map_p5) splits
    # the score as the engine does. Fixed size (SHOCK_NODES numbers); [] while series_sigma is absent / 0
    data["sn"] = [round(z, 6) for z in pr._shock_nodes(pr.CONFIG["series_sigma"])] if pr.CONFIG.get("series_sigma") else []
    plst = plays_file(data, out_dir)
    if plst:
        print(f"plays record in {PLAYS_DIR}/{plst['version']}/: {plst['plays']} plays, {plst['files']} files, "
              f"{plst['bytes'] // 1024} KB, largest {plst['largest'] // 1024} KB")
    local = os.path.basename(out_dir) != "public"
    live = live_origin(local)
    data["mkt"] = market_index(events, market_rows(), live)
    with open(os.path.join(out_dir, "mkt-calls.json"), "w", encoding="utf-8") as f:
        json.dump(market_calls(events, data["mkt"]), f, separators=(",", ":"))
    print(f"market index: {len(data['mkt']['m'])} matches with a mapped market, "
          f"{len(json.dumps(data['mkt'], separators=(',', ':')))} bytes; engine origin {live or 'not set'}")
    tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    drift_check(tpl, bundle)
    blob = js_json(data)
    # matchup notes (display only): the compact pre-rendered copy, null when the bundle has none
    notes = ND.page_payload(bundle["notes"]) if bundle.get("notes") else None
    # every value inlined into a <script> goes through js_json; all markers are filled in one pass
    html = fill_template(tpl, {"/*__DATA__*/null": blob,
                               "/*__IMAGES__*/null": js_json(images, ascii_only=True),
                               "/*__FIXTURES__*/null": js_json(bundle["fixtures"]),
                               "/*__RESULTS__*/null": js_json(bundle["results"]),
                               "/*__META__*/null": js_json(meta, ascii_only=True),
                               "/*__NOTES__*/null": js_json(notes),
                               "<!--__FONTS__-->": fonts,
                               "<!--__OG__-->": og},
                         # last: the policy hashes the inline scripts exactly as they are written (DATA included)
                         "<!--__CSP__-->", lambda page: csp_meta(page, local=local, live=live))
    os.makedirs(out_dir, exist_ok=True)
    # a static copy of the notes snapshot under notes/<inputs_version>/ (a core file and
    # one file per quarter of history): api/notes_api.py falls back to it when the
    # function bundle lacks viewer/notes-inputs.json
    if notes:
        nst = ND.write_shards(bundle["notes"], os.path.join(out_dir, "notes"))
        print(f"notes snapshot in notes/{nst['version']}/: {nst['files']} files, "
              f"{nst['bytes'] // 1024} KB, largest {nst['largest'] // 1024} KB")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    n_m = sum(len(e["matches"]) for e in events)
    n_p = sum(1 for e in events for m in e["matches"] if "pred" in m)
    print(f"wrote {out_path}: bundle v{bundle['bundle_version']} "
          f"(data through {bundle['data_through']}, generated {bundle['generated_at']}): "
          f"{len(events)} events, {len(teams)} teams, {n_m} matches "
          f"({n_p} pre-match calls), {len(pairs)} + {sum(len(v) for v in epairs.values())} matchups, "
          f"{len(bundle['fixtures'])} fixtures, {len(bundle['results'])} results, "
          f"{len(html.encode('utf-8')) // 1024} KB (data {len(blob.encode('utf-8')) // 1024} KB); "
          f"{len(imw.names)} images in {IMG_DIR}/ ({imw.bytes // 1024} KB, {pruned} stale removed); "
          f"matchup grids in {PAIR_DIR}/{shards['version']}/: {shards['files']} files, "
          f"{shards['bytes'] // 1024} KB, largest {shards['largest'] // 1024} KB; "
          f"head-to-head in {H2H_DIR}/{h2st['version']}/: {h2st['files']} files, {h2st['bytes'] // 1024} KB, "
          f"largest {h2st['largest'] // 1024} KB; veto chances in {VD_DIR}/{vdst['version']}/: "
          f"{vdst['files']} files, {vdst['bytes'] // 1024} KB, largest {vdst['largest'] // 1024} KB; "
          f"round tendencies in {RT_DIR}/{rtst['version']}/: {rtst['files']} files ({rtst['flagged']} with a lean), "
          f"{rtst['bytes'] // 1024} KB, largest {rtst['largest'] // 1024} KB")
    # form guardrails: never silent (docs/fixes/fix-form-windows.md)
    lines = guardrail_lines(events, bundle["data_through"])
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    print(f"form guardrails: {len(lines)} scheduled call(s) flagged")
    for ln in lines:
        # a notice: the call is published and labelled on its match card; nothing in the run failed
        print(("::notice title=Form guardrail::" if gha else "  FORM GUARDRAIL ") + ln)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "faceoff_viewer.html"))
