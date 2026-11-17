#!/usr/bin/env python3
"""
page_assets.py -- the files the page shows besides its data: images, fonts, the
link-preview tags and the colours read from logos.

Moved out of viewer/build_viewer.py (2026-11-16); build_viewer re-exports every
name below for one release.

  * ImageWriter: each image the page uses copied to OUT_DIR/img/<content hash>.<ext>
    (only image files under data/raw/media/; an unsafe SVG is refused, svg_problem,
    also used by collectors/fetch_assets.py).
  * font_faces: the self-hosted Saira fonts (docs/security/07-polyfill-io.md).
  * og_tags: description, Open Graph and X card tags for link previews.
  * team_logos, media_files, pinned_logos, image_ratio, map_tints, event_colors,
    city_slug: which image each team / event / map gets.

The page's Content-Security-Policy and the template fill stay in build_viewer.py.
Stdlib only.
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import team_colors as TC  # noqa: E402

ROOT = paths.ROOT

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


def team_logos(assets, imw):
    """{team: logo url} for every team the page can name: the team page's logo
    (assets "teams", also for teams left off the site for having no current
    lineup), else the icon its Liquipedia team template shows (assets "icons",
    fetch_assets.template_icons). A team in neither keeps the initials badge."""
    out = {t: imw.url(i["dark_path"] or i["path"]) for t, i in assets.get("icons", {}).items()
           if i.get("dark_path") or i.get("path")}
    out.update({t: imw.url(r["logo_dark_path"]) for t, r in assets["teams"].items() if r.get("logo_dark_path")})
    return out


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
    (collectors/fetch_assets.py) re-downloads every logo from Liquipedia and would overwrite a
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
