"""The matchup grids are served as files, not inlined (viewer/build_viewer.py pair_shards).

Generator: every call lands in exactly one file or stays inline, with the same value; a match
with no stored call keeps its pair's call inline (the Matches list reads it at first paint);
files are named by a hash of the grids and an older version is removed.
Page: the one reader (template pairCode) answers inline, loaded, absent, failed and pending.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import build_viewer as BV  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "viewer", "template.html")


def call(p):
    return {"p": p, "b": [p - .1, p + .1]}


def sample():
    teams = {t: {"slug": t.lower()} for t in ("Alpha", "Beta", "Gamma")}
    pairs = {f"{a}|{b}": call(.5 + .1 * i) for i, (a, b) in enumerate(
        [(a, b) for a in teams for b in teams if a != b])}
    epairs = {"cup": {"Alpha|Beta": call(.61), "Beta|Alpha": call(.39)}, "empty": {}}
    events = [{"slug": "cup", "matches": [
        {"t1": "Alpha", "t2": "Beta", "pred": call(.7)},       # stored call: nothing inline
        {"t1": "Beta", "t2": "Alpha"},                        # no call: the cup grid's entry stays inline
        {"t1": "Gamma", "t2": "Alpha"},                       # not in the cup grid: today's grid entry
        {"t1": "Gamma", "t2": None}]}]
    return {"teams": teams, "pairs": pairs, "epairs": epairs, "events": events}


class PairShards(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out, True)

    def read(self, ver, *rel):
        with open(os.path.join(self.out, "pairs", ver, *rel), encoding="utf-8") as f:
            return json.load(f)

    def test_every_call_is_kept_once_with_its_value(self):
        data = sample()
        pairs, epairs = json.loads(json.dumps(data["pairs"])), json.loads(json.dumps(data["epairs"]))
        st = BV.pair_shards(data, self.out)
        ix, ver = data["pshard"], st["version"]
        self.assertEqual(ix["v"], ver)
        back = dict(data["pairs"])
        for a in ix["p"]:
            back.update({f"{a}|{b}": c for b, c in self.read(ver, f"{a.lower()}.json").items()})
        self.assertEqual(back, pairs)
        eback = {ev: dict(g) for ev, g in data["epairs"].items()}
        for ev, ts in ix["e"].items():
            for a in ts:
                eback.setdefault(ev, {}).update({f"{a}|{b}": c for b, c in self.read(ver, "e", ev, f"{a.lower()}.json").items()})
        self.assertEqual(eback, {k: v for k, v in epairs.items() if v})   # an empty grid has no file
        self.assertEqual(st["files"], len(ix["p"]) + sum(map(len, ix["e"].values())))

    def test_only_calls_a_list_needs_stay_inline(self):
        data = sample()
        BV.pair_shards(data, self.out)
        self.assertEqual(data["epairs"], {"cup": {"Beta|Alpha": call(.39)}})
        self.assertEqual(data["pairs"], {"Gamma|Alpha": sample()["pairs"]["Gamma|Alpha"]})

    def test_version_follows_the_grids_and_old_versions_go(self):
        v1 = BV.pair_shards(sample(), self.out)["version"]
        self.assertEqual(BV.pair_shards(sample(), self.out)["version"], v1)
        changed = sample()
        changed["pairs"]["Alpha|Beta"] = call(.55)
        v2 = BV.pair_shards(changed, self.out)["version"]
        self.assertNotEqual(v1, v2)
        self.assertEqual(os.listdir(os.path.join(self.out, "pairs")), [v2])

    def test_shared_slug_refuses(self):
        data = sample()
        data["teams"]["Beta"]["slug"] = "alpha"
        with self.assertRaises(SystemExit):
            BV.pair_shards(data, self.out)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PairReader(unittest.TestCase):
    """The page's pairCode, run on stub files: inline, loaded, absent, failed, pending."""

    def test_states(self):
        with open(TEMPLATE, encoding="utf-8") as f:
            src = f.read()
        start, end = src.index("const PAIRS = {"), src.index("// the tournament's own grid first")
        script = """
const T = { Alpha: { slug: "alpha" }, Beta: { slug: "beta" }, Gamma: { slug: "gamma" } };
const DATA = { pairs: { "Gamma|Beta": { p: 0.3 } }, epairs: {},
  pshard: { v: "v1", p: ["Alpha", "Beta"], e: { cup: ["Alpha"] } } };
const files = { "pairs/v1/alpha.json": { Beta: { p: 0.6 } }, "pairs/v1/e/cup/alpha.json": { Beta: { p: 0.7 } } };
const location = { hash: "#home" };
let renders = 0; const rerender = () => { renders++; };
const fetch = url => url in files ? Promise.resolve({ ok: true, json: () => Promise.resolve(files[url]) })
  : url.endsWith("beta.json") ? Promise.reject(new Error("offline")) : Promise.resolve({ ok: false });
""" + src[start:end] + """
const out = {};
out.inline = pairCode(null, "Gamma", "Beta");
out.noFile = pairCode(null, "Gamma", "Alpha");
out.pending = pairCode(null, "Alpha", "Beta") === undefined;
out.pendingFailed = pairCode(null, "Beta", "Alpha") === undefined;
setTimeout(() => {
  out.loaded = pairCode(null, "Alpha", "Beta");
  out.absent = pairCode(null, "Alpha", "Gamma");
  out.failed = pairCode(null, "Beta", "Alpha");
  out.event = pairCode("cup", "Alpha", "Beta") === undefined ? "pending" : "?";
  setTimeout(() => {
    out.event = pairCode("cup", "Alpha", "Beta");
    out.renders = renders;
    out.oneFetchEach = Object.keys(PAIRS.got).length;
    console.log(JSON.stringify(out));
  }, 20);
}, 20);
"""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "reader.js")
            with open(p, "w", encoding="utf-8") as f:
                f.write(script)
            r = subprocess.run([shutil.which("node"), p], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["inline"], {"p": 0.3})
        self.assertIsNone(out["noFile"])                 # no file listed for this team: absent, no request
        self.assertTrue(out["pending"] and out["pendingFailed"])
        self.assertEqual(out["loaded"], {"p": 0.6})
        self.assertIsNone(out["absent"])                 # file loaded, pair not in it
        self.assertIsNone(out["failed"])                 # network error: the no-call state
        self.assertEqual(out["event"], {"p": 0.7})
        self.assertEqual(out["oneFetchEach"], 3)         # each file asked for once, kept for the visit
        self.assertEqual(out["renders"], 3)              # one re-render per file that settled


if __name__ == "__main__":
    unittest.main()
