"""The built-in router and search on the two demo cities."""
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spark_gps.geo import decode_polyline, meters, turn_angle
from spark_gps.router import Graph, NoRoute
from spark_gps.search import PlaceIndex

SF = Graph(ROOT / "maps/san-francisco.graph.json.gz")
SEA = Graph(ROOT / "maps/seattle.graph.json.gz")
FERRY, PARK = (37.7952, -122.3934), (37.7694, -122.4835)


class Routes(unittest.TestCase):
    # distance and no-traffic time OSRM gave for the same trips on 2026-12-30
    OSRM = [(SF, (37.8024, -122.4058), (37.7609, -122.4350), 4.92, 15.0), (SF, (37.7785, -122.3893), (37.7330, -122.5030), 9.75, 19.0),
            (SF, (37.7600, -122.4148), (37.8080, -122.4177), 3.82, 11.7), (SEA, (47.6097, -122.3422), (47.6205, -122.3493), 1.02, 3.9),
            (SEA, (47.6456, -122.3344), (47.5763, -122.4090), 10.68, 23.7), (SEA, (47.6553, -122.3035), (47.6015, -122.3340), 5.68, 13.3),
            (SEA, (47.5952, -122.3316), (47.6686, -122.3840), 6.93, 16.5)]

    def test_close_to_osrm(self):
        for g, a, b, miles, minutes in self.OSRM:
            r = g.routes([a, b], alternates=0)[0]
            self.assertAlmostEqual(r["distance_m"] / 1609.34, miles, delta=miles * 0.12)
            self.assertAlmostEqual(r["duration_s"] / 60, minutes, delta=minutes * 0.2)

    def test_line_is_unbroken_and_legal(self):
        rnd = random.Random(7)
        for g in (SF, SEA):
            s, w, n, e = g.bbox
            done = 0
            while done < 12:
                a, b = ((rnd.uniform(s, n), rnd.uniform(w, e)) for _ in range(2))
                try:
                    sa, sb = g.snap(a, 250), g.snap(b, 250)
                except NoRoute:
                    continue
                edges = g._edges(sa, sb)
                for p, q in zip(edges, edges[1:]):
                    self.assertEqual(g.ends(p)[1], g.ends(q)[0], "edges must touch")
                    self.assertTrue(g.allowed(p, q, g.ends(p)[1]), "forbidden turn")
                for x in edges:
                    self.assertFalse(x & 1 and g.segs[x >> 1][8] & 1, "wrong way on a one-way street")
                r = g.routes([a, b], alternates=0)[0]
                self.assertLess(max(meters(p[::-1], q[::-1]) for p, q in zip(r["coords"], r["coords"][1:])), 4000)
                self.assertAlmostEqual(meters(sa[3], r["coords"][0][::-1]), 0, delta=2)
                self.assertAlmostEqual(meters(sb[3], r["coords"][-1][::-1]), 0, delta=2)
                done += 1

    def test_steps(self):
        r = SF.routes([FERRY, PARK])[0]
        st = r["steps"]
        self.assertEqual((st[0]["type"], st[-1]["type"]), ("depart", "arrive"))
        self.assertEqual([s["index"] for s in st], sorted(s["index"] for s in st))
        self.assertAlmostEqual(sum(s["length_m"] for s in st), r["distance_m"], delta=5)
        self.assertTrue(all(s["text"] for s in st))

    def test_alternates_differ(self):
        rs = SF.routes([FERRY, PARK])
        self.assertGreater(len(rs), 1)
        self.assertEqual(len({str(r["coords"]) for r in rs}), len(rs))

    def test_avoid_highways(self):
        a, b = (47.6553, -122.3035), (47.5763, -122.3300)
        def highway(r):
            return any("I 5" in s["text"] or "Freeway" in s["text"] or "Expressway" in s["text"] for s in r["steps"])
        self.assertTrue(highway(SEA.routes([a, b], alternates=0)[0]))
        self.assertFalse(highway(SEA.routes([a, b], avoid_highways=True, alternates=0)[0]))

    def test_stops_and_short_hops(self):
        r = SF.routes([FERRY, (37.8023, -122.4058), PARK])[0]
        self.assertEqual([s["type"] for s in r["steps"]].count("stop"), 1)
        near = SF.routes([(37.7952, -122.3934), (37.79525, -122.39345)])[0]
        self.assertLess(near["distance_m"], 2500)

    def test_nowhere(self):
        with self.assertRaises(NoRoute):
            SF.snap((37.75, -122.60))


class Search(unittest.TestCase):
    sf, sea = PlaceIndex(SF), PlaceIndex(SEA)

    def first(self, ix, q):
        r = ix.search(q)
        return r[0]["name"] if r else None

    def test_names(self):
        self.assertEqual(self.first(self.sf, "oracle park"), "Oracle Park")
        self.assertEqual(self.first(self.sf, "golden gate pk"), None)
        self.assertEqual(self.first(self.sf, "golden gate pa"), "Golden Gate Park")
        self.assertEqual(self.first(self.sea, "space nee"), "Space Needle")
        self.assertEqual(self.first(self.sea, "gas works"), "Gas Works Park")

    def test_corners_and_shortcuts(self):
        self.assertEqual(self.first(self.sf, "mission & 24th"), "Mission Street & 24th Street")
        self.assertEqual(self.first(self.sf, "van ness and lombard st"), "Van Ness Avenue & Lombard Street")
        self.assertEqual(self.first(self.sea, "pike st & 3rd ave"), "Pike Street & 3rd Avenue")

    def test_strange_input(self):
        for q in ("", "&", "& &", "%%%", "'; drop", "a" * 500, "\u2603"):
            self.assertIsInstance(self.sf.search(q), list)

    def test_describe(self):
        self.assertIn("Pike", self.sea.describe((47.6097, -122.3422)))


class Geo(unittest.TestCase):
    def test_basics(self):
        self.assertEqual(turn_angle(350, 10), 20)
        self.assertEqual(turn_angle(10, 350), -20)
        self.assertEqual(decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5), [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]])


if __name__ == "__main__":
    unittest.main()
