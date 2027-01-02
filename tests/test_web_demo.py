"""The browser demo: it builds from today's files, and its JavaScript gives the same answers as the real server, question for question.

The real server runs as it is, over HTTP, in its --demo mode. Both sides get the same clock, and neither may stop looking for other routes
because the computer is busy. GPS_QUESTIONS=6000 asks that many; without it a quick run asks fewer."""
import argparse
import contextlib
import http.client
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/web_demo")]
import server
from spark_gps import eta_learn, router, web

import build

NODE, CITIES, TALE = shutil.which("node"), ("san-francisco", "seattle"), 125
CLOCK = [1767283200 + d * 86400 + h * 3600 for d in (0, 2) for h in (8, 12, 17, 23)]          # a Thursday and a Saturday, four times of day
RUN = """
const fs = require("fs"), vm = require("vm"), [, , folder, tales, out] = process.argv, all = [];
for (const tale of JSON.parse(fs.readFileSync(tales))) {
  class Clock extends Date { constructor(...a) { a.length ? super(...a) : super(tale.at * 1000); } static now() { return tale.at * 1000; } }
  const box = { Date: Clock, performance: { now: () => 0 }, URLSearchParams };
  vm.runInNewContext(fs.readFileSync(folder + "/worker.js", "utf8") + ";this.GPS = GPS;", box);
  box.GPS.teach(JSON.parse(fs.readFileSync(folder + "/known.json")));
  box.GPS.load(tale.city, JSON.parse(fs.readFileSync(folder + "/maps/" + tale.city + ".json")));
  all.push(tale.asks.map(([path, body]) => box.GPS.ask(path, body || undefined)));
}
fs.writeFileSync(out, JSON.stringify(all));
"""
WEIRD = ["&", "& &", "a", "  ", "at", "pike at", "/3rd", "%%%", "'; drop", "a" * 500, "\u2603 cafe", "caf\u00e9", "Caf\u00e9 & Mission", "th", "st & st", "1st/Pike", "band and", "MISSION AT 24TH", "the", "and and and", "l'", "o\u2019farrell & jones", "\u0130stanbul", "24th  &  mission", "\u00e9and pine"]


def q(path, **args):
    return path + "?" + urllib.parse.urlencode(args, quote_via=urllib.parse.quote)


def asks(key, n, seed):
    """Trips and searches somebody could make, and some nobody would."""
    dice, g = random.Random(seed), server.Gps({}).city(key)[0]
    s, w, north, e = g.bbox
    names = [p[0] for p in g.places] + [x for x in {g.strings[i[4]] for i in g.segs} if x]
    names.sort()
    oneway = [i for i, x in enumerate(g.segs) if x[8] & 1 and x[2] > 800]

    def spot():
        return [round(dice.uniform(s, north), 6), round(dice.uniform(w, e), 6)]

    def street():                                          # a few steps from a street, where people are
        a, b = dice.choice(g.nodes)
        return [a + dice.uniform(-4e-4, 4e-4), b + dice.uniform(-4e-4, 4e-4)]

    def place():
        p = dice.choice(g.places)
        return [p[2], p[3]]

    def both_ends(i, back):
        a, b = g.nodes[g.segs[i][0]], g.nodes[g.segs[i][1]]
        at = [[a[k] + (b[k] - a[k]) * f for k in (0, 1)] for f in (.25, .75)]
        return at[::-1] if back else at

    def typed():
        x = dice.choice(names)
        x = x[:dice.randint(2, len(x))] if len(x) > 2 and dice.random() < .5 else x
        return dice.choice([x, x.lower(), x.upper(), " " + x, x.replace("Street", "st").replace("Avenue", "Ave")])
    out = []
    while len(out) < n:
        r, body = dice.random(), {"city": key, "avoid_highways": dice.random() < .25}
        if r < .58:
            kind = dice.choices(("places", "streets", "anywhere", "close", "same", "one-way", "stops"), (30, 30, 12, 6, 4, 12, 6))[0]
            pts = {"places": lambda: [place(), place()], "streets": lambda: [street(), street()], "anywhere": lambda: [spot(), spot()], "same": lambda: [street()] * 2,
                   "close": lambda: (lambda p: [p, [p[0] + dice.uniform(-6e-4, 6e-4), p[1] + dice.uniform(-6e-4, 6e-4)]])(street()), "one-way": lambda: both_ends(dice.choice(oneway), dice.random() < .7),
                   "stops": lambda: [dice.choice((place, street))() for _ in range(dice.randint(3, 6))]}[kind]()
            out.append((kind, "api/route", {**body, "points": [{"lat": a, "lon": b} for a, b in pts]}))
        elif r < .93:
            kind = dice.choices(("name", "corner", "strange"), (55, 35, 10))[0]
            text = typed() if kind == "name" else dice.choice(WEIRD) if kind == "strange" else dice.choice((" & ", " and ", " at ", "/", "&")).join((typed(), typed())) if dice.random() < .3 else corner(g, dice)
            near = dict(zip(("lat", "lon"), dice.choice((spot, street))())) if dice.random() < .7 else {}
            out.append((kind, q("api/search", city=key, q=text, **near), None))
        elif r < .98:
            out.append(("pin", q("api/where", city=key, **dict(zip(("lat", "lon"), dice.choice((spot, street))()))), None))
        elif r < .99:
            out.append(("learning", "api/learn", {"do": dice.choice(("on", "on", "off", "on", "clear") if dice.random() < .2 else ("on", "off", "on"))}))
        else:
            out.append(("nonsense", *dice.choice((("api/route", {**body, "points": []}), ("api/route", {**body, "points": 5}), ("api/route", {**body, "points": [{"lat": "x", "lon": 1}] * 2}), ("api/route", {**body, "points": [{"lat": 91, "lon": 1}] * 2}),
                                                  ("api/route", {**body, "points": [{"lat": 10, "lon": 10}] * 2}), ("api/route", {"city": "atlantis", "points": [{"lat": 37.78, "lon": -122.42}] * 2}), ("api/route", {**body, "points": [{"lat": 37.78}] * 2}),
                                                  ("api/learn", {"do": "x"}), ("api/learn", None), (q("api/search", city=key), None), (q("api/search", city="x", q="park"), None), (q("api/where", city=key, lat="a", lon="2"), None), ("api/nothing", None)))))
    return out


def corner(g, dice):
    while True:
        names = sorted({g.strings[g.segs[e >> 1][4]] for e in g.out[dice.randrange(len(g.nodes))]} - {""})
        if len(names) > 1:
            return dice.choice((" & ", " and ", " AT ", "/")).join(dice.sample(names, 2))


def real(tale):
    """What the real server answers."""
    clock = types.SimpleNamespace(mktime=time.mktime, localtime=lambda when=None: time.localtime(tale["at"] if when is None else when))
    with mock.patch.object(eta_learn, "time", clock), mock.patch.object(router, "time", types.SimpleNamespace(monotonic=lambda: 0)), contextlib.redirect_stdout(None):
        srv = web.start(server.build({}, eta_learn.demo(), True), argparse.Namespace(port=0, lan=False, host_name=[]), ROOT / "data")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c, out = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=60), []
        for path, body in tale["asks"]:
            c.request("POST" if body else "GET", "/" + path, json.dumps(body) if body else None, {"X-Spark": "1", "Content-Type": "application/json"})
            r = c.getresponse()
            out.append([r.status, json.loads(r.read())])
            if r.status != 200:
                c.close()                                  # the server hangs up after an error
        c.close()
        srv.shutdown()
        srv.server_close()
    return out


def same(a, b, slack=0):
    """Equal to the last digit, with two exceptions, both of them numbers that neither side rounds: how many seconds of a route are on each kind
    of road (a millionth of a second) and the learned speeds."""
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(same(a[k], b[k], {"roads": 1e-6, "rows": 1e-12}.get(k, slack)) for k in a)
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(same(x, y, slack) for x, y in zip(a, b))
    if isinstance(a, bool) or not isinstance(a, (int, float)) or isinstance(b, bool) or not isinstance(b, (int, float)):
        return a == b and type(a) is type(b)
    return abs(a - b) <= slack


def last_digit(a, b):
    """The same route, except that a point moved by 0.000001 degree or a length by 0.1 m. JavaScript's sine and Python's can differ in the 16th
    digit, and then a number that sits exactly between two roundings falls to the other side."""
    def rest(x):
        return {k: rest(v) for k, v in x.items() if k not in ("coords", "roads", "at_m", "length_m", "distance_m")} if isinstance(x, dict) else [rest(v) for v in x] if isinstance(x, list) else x

    def moved(x):
        return [n for r in x[1]["routes"] for n in [r["distance_m"] / 1e5, *(s[k] / 1e5 for s in r["steps"] for k in ("at_m", "length_m")), *(v for c in r["coords"] for v in c)]]
    return a[0] == b[0] == 200 and "routes" in a[1] and "routes" in b[1] and same(rest(a), rest(b)) and same(moved(a), moved(b), 1.1e-6)


@unittest.skipUnless(NODE, "needs Node")
class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = build.build(Path(cls.tmp.name) / "gps")
        (cls.out / "known.json").write_text(json.dumps(build.known()))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_answers_as_the_server(self):
        n = int(os.environ.get("GPS_QUESTIONS", 500))
        plan = [asks(CITIES[i % 2], TALE, 494 + i) for i in range(-(-n // TALE))]
        tales = [{"city": CITIES[i % 2], "at": CLOCK[i % len(CLOCK)], "asks": [a[1:] for a in p]} for i, p in enumerate(plan)]
        k = min(int(os.environ.get("GPS_JOBS", 6)), len(tales))
        runs = []
        for i in range(0, k):
            f, o = Path(self.tmp.name) / ("asks%d" % i), Path(self.tmp.name) / ("answers%d" % i)
            f.write_text(json.dumps(tales[i::k]))
            runs.append((subprocess.Popen([NODE, "-e", RUN, "-", str(self.out), str(f), str(o)], stderr=subprocess.PIPE, text=True), o))
        demo = [None] * len(tales)
        with ProcessPoolExecutor(k) as pool:
            want = list(pool.map(real, tales))
        for i, (p, o) in enumerate(runs):
            err = p.communicate()[1]
            self.assertEqual(p.returncode, 0, err[-2000:])
            demo[i::k] = json.loads(o.read_text())
        seen, differ, digit = Counter(), [], 0
        for p, w, d in zip(plan, want, demo):
            for (kind, path, body), a, b in zip(p, w, d):
                seen[kind] += 1
                routes = a[1].get("routes", []) if isinstance(a[1], dict) else []
                seen.update({"%d routes" % len(routes): 1} if routes else {"refused": 1} if a[0] != 200 else {})
                seen.update({"turns": sum(len(r["steps"]) for r in routes), "line points": sum(len(r["coords"]) for r in routes)})
                if not same(a, b) and last_digit(a, b):
                    digit += 1
                elif not same(a, b):
                    differ.append((kind, path, body, a, b))
        print("\n%d answers compared, %d differ, %d more only by one in the last digit. %s" % (sum(map(len, plan)), len(differ), digit, dict(seen)))
        if os.environ.get("GPS_DIFF"):
            Path(os.environ["GPS_DIFF"]).write_text(json.dumps(differ))
        self.assertEqual(len(differ), 0, str(differ[:1])[:3000])
        self.assertLessEqual(digit, 1 + n // 1000)
        for kind in ("places", "one-way", "same", "stops", "corner", "3 routes", "refused"):
            self.assertGreater(seen[kind], 0, kind)
