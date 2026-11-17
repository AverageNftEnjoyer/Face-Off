const DATA = /*__DATA__*/null;
const IMG = /*__IMAGES__*/null;
// the site background image, if the build shipped one (CSS reads --site-bg)
if (IMG && IMG.site && IMG.site.bg) document.documentElement.style.setProperty("--site-bg", `url("${IMG.site.bg}")`);
const FIXTURES = /*__FIXTURES__*/null;   // upcoming matches, expanded prediction form (docs/site/bundle-schema.md)
const RESULTS = /*__RESULTS__*/null;     // recent results with model verdicts (docs/site/bundle-schema.md)
const META = /*__META__*/null;           // {bundle_version, generated_at, data_through, data_hash}
const NOTES = /*__NOTES__*/null;         // matchup notes, display only (docs/site/notes-contracts.md); null when the bundle has none
// the bundle schema this page reads; build_viewer.py's drift check fails the build when it is not
// the version the build writes (SUPPORTED_BUNDLE_VERSION)
const PAGE_BUNDLE_VERSION = 4;

/* Bundle contract: refuse to render a bundle whose schema version we don't understand. */
if (!META || META.bundle_version !== PAGE_BUNDLE_VERSION || !DATA || !FIXTURES || !RESULTS) {
  document.getElementById("view").innerHTML = `<section class="panel"><h2>Data unavailable</h2>
    <p class="dim">This page build's data bundle (v${META && META.bundle_version}) isn't supported by this page version. The site needs a fresh build from a compatible bundle.</p></section>`;
  throw new Error("unsupported bundle: refusing to render");
}

/* Shared staleness badge: one component, bundle-owned values, rendered verbatim.
   data_through is the last match date ingested; generated_at is the bundle build time. */
const staleBadge = (long) => `<span class="stale" title="Bundle v${META.bundle_version} · built ${esc(META.generated_at)} · data hash ${esc(META.data_hash)}">latest result <b>${esc(fmtDate(META.data_through))}</b>${long ? ` · updated ${esc(String(META.generated_at).replace("T", " ").slice(0, 16))} UTC` : ""}</span>`;

