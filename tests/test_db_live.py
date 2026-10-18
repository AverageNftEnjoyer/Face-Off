"""db/ against a real Postgres, in a throwaway schema t_<random> that is
dropped afterwards (even on failure). Skipped unless FACEOFF_PG_TESTS=1 and a
DATABASE_URL is configured (environment or .env).

Covers: migrate twice (second applies nothing), a changed applied migration
is refused, upsert_series twice for both sources (second run writes
nothing), load_records == json.load of each file, per-source row counts and
50 random series spot-checked column by column with plain SQL, snapshot reconcile
(update / delete / insert, maps shrinking, date-scoped deletes), the
predictions upsert rule, player_map_stats and both views.
"""
import copy
import json
import os
import sys
import time
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import migrate  # noqa: E402
import pgconn  # noqa: E402
import queries  # noqa: E402

LIVE = os.environ.get("FACEOFF_PG_TESTS") == "1" and pgconn.configured()
FILES = (("matches.json", "main"), ("matches_lower.json", "lower"))


def load(name):
    with open(os.path.join(paths.DATA, name), encoding="utf-8") as f:
        return json.load(f)


@unittest.skipUnless(LIVE, "set FACEOFF_PG_TESTS=1 and DATABASE_URL to run the live database tests")
class LiveCase(unittest.TestCase):
    def setUp(self):
        self.schema = "t_" + uuid.uuid4().hex[:12]
        self.addCleanup(pgconn.drop_schema, self.schema)
        self.conn = pgconn.connect(schema=self.schema)
        self.addCleanup(self.conn.close)
        self.assertEqual(migrate.migrate(self.conn), [v for v, _, _ in migrate.migrations()])

    def sql(self, q, params=()):
        with self.conn.cursor() as cur:
            cur.execute(q, params)
            return cur.fetchall() if cur.description else None


class TestMigrateAndSync(LiveCase):
    def test_migrate_again_is_a_no_op(self):
        self.assertEqual(migrate.migrate(self.conn), [])
        self.assertEqual([s[2] for s in migrate.status(self.conn)], ["applied"] * len(migrate.migrations()))
        self.assertEqual(self.sql("SELECT current_schema()")[0][0], self.schema)
        self.conn.rollback()

    def test_changed_applied_migration_is_refused(self):
        self.sql("UPDATE schema_migrations SET checksum = 'x' WHERE version = '0001'")
        self.conn.commit()
        with self.assertRaises(pgconn.DBError) as cm:
            migrate.migrate(self.conn)
        self.assertIn("changed", str(cm.exception))
        self.assertEqual(migrate.status(self.conn)[0][2], "CHANGED")

    def test_full_sync_twice_and_load_back(self):
        timings = {}
        for name, source in FILES:
            records = load(name)
            t = time.time()
            first = queries.upsert_series(self.conn, source, records)
            self.conn.commit()
            timings[source] = time.time() - t
            self.assertEqual(first["series"], {"inserted": len(records), "updated": 0, "deleted": 0, "unchanged": 0})
            n_maps = sum(len(r["maps"]) for r in records)
            self.assertEqual(first["maps"]["inserted"], n_maps)
            t = time.time()
            second = queries.upsert_series(self.conn, source, records)
            self.conn.commit()
            timings[source + " again"] = time.time() - t
            for table in ("series", "maps"):
                self.assertEqual((second[table]["inserted"], second[table]["updated"], second[table]["deleted"]),
                                 (0, 0, 0), (source, table))
            self.assertEqual(second["series"]["unchanged"], len(records))
            self.assertEqual(second["maps"]["unchanged"], n_maps)
            self.assertEqual(queries.load_records(source, conn=self.conn), records)
        counts = queries.table_counts(self.conn)
        self.assertEqual(counts["series"], counts["series.main"] + counts["series.lower"])
        self.assertEqual(counts["series.main"], len(load("matches.json")))
        print("\n  upsert timings: " + ", ".join(f"{k} {v:.1f}s" for k, v in timings.items()), file=sys.stderr)

    def test_row_counts_and_50_random_rows_spot_checked(self):
        """After a full load: per-source series / maps counts equal the files,
        and 50 random series (seeded, both sources) read back with plain SQL
        (not through pgrows) match their JSON record column by column, type
        included."""
        import datetime
        import random
        recs = {source: load(name) for name, source in FILES}
        for source, records in recs.items():
            queries.upsert_series(self.conn, source, records)
        self.conn.commit()
        counts = queries.table_counts(self.conn)
        for source, records in recs.items():
            self.assertEqual(counts[f"series.{source}"], len(records))
            self.assertEqual(self.sql("SELECT count(*) FROM maps m JOIN series s USING (series_id) "
                                      "WHERE s.source = %s", (source,))[0][0],
                             sum(len(r["maps"]) for r in records), source)
        self.assertEqual(counts["series"], sum(map(len, recs.values())))

        pool = [(s, i) for s, records in recs.items() for i in range(len(records))]
        picked = random.Random(20261018).sample(pool, 50)
        self.assertEqual({s for s, _ in picked}, {"main", "lower"})
        cols = ("series_id", "source", "ord", "date", "event", "event_page", "tier", "kind", "best_of",
                "team_a", "team_b", "winner", "ext_match_id", "extra")
        for source, i in picked:
            rec = recs[source][i]
            rows = self.sql(f"SELECT {', '.join(cols)} FROM series WHERE series_id = %s", (rec["match_id"],))
            self.assertEqual(len(rows), 1, rec["match_id"])
            row = dict(zip(cols, rows[0]))
            want = {"series_id": rec["match_id"], "source": source, "ord": i,
                    "date": datetime.date.fromisoformat(rec["date"]), "kind": rec.get("kind"),
                    **{k: rec.get(k) for k in ("event", "event_page", "tier", "best_of", "team_a", "team_b",
                                               "winner", "ext_match_id")}}
            for c, v in want.items():
                self.assertEqual(row[c], v, (rec["match_id"], c))
                self.assertIs(type(row[c]), type(v), (rec["match_id"], c))
            if row["extra"] is not None:      # only unusual key order / unknown keys
                extra = dict(row["extra"])
                self.assertEqual(extra.pop("__keys__", list(rec)), list(rec), rec["match_id"])
                self.assertEqual(extra, {k: rec[k] for k in extra}, rec["match_id"])
            maps = self.sql("SELECT map_number, map_name, winner, score_a, score_b FROM maps "
                            "WHERE series_id = %s ORDER BY map_number", (rec["match_id"],))
            self.assertEqual(maps, [(n, mp["map"], mp["winner"], None, None)
                                    for n, mp in enumerate(rec["maps"], 1)], rec["match_id"])
        self.conn.rollback()

    def test_reconcile_updates_deletes_inserts(self):
        records = load("matches.json")
        queries.upsert_series(self.conn, "main", records)
        self.conn.commit()
        stamp = self.sql("SELECT updated_at FROM series WHERE series_id = %s", (records[0]["match_id"],))[0][0]

        new = copy.deepcopy(records)
        r5 = new[5]
        r5["winner"] = r5["team_b"] if r5["winner"] == r5["team_a"] else r5["team_a"]
        dropped_map = len(new[10]["maps"]) > 0
        new[10]["maps"] = new[10]["maps"][:-1]
        gone = new.pop()
        added = dict(copy.deepcopy(gone), match_id="feedfacecafe", team_a="Newcomers")
        new.append(added)
        n = queries.upsert_series(self.conn, "main", new)
        self.conn.commit()
        self.assertEqual(n["series"]["inserted"], 1)
        self.assertEqual(n["series"]["updated"], 1)
        self.assertEqual(n["series"]["deleted"], 1)
        self.assertEqual(n["maps"]["deleted"], len(gone["maps"]) + int(dropped_map))
        self.assertEqual(n["maps"]["inserted"], len(added["maps"]))
        self.assertEqual(queries.load_records("main", conn=self.conn), new)
        # unchanged rows were not rewritten
        self.assertEqual(self.sql("SELECT updated_at FROM series WHERE series_id = %s",
                                  (records[0]["match_id"],))[0][0], stamp)

        # date-scoped reconcile: a missing series outside the range is kept
        k = 100
        victim = new[k]
        fewer = new[:k] + new[k + 1:]
        last = fewer[-1]["date"]
        if victim["date"] < last:
            n = queries.upsert_series(self.conn, "main", fewer, date_from=last, date_to=last)
            self.assertEqual(n["series"]["deleted"], 0)
        n = queries.upsert_series(self.conn, "main", fewer, date_from=victim["date"], date_to=victim["date"])
        self.assertEqual(n["series"]["deleted"], 1)
        self.conn.commit()
        self.assertEqual(queries.maps_for_series(victim["match_id"], conn=self.conn), [])
        # the other source is untouched by a main sync
        self.assertEqual(queries.table_counts(self.conn)["series.lower"], 0)
        since = queries.series_since(last, conn=self.conn)
        self.assertEqual(since, [r for r in fewer if r["date"] >= last])

    def test_predictions_rule(self):
        base = dict(source="live", date="2026-10-17", team_a="A", team_b="B", best_of=3, conn=self.conn)
        self.assertEqual(queries.record_prediction("m1", "v1", predicted_prob=0.6, **base), "inserted")
        self.assertEqual(queries.record_prediction("m1", "v1", predicted_prob=0.6, **base), "unchanged")
        self.assertEqual(queries.record_prediction("m1", "v1", predicted_prob=0.65, interval_lo=0.5, **base),
                         "updated")
        created = queries.prediction_history("v1", conn=self.conn)[0]["created_at"]
        self.assertEqual(queries.record_prediction("m1", "v1", predicted_prob=0.7, actual_winner="A",
                                                   actual_scoreline="2-1", **base), "updated")
        # frozen: a newer pick no longer changes the row, a None result does not clear it
        self.assertEqual(queries.record_prediction("m1", "v1", predicted_prob=0.9, **base), "unchanged")
        self.assertEqual(queries.record_prediction("m1", "v1", predicted_prob=0.9, actual_scoreline="2-0", **base),
                         "updated")
        row = queries.prediction_history("v1", conn=self.conn)[0]
        self.assertEqual((row["predicted_prob"], row["interval_lo"], row["actual_winner"], row["actual_scoreline"]),
                         (0.7, None, "A", "2-0"))   # the result call's pick had no interval
        self.assertEqual(row["created_at"], created)
        self.assertEqual(row["date"], "2026-10-17")
        n = queries.record_predictions([dict(series_id="m2", model_version="v1", source="walkforward",
                                             date="2026-10-16", team_a="C", team_b="D", predicted_prob=0.123456789012345)],
                                       conn=self.conn)
        self.assertEqual(n, {"inserted": 1, "updated": 0, "unchanged": 0})
        self.assertEqual(len(queries.prediction_history(conn=self.conn)), 2)
        self.assertEqual(queries.prediction_history("v1", conn=self.conn)[0]["series_id"], "m2")
        self.assertEqual(queries.prediction_history("v1", conn=self.conn)[0]["predicted_prob"], 0.123456789012345)
        with self.assertRaises(pgconn.DBError):
            queries.record_prediction("m3", "v1", predicted_prob=0.5, **dict(base, source="nope"))


class TestPlayerForm(LiveCase):
    def test_views_and_player_form(self):
        def rec(mid, date, page):
            return {"match_id": mid, "date": date, "event": page, "team_a": "T", "team_b": "U", "winner": "T",
                    "best_of": 1, "maps": [{"map": "Nuke", "winner": "T"}], "event_page": page,
                    "ext_match_id": None, "tier": "S"}
        recs = [rec("s1", "2026-01-10", "E0"), rec("s2", "2026-05-01", "E1"), rec("s3", "2026-06-01", "E2")]
        queries.upsert_series(self.conn, "main", recs)
        rows = [dict(series_id="s1", map_number=1, player="p1", team="T", kills=10, deaths=20),
                dict(series_id="s2", map_number=1, player="p1", team="T", kills=25, deaths=15),
                dict(series_id="s3", map_number=1, player="p1", team="T", kills=20, deaths=20),
                dict(series_id="s3", map_number=1, player="p2", team="T", kills=5, deaths=9)]
        self.assertEqual(queries.upsert_player_map_stats(self.conn, rows),
                         {"inserted": 4, "updated": 0, "unchanged": 0})
        self.assertEqual(queries.upsert_player_map_stats(self.conn, rows),
                         {"inserted": 0, "updated": 0, "unchanged": 4})
        self.conn.commit()
        self.assertEqual(self.sql("SELECT plus_minus FROM player_map_stats WHERE series_id = 's2'"), [(10,)])
        # anchor 2026-06-01: recent (2026-03-03, 2026-06-01] = s2, s3; base = s1
        view = self.sql("SELECT player, team, maps_90d, pm_90d, maps_base, pm_base, form_delta "
                        "FROM player_form_90d ORDER BY player")
        self.assertEqual(view, [("p1", "T", 2, 5.0, 1, -10.0, 15.0), ("p2", "T", 1, -4.0, 0, None, None)])
        f = queries.player_form("P1", conn=self.conn)
        self.assertEqual((f["anchor"], f["team"], f["maps_recent"], f["pm_recent"], f["maps_base"], f["pm_base"],
                          f["form_delta"]), ("2026-06-01", "T", 2, 5.0, 1, -10.0, 15.0))
        # E2 starts 2026-06-01: s3 itself is not used; p1 recent = s2 (+10), base = s1 (-10); p2 has no history
        t = queries.team_form_delta("T", "E2", conn=self.conn)
        self.assertEqual(t, {"team": "T", "event_page": "E2", "event_start": "2026-06-01",
                             "starters": ["p1", "p2"], "form_delta": 20.0})
        self.assertIsNone(queries.team_form_delta("T", "E0", conn=self.conn)["form_delta"])
        self.assertEqual(queries.team_form_delta("T", "nope", conn=self.conn)["starters"], [])
        # a map deleted by a sync takes its player rows with it
        queries.upsert_series(self.conn, "main", recs[:2])
        self.assertEqual(self.sql("SELECT count(*) FROM player_map_stats")[0][0], 2)
        self.conn.rollback()


if __name__ == "__main__":
    unittest.main()
