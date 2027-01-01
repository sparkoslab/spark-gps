"""The web server: answers, safety rules, and the Valhalla / OSRM / Photon connections (against small stand-in servers)."""
import argparse
import http.client
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server
from spark_gps import web

HERE = {"lat": 37.7952, "lon": -122.3934}
THERE = {"lat": 37.7694, "lon": -122.4835}


def running(srv):
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


def call(port, method, path, body=None, headers=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Host": host or "localhost:%d" % port}
    if body is not None:
        h.update({"X-Spark": "1", "Content-Type": "application/json"})
    h.update(headers or {})
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r, data


def start(config=None, lan=False, folder=None):
    srv = web.start(server.build(config or {}), argparse.Namespace(port=0, lan=lan, host_name=[]), folder or ROOT / "data")
    return srv, running(srv)


class Answers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.port = start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path, **k):
        r, d = call(self.port, "GET", path, **k)
        return r.status, d

    def test_busy_port(self):
        with self.assertRaisesRegex(SystemExit, "Can't use port %d .*--port 8332" % self.port):
            web.start(server.build({}), argparse.Namespace(port=self.port, lan=False, host_name=[]), "")
        with self.assertRaisesRegex(SystemExit, "Can't use port 99999 .*65535.*--port"):
            web.start(server.build({}), argparse.Namespace(port=99999, lan=False, host_name=[]), "")

    def test_info_and_search(self):
        code, d = self.get("/api/info")
        self.assertEqual((code, [c["name"] for c in json.loads(d)["cities"]]), (200, ["San Francisco", "Seattle"]))
        code, d = self.get("/api/search?city=seattle&q=space%20needle")
        self.assertEqual(json.loads(d)[0]["name"], "Space Needle")
        self.assertEqual(self.get("/api/search?city=../../x&q=aa")[0], 404)

    def test_route(self):
        r, d = call(self.port, "POST", "/api/route", {"city": "san-francisco", "points": [HERE, THERE]})
        self.assertEqual(r.status, 200)
        self.assertGreater(json.loads(d)["routes"][0]["distance_m"], 5000)

    def test_bad_trips(self):
        for body, code in (({"city": "seattle", "points": [HERE, THERE]}, 422), ({"city": "seattle", "points": [HERE]}, 400), ({"points": 5}, 400),
                           ({"city": "seattle", "points": [{"lat": "x"}, HERE]}, 400), ({"city": "seattle", "points": [{"lat": float("nan"), "lon": 1}, HERE]}, 400),
                           ({"city": None, "points": [HERE, THERE]}, 404)):
            r, d = call(self.port, "POST", "/api/route", body)
            self.assertEqual(r.status, code, d)
            self.assertIn("error", json.loads(d))

    def test_map_file_ranges(self):
        r, d = call(self.port, "GET", "/maps/seattle.pmtiles", headers={"Range": "bytes=0-126"})
        self.assertEqual((r.status, len(d), d[:7]), (206, 127, b"PMTiles"))
        self.assertEqual(call(self.port, "GET", "/maps/seattle.pmtiles", headers={"Range": "bytes=999999999-"})[0].status, 416)

    def test_no_files_outside(self):
        for p in ("/../server.py", "/..%2fserver.py", "/maps/..%2f..%2fserver.py", "/maps/../server.py", "/data/key", "/config.json"):
            self.assertEqual(self.get(p)[0], 404, p)

    def test_other_sites_cannot_use_it(self):
        self.assertEqual(self.get("/api/info", host="evil.example")[0], 403)
        r, _ = call(self.port, "POST", "/api/route", {}, headers={"X-Spark": "0"})
        self.assertEqual(r.status, 403)
        r, _ = call(self.port, "GET", "/")
        self.assertIn("connect-src 'self'", r.headers["Content-Security-Policy"])


class HomeNetwork(unittest.TestCase):
    def test_key_needed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            srv, port = start(lan=True, folder=t)
            try:
                key = (Path(t) / "key").read_text()
                self.assertEqual(call(port, "GET", "/")[0].status, 401)
                self.assertEqual(call(port, "GET", "/?k=wrong")[0].status, 401)
                r, _ = call(port, "GET", "/?k=" + key)
                self.assertEqual(r.status, 303)
                cookie = r.headers["Set-Cookie"].split(";")[0]
                self.assertEqual(call(port, "GET", "/api/info", headers={"Cookie": cookie})[0].status, 200)
            finally:
                srv.shutdown()
                srv.server_close()


VALHALLA = {"trip": {"units": "miles", "summary": {"length": 1.0, "time": 240}, "legs": [{"shape": "_izlhA~rlgdF_{geC~ywl@_kwzCn`{nI", "summary": {"time": 240}, "maneuvers": [
    {"type": 1, "instruction": "Drive west on Main Street.", "street_names": ["Main Street"], "length": 0.4, "begin_shape_index": 0},
    {"type": 15, "instruction": "Turn left onto Oak Street.", "street_names": ["Oak Street"], "length": 0.6, "begin_shape_index": 1},
    {"type": 4, "instruction": "You have arrived at your destination.", "length": 0, "begin_shape_index": 2}]}]}}
OSRM = {"code": "Ok", "routes": [{"distance": 1000, "duration": 120, "legs": [{"steps": [
    {"distance": 600, "name": "Main Street", "maneuver": {"type": "depart", "bearing_after": 270}, "geometry": {"coordinates": [[-122.0, 37.0], [-122.01, 37.0]]}},
    {"distance": 400, "name": "Oak Street", "maneuver": {"type": "turn", "modifier": "slight right"}, "geometry": {"coordinates": [[-122.01, 37.0], [-122.01, 37.01]]}},
    {"distance": 0, "name": "", "maneuver": {"type": "arrive"}, "geometry": {"coordinates": [[-122.01, 37.01], [-122.01, 37.01]]}}]}]}]}
PHOTON = {"features": [{"geometry": {"coordinates": [-122.0, 37.0]}, "properties": {"housenumber": "12", "street": "Main Street", "city": "Springfield", "state": "Oregon"}}]}


class StandIn(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.seen.append((self.path, self.rfile.read(n)))
        d = OSRM if self.path.startswith("/route/v1") else PHOTON if self.path.startswith("/api") else VALHALLA
        b = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    do_GET = do_POST = answer


class OwnServers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = HTTPServer(("127.0.0.1", 0), StandIn)
        cls.url = "http://127.0.0.1:%d" % running(cls.fake)

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()

    def ask(self, config, method, path, body=None):
        srv, port = start(config)
        try:
            r, d = call(port, method, path, body)
            return r.status, json.loads(d)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_valhalla(self):
        code, d = self.ask({"router": {"engine": "valhalla", "url": self.url}}, "POST", "/api/route", {"points": [HERE, THERE]})
        r = d["routes"][0]
        self.assertEqual((code, r["engine"], [s["turn"] for s in r["steps"]]), (200, "valhalla", ["straight", "left", "arrive"]))
        self.assertAlmostEqual(r["distance_m"], 1609.3, places=0)

    def test_osrm(self):
        code, d = self.ask({"router": {"engine": "osrm", "url": self.url}}, "POST", "/api/route", {"points": [HERE, THERE]})
        r = d["routes"][0]
        self.assertEqual((code, [s["text"] for s in r["steps"]]), (200, ["Head west on Main Street", "Bear right onto Oak Street", "You have arrived"]))
        self.assertEqual(len(r["coords"]), 3)

    def test_photon(self):
        code, d = self.ask({"search": {"engine": "photon", "url": self.url}}, "GET", "/api/search?q=12+main")
        self.assertEqual((code, d[0]["name"], d[0]["detail"]), (200, "12 Main Street", "Springfield, Oregon"))

    def test_server_down(self):
        code, d = self.ask({"router": {"engine": "osrm", "url": "http://127.0.0.1:9"}}, "POST", "/api/route", {"points": [HERE, THERE]})
        self.assertEqual(code, 502)
        self.assertIn("can't reach", d["error"])


if __name__ == "__main__":
    unittest.main()
