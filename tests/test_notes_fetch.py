"""collectors/notes_fetch.py: one call per team (form + news in one answer),
3-day scope, 24 h TTL, monthly budget guard, schema rejection, idempotent
merge, failure policy, per-team isolation, manifest and cost. No network: the
LLM is a fake, the bundle is a small synthetic one in a temp folder."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import notes_fetch  # noqa: E402

NOW = datetime(2026, 10, 14, 12, 0, 0, tzinfo=timezone.utc)
URL = "https://www.hltv.org/t"     # an allowed source site (notes_facts.SOURCE_HOSTS)


def bundle(teams, day="2026-10-16"):
    """{team: [players]} -> a minimal bundle; teams play pairwise on `day`."""
    names = list(teams)
    fx = [{"day": day, "team_a": names[i], "team_b": names[i + 1] if i + 1 < len(names) else names[0]}
          for i in range(0, len(names), 2)]
    return {"fixtures": fx, "data": {
        "teams": {t: {"roster": [{"id": p, "coach": False} for p in ps] + [{"id": "coach_" + t, "coach": True}]}
                  for t, ps in teams.items()},
        "players": {}}}


def resp(obj=None, text=None, inp=1000, out=200, searches=1):
    o = [{"type": "web_search_call", "status": "completed"} for _ in range(searches)]
    o.append({"type": "message", "content": [{"type": "output_text",
                                               "text": text if text is not None else json.dumps(obj)}]})
    return {"status": "completed", "output": o, "usage": {"input_tokens": inp, "output_tokens": out}}


def player(p, r30=1.1, rb=1.0, maps=20, url=URL + "/form", found=True):
    return {"player": p, "found": found, "rating_last30": r30, "rating_baseline": rb, "baseline": "last12m",
            "maps_last30": maps, "rating_version": "3.0", "source_url": url}


def item(team, **kw):
    return dict({"type": "stand_in", "team": team, "player": "sub", "date": "2026-10-12",
                 "source_url": URL + "/news", "replaced": None, "until": None, "event": None,
                 "move": None, "other_team": None}, **kw)


def answer(players=(), news=()):
    return {"players": list(players), "news": list(news)}


class FakeLLM:
    """key -> response (dict) or exception (raised)."""

    def __init__(self, table, default=None):
        self.table, self.default, self.calls = table, default, []

    def __call__(self, key, body):
        self.calls.append((key, body))
        r = self.table.get(key, self.default)
        if isinstance(r, Exception):
            raise r
        if r is None:
            raise notes_fetch.FetchError("no answer")
        return r


def good_table(teams):
    return {f"team|{t}": resp(answer([player(p) for p in ps]), searches=2) for t, ps in teams.items()}


class Base(unittest.TestCase):
    TEAMS = {"Alpha": ["a1", "a2"], "Bravo Esports": ["b1", "b2"]}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bundle = os.path.join(self.tmp, "bundle.json")
        self.write_bundle(bundle(self.TEAMS))
        self.out = os.path.join(self.tmp, "facts.json")
        self.man = os.path.join(self.tmp, "manifest.json")
        self.log = os.path.join(self.tmp, notes_fetch.LOG_NAME)

    def write_bundle(self, b):
        with open(self.bundle, "w", encoding="utf-8") as f:
            json.dump(b, f)

    def run_fetch(self, llm, now=NOW, extra=(), env=None):
        argv = ["--bundle", self.bundle, "--out", self.out, "--manifest", self.man, "--concurrency", "2"] + list(extra)
        with contextlib.redirect_stderr(io.StringIO()):
            return notes_fetch.main(argv, now=now, llm=llm, env={"FACEOFF_LLM_PROVIDER": "openai", **(env or {})})

    def manifest(self):
        with open(self.man, encoding="utf-8") as f:
            return json.load(f)

    def store(self):
        with open(self.out, encoding="utf-8") as f:
            return json.load(f)

    def raw(self):
        with open(self.out, "rb") as f:
            return f.read()

    def log_lines(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(x) for x in f]


class OneCallPerTeam(Base):

    def test_cost_arithmetic_and_log(self):
        self.run_fetch(FakeLLM(good_table(self.TEAMS)))
        m = self.manifest()
        self.assertEqual((m["input_tokens"], m["output_tokens"], m["web_search_calls"]), (2000, 400, 4))
        want = 2000 / 1e6 * notes_fetch.PRICE_INPUT_PER_M + 400 / 1e6 * notes_fetch.PRICE_OUTPUT_PER_M \
            + 4 * notes_fetch.PRICE_WEB_SEARCH_PER_CALL
        self.assertAlmostEqual(m["est_cost_usd"], round(want, 4))
        self.assertIn("ESTIMATES", m["pricing_estimate"]["note"])
        self.run_fetch(FakeLLM(good_table(self.TEAMS)), now=NOW + timedelta(hours=1))
        self.assertEqual([x["llm_calls"] for x in self.log_lines()], [2, 0])
        self.assertEqual(self.log_lines()[1]["cache_hits"], 2)


class Rejections(Base):
    def test_rejection_paths(self):
        t = good_table(self.TEAMS)
        t["team|Alpha"] = resp(answer(
            [player("a1", r30=3.4), player("a2", url=None), player("zz9")],
            [item("Alpha", source_url=""), item("Nobody FC"), item("Alpha", player="ok_sub")]))
        t["team|Bravo Esports"] = resp(text="Bravo are playing really well lately.")      # prose
        self.assertEqual(self.run_fetch(FakeLLM(t)), 0)      # 1 failure of 2: not > 50%
        m = self.manifest()
        reasons = {(r["kind"], r.get("player")): r["reasons"] for r in m["facts_rejected"]}
        self.assertIn("rating_last30 3.4 outside", reasons[("form", "a1")][0])
        self.assertEqual(reasons[("form", "a2")], ["missing source_url"])
        self.assertEqual(reasons[("form", "zz9")], ["player 'zz9' is not on the Alpha roster"])
        news_rej = sorted(r["reasons"][0] for r in m["facts_rejected"] if r["kind"] == "news")
        self.assertEqual(news_rej, ["missing source_url", "unknown team 'Nobody FC'"])
        self.assertEqual(len(m["fetches_failed"]), 1)
        self.assertIn("not JSON", m["fetches_failed"][0]["reason"])
        s = self.store()
        self.assertEqual(s["form"], [])
        self.assertEqual([f["player"] for f in s["news"]], ["ok_sub"])
        self.assertNotIn("team|Bravo Esports", m["checked"])   # a failed team is retried next run
        self.assertIn("team|Alpha", m["checked"])


class CacheAndMerge(Base):
    def test_24h_ttl(self):
        t = good_table(self.TEAMS)
        self.run_fetch(FakeLLM(t))
        before = self.raw()
        llm = FakeLLM(t)
        self.assertEqual(self.run_fetch(llm, now=NOW + timedelta(hours=23)), 0)
        self.assertEqual(llm.calls, [])
        m = self.manifest()
        self.assertEqual((m["cache_hits"], m["cache_hit_rate"], m["store_changed"]), (2, 1.0, False))
        self.assertEqual(self.raw(), before)          # byte-identical
        llm = FakeLLM(t)
        self.run_fetch(llm, now=NOW + timedelta(hours=25))
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(len(self.store()["form"]), 8)                  # append-only history


class Budget(Base):
    TEAMS = {"Alpha": ["a1"], "Bravo Esports": ["b1"], "Charlie": ["c1"], "Delta": ["d1"]}

    def seed_log(self, *lines):
        with open(self.log, "w", encoding="utf-8") as f:
            for ln in lines:
                f.write(json.dumps(ln) + "\n")

    def test_budget_stops_calls_without_failing(self):
        worst = notes_fetch.worst_call_usd()
        # this month's live spend leaves room for exactly two worst-case calls; other months and
        # dry runs do not count
        self.seed_log({"run_at": "2026-10-01T06:47:00Z", "mode": "live", "est_cost_usd": 1.0 - 2.5 * worst},
                      {"run_at": "2026-09-30T06:47:00Z", "mode": "live", "est_cost_usd": 50},
                      {"run_at": "2026-10-02T06:47:00Z", "mode": "dry-run", "est_cost_usd": 50})
        expensive = {k: resp(answer([player(k.split("|")[1][0].lower() + "1")]), inp=notes_fetch.WORST_INPUT_TOKENS,
                             out=notes_fetch.MAX_OUTPUT_TOKENS, searches=notes_fetch.MAX_TOOL_CALLS)
                     for k in good_table(self.TEAMS)}       # each call costs exactly the worst case
        llm = FakeLLM(expensive)
        self.assertEqual(self.run_fetch(llm, extra=["--concurrency", "1"], env={"OPENAI_API_KEY": "x"}), 0)
        m = self.manifest()
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual([d["reason"] for d in m["deferred"]], ["monthly budget reached"] * 2)
        b = m["budget"]
        self.assertTrue(b["stopped"])
        self.assertEqual(b["limit_usd"], 1.0)
        self.assertAlmostEqual(b["spent_before_run_usd"], round(1.0 - 2.5 * worst, 4))
        self.assertAlmostEqual(b["spent_month_usd"], round(b["spent_before_run_usd"] + m["est_cost_usd"], 4))
        self.assertLessEqual(b["spent_month_usd"], 1.0)
        self.assertAlmostEqual(b["remaining_usd"], round(1.0 - b["spent_month_usd"], 4))
        self.assertIn("monthly budget reached", " ".join(m["warnings"]))
        self.assertEqual(m["fetches_failed"], [])
        self.assertNotIn("team|Charlie", m["checked"])                 # deferred, asked next run
        self.assertTrue(self.log_lines()[-1]["budget_stopped"])

    def test_spent_budget_makes_no_call_and_env_sets_the_limit(self):
        self.seed_log({"run_at": "2026-10-03T06:47:00Z", "mode": "live", "est_cost_usd": 0.99})
        llm = FakeLLM(good_table(self.TEAMS))
        self.assertEqual(self.run_fetch(llm), 0)
        self.assertEqual(llm.calls, [])
        self.assertEqual(self.manifest()["units_deferred"], 4)
        llm = FakeLLM(good_table(self.TEAMS))
        self.run_fetch(llm, env={"FACEOFF_NOTES_BUDGET_USD": "5"})
        self.assertEqual(len(llm.calls), 4)
        self.assertEqual(self.manifest()["budget"]["limit_usd"], 5.0)


class FailurePolicy(Base):

    def test_missing_key(self):
        argv = ["--bundle", self.bundle, "--out", self.out, "--manifest", self.man]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(notes_fetch.main(argv, now=NOW, env={"FACEOFF_LLM_PROVIDER": "openai"}), 0)   # local: message only
            self.assertFalse(os.path.exists(self.man))
            self.assertEqual(notes_fetch.main(argv, now=NOW, env={"FACEOFF_LLM_PROVIDER": "openai", "GITHUB_ACTIONS": "true"}), 1)
        self.assertIn("OPENAI_API_KEY", self.manifest()["error"])


class Secrets(unittest.TestCase):
    """The manifest and log are committed in public and pasted into issues:
    the API key must never reach them."""

    def test_redact(self):
        key = "sk-proj-AbC123_def-456"
        msg = f"Incorrect API key provided: sk-proj-****456. Bearer {key}"
        out = notes_fetch.redact(msg, key)
        self.assertNotIn(key, out)
        self.assertNotIn("sk-proj-****456", out)
        self.assertIn("[redacted]", out)
        self.assertEqual(notes_fetch.redact("no secrets here"), "no secrets here")

    def test_http_error_detail_is_redacted(self):
        import urllib.error
        key = "sk-test-SECRETSECRET"
        body = io.BytesIO(json.dumps({"error": {"message": f"Incorrect API key provided: {key}"}}).encode())
        err = urllib.error.HTTPError(notes_fetch.API_URL, 401, "Unauthorized", {}, body)
        llm = notes_fetch.LiveLLM(key)
        orig = notes_fetch.netsafe._open                # the one network call (collectors/netsafe.py)
        notes_fetch.netsafe._open = lambda *a, **k: (_ for _ in ()).throw(err)
        try:
            with self.assertRaises(notes_fetch.FetchError) as cm:
                llm("unit", {})
        finally:
            notes_fetch.netsafe._open = orig
        self.assertNotIn("SECRETSECRET", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
