#!/usr/bin/env python3
"""Spark GPS: maps, search and turn-by-turn directions served from your own computer.

    python3 server.py            open http://localhost:8332
    python3 server.py --lan      also usable from other devices on your home network, with a key

Nothing is looked up online. The two demo cities are in maps/. For your own area see docs/YOUR_REGION.md."""
import json
import math
import sys
import threading
from pathlib import Path

from spark_gps import engines, web
from spark_gps.geo import meters
from spark_gps.router import Graph, NoRoute
from spark_gps.search import PlaceIndex

ROOT = Path(__file__).resolve().parent
DEFAULTS = {"router": {"engine": "builtin", "url": ""}, "search": {"engine": "builtin", "url": ""}, "map": None}
DEMO = {"san-francisco": {"view": [37.7815, -122.4180, 12.4], "start": {"name": "Ferry Building", "detail": "Demo start", "lat": 37.7952, "lon": -122.3934},
                          "try": [["Golden Gate Park", 37.7694, -122.4835], ["Coit Tower", 37.8023, -122.4058], ["Oracle Park", 37.7784, -122.3893], ["San Francisco Zoo", 37.7330, -122.5030]]},
        "seattle": {"view": [47.6165, -122.3380, 12.4], "start": {"name": "Pike Place Market", "detail": "Demo start", "lat": 47.6094, "lon": -122.3417},
                    "try": [["Space Needle", 47.6205, -122.3493], ["Gas Works Park", 47.6456, -122.3344], ["Alki Beach", 47.5800, -122.4095], ["Husky Stadium", 47.6503, -122.3016]]}}


class Gps:
    def __init__(self, config):
        self.config = {**DEFAULTS, **config}
        for part in ("router", "search"):
            self.config[part] = {**DEFAULTS[part], **(self.config[part] or {})}
        r, s = self.config["router"], self.config["search"]
        if r["engine"] not in ("builtin", *engines.ROUTERS) or s["engine"] not in ("builtin", "photon"):
            raise SystemExit("config.json: router.engine must be builtin, valhalla or osrm; search.engine must be builtin or photon")
        for part, c in (("router", r), ("search", s)):
            if c["engine"] != "builtin" and not str(c["url"]).startswith(("http://", "https://")):
                raise SystemExit("config.json: %s.url must start with http://" % part)
        self.lock, self.cities = threading.Lock(), {}

    def files(self):
        return sorted(p.name[:-len(".graph.json.gz")] for p in (ROOT / "maps").glob("*.graph.json.gz"))

    def city(self, key):
        """(graph, place index); a city is read into memory the first time it's used (about 0.2 s)."""
        if key not in self.files():
            raise web.Error(404, "no such city")
        with self.lock:
            if key not in self.cities:
                g = Graph(ROOT / "maps" / (key + ".graph.json.gz"))
                self.cities[key] = (g, PlaceIndex(g))
            return self.cities[key]

    # ---- answers for the page ----
    def info(self, _):
        out = []
        m = self.config["map"]
        if m:
            f = str(m.get("file", ""))
            if not (ROOT / "maps" / f).is_file():
                raise web.Error(500, "config.json: maps/%s is not there" % f)
            out.append({"key": "custom", "name": m.get("name", "My map"), "tiles": "maps/" + f, "view": m.get("view", [39.5, -98.35, 4]), "start": None, "try": []})
        for k in self.files():
            d = DEMO.get(k, {})
            g, _ = self.city(k)
            s, w, n, e = g.bbox
            out.append({"key": k, "name": g.name, "tiles": "maps/%s.pmtiles" % k, "bbox": g.bbox, "view": d.get("view", [(s + n) / 2, (w + e) / 2, 12]),
                        "start": d.get("start") or middle(g), "try": [{"name": a, "detail": "", "lat": b, "lon": c} for a, b, c in d.get("try", [])]})
        return {"cities": out, "router": self.config["router"]["engine"], "search": self.config["search"]["engine"]}

    def search(self, r):
        text = (r.arg("q") or "").strip()[:120]
        if len(text) < 2:
            return []
        near = None
        if r.arg("lat") and r.arg("lon"):
            near = point({"lat": r.arg("lat"), "lon": r.arg("lon")})
        if self.config["search"]["engine"] == "photon":
            return self.outside(engines.photon, self.config["search"]["url"], text, near)
        return self.city(self.builtin(r.arg("city")))[1].search(text, near)

    def builtin(self, key):
        if key == "custom":
            raise web.Error(400, "this map needs its own router and search server: see docs/YOUR_REGION.md")
        return key

    def where(self, r):
        p = point({"lat": r.arg("lat"), "lon": r.arg("lon")})
        if r.arg("city") == "custom":
            return {"name": "Dropped pin"}
        try:
            return {"name": self.city(r.arg("city"))[1].describe(p)}
        except NoRoute:
            return {"name": "Dropped pin"}

    def route(self, r):
        pts = r.body.get("points")
        if not isinstance(pts, list) or not 2 <= len(pts) <= 12:
            raise web.Error(400, "a trip needs 2 to 12 points")
        pts = [point(p) for p in pts]
        avoid = bool(r.body.get("avoid_highways"))
        eng = self.config["router"]
        if eng["engine"] != "builtin":
            return {"routes": self.outside(engines.ROUTERS[eng["engine"]], eng["url"], pts, avoid)}
        g = self.city(self.builtin(r.body.get("city")))[0]
        if not all(g.inside(p) for p in pts):
            raise web.Error(422, "That spot is outside the %s demo map." % g.name)
        try:
            return {"routes": g.routes(pts, avoid)}
        except NoRoute as e:
            raise web.Error(422, str(e)) from None

    @staticmethod
    def outside(fn, *a):
        try:
            return fn(*a)
        except engines.EngineError as e:
            raise web.Error(502, str(e)) from None


def middle(g):
    """Where trips start in a city you added yourself: the known place nearest the middle of its map."""
    s, w, n, e = g.bbox
    p = min(g.places, key=lambda p: meters((p[2], p[3]), ((s + n) / 2, (w + e) / 2)), default=None)
    return p and {"name": p[0], "detail": "Demo start", "lat": p[2], "lon": p[3]}


def point(p):
    try:
        lat, lon = float(p["lat"]), float(p["lon"])
    except (TypeError, KeyError, ValueError):
        raise web.Error(400, "a point needs lat and lon") from None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise web.Error(400, "that point is not on Earth")
    return lat, lon


def build(config=None):
    if config is None:
        f = ROOT / "config.json"
        try:
            config = json.loads(f.read_text()) if f.exists() else {}
        except ValueError as e:
            raise SystemExit("config.json is not valid JSON: %s" % e) from None
    gps = Gps(config)
    app = web.App("Spark GPS", ROOT / "web")
    app.folder("/maps/", ROOT / "maps")
    app.route("GET", "/api/info", gps.info)
    app.route("GET", "/api/search", gps.search)
    app.route("GET", "/api/where", gps.where)
    app.route("POST", "/api/route", gps.route)
    return app


def main():
    if sys.version_info < (3, 9):
        raise SystemExit("Spark GPS needs Python 3.9 or newer")
    p = web.add_arguments(web.argparse.ArgumentParser(description="Private maps and directions on your own computer"), 8332)
    args = p.parse_args()
    web.serve(web.start(build(), args, ROOT / "data"))


if __name__ == "__main__":
    main()
