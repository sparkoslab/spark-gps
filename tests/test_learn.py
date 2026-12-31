"""Learning your pace: what it keeps, what it never keeps, and what it does to the times."""
import json
import os
import random
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import argparse

import server
from spark_gps import web
from spark_gps.eta_learn import ANY, FORGET, HIGHWAY, MAIN, SIDE, SLOTS, Learner, demo, road, slot
from spark_gps.router import Graph
from test_server import HERE, THERE, call, running

MONDAY_8 = time.mktime((2024, 1, 1, 8, 0, 0, 0, 0, -1))
SLOW = [[HIGHWAY, 20000, 800, 1600]]


class Kept(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "new" / "gps_history.db"
        self.l = Learner(self.file)
        self.addCleanup(self.l.close)

    def test_nothing_is_written_until_you_say_so(self):
        l = self.l
        self.assertEqual((l.on, l.add("builtin", SLOW), l.pace("builtin"), l.state("builtin")), (False, 0, None, {"on": False, "meters": 0, "rows": []}))
        l.clear()
        l.switch(False)
        self.assertFalse(self.file.parent.exists())
        l.switch(True)
        self.assertEqual((l.on, l.add("builtin", SLOW)), (True, 1))
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_off_neither_learns_nor_uses(self):
        self.l.switch(True)
        self.l.add("builtin", SLOW, MONDAY_8)
        self.l.switch(False)
        self.assertEqual((self.l.add("builtin", SLOW), self.l.pace("builtin", MONDAY_8)), (0, None))
        self.assertEqual(len(self.l.state("builtin")["rows"]), 1)          # kept until you clear it
        self.l.switch(True)
        self.assertGreater(self.l.pace("builtin", MONDAY_8)[HIGHWAY], 1.3)

    def test_it_survives_a_restart(self):
        self.l.switch(True)
        self.l.add("builtin", SLOW, MONDAY_8)
        again = Learner(self.file)
        self.assertEqual((again.on, again.pace("builtin", MONDAY_8)), (True, self.l.pace("builtin", MONDAY_8)))
        again.close()

    def test_no_place_no_date_no_trip_in_the_file(self):
        self.l.switch(True)
        for _ in range(50):
            self.l.add("builtin", SLOW, MONDAY_8)
        db = sqlite3.connect(str(self.file))
        self.addCleanup(db.close)
        self.assertEqual(sorted(r[0] for r in db.execute("SELECT name FROM pragma_table_info('pace')")), ["actual", "engine", "meters", "planned", "road", "slot"])
        self.assertEqual(db.execute("SELECT count(*) FROM pace").fetchone()[0], 1)          # fifty drives, one line
        self.assertEqual(sorted(r[0] for r in db.execute("SELECT name FROM settings")), ["meters", "on"])

    def test_clear_leaves_nothing_behind(self):
        self.l.switch(True)
        self.l.add("builtin", SLOW, MONDAY_8)
        self.assertIn(b"Weekday morning", self.file.read_bytes())
        self.l.clear()
        self.assertNotIn(b"Weekday morning", self.file.read_bytes())
        self.assertEqual((self.l.on, self.l.state("builtin")["meters"], self.l.pace("builtin")), (True, 0, None))
        self.assertEqual([p.name for p in self.file.parent.iterdir()], ["gps_history.db"])

    def test_a_broken_file_never_costs_directions(self):
        self.file.parent.mkdir()
        self.file.write_bytes(b"this is not a database" * 100)
        srv = web.start(server.build({}, Learner(self.file)), argparse.Namespace(port=0, lan=False, host_name=[]), "")
        port = running(srv)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertEqual(call(port, "POST", "/api/route", {"city": "san-francisco", "points": [HERE, THERE]})[0].status, 200)
        self.assertIn("can't be read", json.loads(call(port, "GET", "/api/info")[1])["learn"]["trouble"])
        self.assertEqual(call(port, "POST", "/api/learn", {"do": "on"})[0].status, 500)
        self.assertEqual(self.file.read_bytes()[:22], b"this is not a database")


class Numbers(unittest.TestCase):
    def setUp(self):
        self.l = Learner()
        self.addCleanup(self.l.close)
        self.l.switch(True)

    def test_little_driving_changes_little(self):
        self.l.add("builtin", [[HIGHWAY, 500, 20, 60]], MONDAY_8)
        self.assertAlmostEqual(self.l.pace("builtin", MONDAY_8)[HIGHWAY], 660 / 620, places=6)          # counted once, against ten minutes of the map's guess
        for _ in range(60):
            self.l.add("builtin", SLOW, MONDAY_8)
        self.assertAlmostEqual(self.l.pace("builtin", MONDAY_8)[HIGHWAY], 2, delta=.05)

    def test_the_right_road_at_the_right_time(self):
        for _ in range(30):
            self.l.add("builtin", [[HIGHWAY, 20000, 800, 1600], [SIDE, 5000, 800, 800]], MONDAY_8)
            self.l.add("builtin", [[HIGHWAY, 20000, 800, 800]], MONDAY_8 + 4 * 3600)
        am, noon, night = (self.l.pace("builtin", MONDAY_8 + h * 3600) for h in (0, 4, 14))
        self.assertGreater(am[HIGHWAY], 1.9)
        self.assertLess(noon[HIGHWAY], 1.1)
        self.assertLess(am[SIDE], 1.05)
        self.assertTrue(1.2 < night[HIGHWAY] < 1.8, night)   # never driven at night: the average of the other times
        self.assertIsNone(self.l.pace("osrm", MONDAY_8))     # another engine makes other guesses

    def test_it_forgets_the_old_job(self):
        for _ in range(40):
            self.l.add("builtin", SLOW, MONDAY_8)
        for _ in range(int(FORGET * 3 / 800)):
            self.l.add("builtin", [[HIGHWAY, 20000, 800, 800]], MONDAY_8)
        self.assertLess(self.l.pace("builtin", MONDAY_8)[HIGHWAY], 1.15)

    def test_nonsense_is_left_out(self):
        nan, inf = float("nan"), float("inf")
        bad = [["Runway", 1, 1, 1], [HIGHWAY, -1, 1, 1], [HIGHWAY, nan, 1, 1], [HIGHWAY, 1, inf, 1], [HIGHWAY, 1, 1, 0], [HIGHWAY, True, 1, 1], [HIGHWAY, "1", 1, 1], [HIGHWAY, 9000, 100, 100]]
        self.assertEqual(sum(self.l.add("builtin", [b]) if not isinstance(b[1], str) else 0 for b in bad), 0)
        self.assertIsNone(self.l.pace("builtin"))

    def test_slots_and_roads(self):
        got = [slot(MONDAY_8 + h * 3600) for h in (-3, 0, 1.99, 2, 6.99, 7, 10.99, 11, 5 * 24)]
        self.assertEqual([SLOTS.index(s) for s in got], [4, 0, 0, 1, 1, 2, 2, 4, 3])
        self.assertEqual([road(k) for k in ("motorway_link", "trunk", "primary", "tertiary_link", "residential", "living_street")], [HIGHWAY, HIGHWAY, MAIN, MAIN, SIDE, SIDE])

    def test_the_demo_is_made_of_drives(self):
        made = demo()
        self.addCleanup(made.close)
        d = made.state("builtin")
        self.assertEqual((d["on"], len(d["rows"])), (True, 15))
        self.assertGreater(d["meters"], 500000)


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = Graph(ROOT / "maps/san-francisco.graph.json.gz")

    def trips(self, n):
        rnd = random.Random(5)
        s, w, north, e = self.g.bbox
        while n:
            a, b = ((rnd.uniform(s, north), rnd.uniform(w, e)) for _ in range(2))
            try:
                yield self.g.snap(a), self.g.snap(b)
                n -= 1
            except Exception:
                pass

    def cost(self, edges, pace):
        return sum((self.g.secs[e >> 1] + (self.g.turn_cost(p, e) if p is not None else 0)) * pace[road(self.g.kind(e))] for p, e in zip([None] + edges, edges))

    def test_the_parts_add_up(self):
        for r in self.g.routes([(37.7952, -122.3934), (37.7694, -122.4835)]):
            self.assertAlmostEqual(sum(s for _, _, s in r["roads"]), r["duration_s"], delta=.6)
            self.assertEqual((r["roads"][0][0], sorted(set(x[0] for x in r["roads"]))), (0, [x[0] for x in r["roads"]]))

    def test_an_even_pace_picks_the_same_way(self):
        for a, b in self.trips(8):
            self.assertEqual(self.g._edges(a, b), self.g._edges(a, b, pace={HIGHWAY: 1, MAIN: 1, SIDE: 1}))

    def test_a_learned_pace_finds_the_way_that_is_quickest_for_you(self):
        """Never slower than the map's own way, also when some roads are quicker than the map says (then a careless search would stop too early)."""
        other = 0
        for pace in ({HIGHWAY: 2, MAIN: 1, SIDE: 1}, {HIGHWAY: .7, MAIN: 1.1, SIDE: 1.2}):
            for a, b in self.trips(8):
                mine, usual = self.g._edges(a, b, pace=pace), self.g._edges(a, b)
                other += mine != usual
                share = 90 * max(pace.values())              # the first and last street are only driven in part, which the plain sum doesn't know
                self.assertLessEqual(self.cost(mine[1:-1], pace), self.cost(usual[1:-1], pace) + share)
        self.assertGreater(other, 2)


class Page(unittest.TestCase):
    def start(self, learner, config=None):
        srv = web.start(server.build(config or {}, learner), argparse.Namespace(port=0, lan=False, host_name=[]), "")
        self.port = running(srv)
        self.addCleanup(learner.close)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def post(self, path, body, code=200, **kw):
        r, d = call(self.port, "POST", path, body, **kw)
        self.assertEqual(r.status, code, d)
        return json.loads(d)

    def test_on_drive_route_clear_off(self):
        self.start(Learner())
        trip = {"city": "san-francisco", "points": [HERE, THERE]}
        before = self.post("/api/route", trip)["routes"]
        self.assertNotIn("map_s", before[0])
        self.assertEqual(self.post("/api/drove", {"spans": [[MAIN, 9000, 900, 1800]]}), {"counted": 0})          # still off
        self.assertTrue(self.post("/api/learn", {"do": "on"})["on"])
        for _ in range(20):
            self.post("/api/drove", {"spans": [[r, 9000, 900, 1800] for r in (HIGHWAY, MAIN, SIDE)]})
        after = self.post("/api/route", trip)["routes"]
        self.assertAlmostEqual(after[0]["duration_s"] / after[0]["map_s"], 2, delta=.1)
        self.assertEqual([r["duration_s"] for r in after], sorted(r["duration_s"] for r in after))
        self.assertEqual(len(self.post("/api/learn", {"do": "clear"})["rows"]), 0)
        self.assertEqual(self.post("/api/route", trip)["routes"], before)
        self.assertFalse(self.post("/api/learn", {"do": "off"})["on"])

    def test_bad_requests(self):
        self.start(Learner())
        for path, body in (("/api/learn", {"do": "x"}), ("/api/learn", {}), ("/api/learn", {"do": ["on"]}), ("/api/drove", {}), ("/api/drove", {"spans": [[1, 2]]}), ("/api/drove", {"spans": [[[], 1, 1, 1]]}), ("/api/drove", {"spans": "x"})):
            self.post(path, body, 400)
        self.post("/api/learn", {"do": "on"}, 403, headers={"X-Spark": "0"})
        self.post("/api/learn", {"do": "on"})
        self.assertEqual(self.post("/api/drove", {"spans": [[MAIN, "a", None, []]]}), {"counted": 0})

    def test_your_own_router_learns_as_one(self):
        from test_server import HTTPServer, StandIn
        fake = HTTPServer(("127.0.0.1", 0), StandIn)
        url = "http://127.0.0.1:%d" % running(fake)
        self.addCleanup(fake.server_close)
        self.addCleanup(fake.shutdown)
        self.start(Learner(), {"router": {"engine": "osrm", "url": url}})
        self.post("/api/learn", {"do": "on"})
        self.assertEqual(self.post("/api/route", {"points": [HERE, THERE]})["routes"][0]["roads"], [[0, ANY, 120]])
        for _ in range(20):
            self.post("/api/drove", {"spans": [[ANY, 9000, 900, 1350]]})
        self.assertAlmostEqual(self.post("/api/route", {"points": [HERE, THERE]})["routes"][0]["duration_s"], 179, delta=3)


class Command(unittest.TestCase):
    def test_the_demo_leaves_your_history_alone(self):
        with tempfile.TemporaryDirectory() as t:
            mine = Path(t) / "gps_history.db"
            mine.write_bytes(b"mine")
            p = subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--demo", "--port", "0"], stdout=subprocess.PIPE, text=True, env={**os.environ, "SPARK_OS_FOLDER": t, "PYTHONDONTWRITEBYTECODE": "1"})
            try:
                port = int(p.stdout.readline().rsplit(":", 1)[1])
                d = json.loads(call(port, "GET", "/api/info")[1])["learn"]
                self.assertEqual((d["demo"], d["on"], len(d["rows"])), (True, True, 15))
                self.assertIn("map_s", json.loads(call(port, "POST", "/api/route", {"city": "seattle", "points": [{"lat": 47.6094, "lon": -122.3417}, {"lat": 47.6456, "lon": -122.3344}]})[1])["routes"][0])
                call(port, "POST", "/api/learn", {"do": "clear"})
            finally:
                p.terminate()
                p.wait()
                p.stdout.close()
            self.assertEqual((mine.read_bytes(), [x.name for x in Path(t).iterdir()]), (b"mine", ["gps_history.db"]))


if __name__ == "__main__":
    unittest.main()
