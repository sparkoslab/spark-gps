"""The real page in a hidden browser: search, route, demo drive, phone size. Needs `pip install playwright` and `playwright install
chromium`; skipped without them."""
import argparse
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server
from spark_gps import web
from spark_gps.eta_learn import Learner, demo

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = web.start(server.build({}), argparse.Namespace(port=0, lan=False, host_name=[]), ROOT / "data")
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = "http://localhost:%d" % cls.srv.server_address[1]
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(args=["--mute-audio"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.srv.shutdown()
        cls.srv.server_close()

    def open(self, **kw):
        ctx = self.browser.new_context(**{"viewport": {"width": 1280, "height": 800}, **kw})
        page, self.bad, self.away = ctx.new_page(), [], []
        page.on("pageerror", lambda e: self.bad.append(str(e)))
        page.on("console", lambda m: self.bad.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: self.away.append(r.url) if r.url.startswith("http") and not r.url.startswith(self.url) else None)
        page.on("requestfailed", lambda r: self.bad.append("%s %s" % (r.failure, r.url)) if r.failure != "net::ERR_ABORTED" else None)
        page.goto(self.url)
        self.until(page, "!!window.gpsMap && gpsMap.loaded()")
        self.addCleanup(ctx.close)
        return page

    def until(self, page, js, secs=20):
        end = time.time() + secs
        while not page.evaluate(js):
            self.assertLess(time.time(), end, "waited too long for: " + js)
            page.wait_for_timeout(60)

    def clean(self):
        # The map cancels tiles it no longer needs, and now and then the browser words that as "Failed to fetch". A request that
        # failed for any other reason is in the list under its own name, from open().
        self.assertEqual(([b for b in self.bad if b != "map: Failed to fetch"], self.away), ([], []))

    def test_search_route_drive(self):
        p = self.open()
        self.assertGreater(p.evaluate("gpsMap.queryRenderedFeatures({layers:['major']}).length"), 20)
        p.fill("#q", "golden gate pa")
        p.wait_for_selector("#results button")
        p.keyboard.press("Enter")
        p.wait_for_selector("#options button")
        self.assertIn("Golden Gate Park", p.inner_text("#trip"))
        p.click("[data-do=avoid]")
        p.wait_for_selector("[data-do=avoid][aria-checked=true]")
        p.click("[data-do=demo]")
        p.click("#faster")
        self.until(p, "+document.querySelector('#mph').textContent > 5")
        first = p.inner_text("#rest")
        self.until(p, "document.querySelector('#rest').textContent !== %r" % first)
        p.click("#end")
        self.assertTrue(p.is_visible("#trip"))
        self.assertEqual(p.inner_text("#private"), "Nothing left this computer")
        self.clean()

    def test_drive_to_the_end(self):
        """The pretend car finishes a whole trip and every step comes up in order."""
        p = self.open()
        out = p.evaluate("""async () => {
          const { Track, Car } = await import('./drive.js');
          const r = await (await fetch('api/route', { method: 'POST', headers: { 'X-Spark': '1' }, body: JSON.stringify({ city: 'seattle', points: [{ lat: 47.6094, lon: -122.3417 }, { lat: 47.6456, lon: -122.3344 }] }) })).json();
          const t = new Track(r.routes[0]), car = new Car(t), seen = []; let n = 0;
          while (!t.status().arrived && n++ < 20000) { car.tick(.1); const s = r.routes[0].steps.indexOf(t.status().step); if (seen[seen.length - 1] !== s) seen.push(s); }
          const u = new Track(r.routes[0]); const on = u.fix(u.point(300).at); let lost = 0; while (u.fix([-122.3, 47.7]) && lost < 9) lost++;
          return { arrived: t.status().arrived, seconds: n / 10, plan: r.routes[0].duration_s, seen, steps: r.routes[0].steps.length, on, at: u.at, lost };
        }""")
        self.assertTrue(out["arrived"])
        self.assertEqual(out["seen"], list(range(1, out["steps"])))
        self.assertLess(out["seconds"], out["plan"] * 1.6)
        self.assertTrue(out["on"])
        self.assertAlmostEqual(out["at"], 300, delta=3)
        self.assertEqual(out["lost"], 2, "off the route after the third stray fix")
        self.clean()

    def test_phone_and_other_city(self):
        p = self.open(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        p.click("#cities [data-key=seattle]")
        p.click("#chips button >> nth=0")
        p.wait_for_selector("#options button")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        p.click("[data-do=save]")
        p.click("[data-do=close]")
        self.assertIn("Space Needle", p.inner_text("#chips button >> nth=0"))
        p.click("#private")
        self.assertEqual(p.inner_text("#outside"), "0")
        self.clean()

    def trip(self, **kw):
        p = self.open(**kw)
        p.click("#chips button >> nth=1")
        p.wait_for_selector("#options button")
        return p

    def test_camera_never_snaps(self):
        """Corners, a road that wobbles across due north (359 to 1 degrees), a U-turn and a real trip: nothing may jump between two frames."""
        p = self.open()
        out = p.evaluate("""async () => {
          const { Track, Glide, swing, meters, heading } = await import('./drive.js');
          const made = legs => { const c = [[-122.4, 37.78]]; for (const [deg, m] of legs) { const [x, y] = c[c.length - 1], r = deg * Math.PI / 180; c.push([x + Math.sin(r) * m / 111195 / Math.cos(y * Math.PI / 180), y + Math.cos(r) * m / 111195]); }
            return { coords: c, steps: [{ at_m: 0, turn: 'straight' }, { at_m: legs.reduce((n, l) => n + l[1], 0), turn: 'arrive' }], duration_s: 60, limits: [[0, 25]] }; };
          const real = (await (await fetch('api/route', { method: 'POST', headers: { 'X-Spark': '1' }, body: JSON.stringify({ city: 'san-francisco', points: [{ lat: 37.7952, lon: -122.3934 }, { lat: 37.7694, lon: -122.4835 }] }) })).json()).routes[0];
          const roads = { corner: made([[0, 200], [90, 200], [0, 200]]), north: made(Array.from({ length: 40 }, (_, i) => [i % 2 ? 359 : 1, 15])), back: made([[10, 200], [190, 200]]), real };
          const run = (route, times) => {
            const t = new Track(route), g = new Glide(t, times), far = { map: 0, arrow: 0, path: 0, off: 0, frames: 0 }; let a = g.pose(), way = null;
            while (!a.done && far.frames++ < 200000) {
              const b = g.advance(1 / 60), d = (k, v) => far[k] = Math.max(far[k], Math.abs(v));
              d('map', swing(a.bearing, b.bearing)); d('arrow', swing(a.heading, b.heading)); d('off', meters(b.at, t.place(b.m)));
              if (meters(a.at, b.at) > .02) { const h = heading(a.at, b.at); if (way !== null) d('path', swing(way, h)); way = h; } else way = null;
              a = b;
            }
            return { ...far, done: a.done, end: meters(a.at, route.coords[route.coords.length - 1]) };
          };
          const res = {}; for (const k in roads) for (const times of [1, 10]) res[k + times] = run(roads[k], times);
          const t = new Track(roads.corner); res.raw = Math.abs(swing(heading(t.place(199), t.place(199.9)), heading(t.place(200.1), t.place(201))));
          return { res, swing: [swing(359, 1), swing(1, 359), swing(-725, 5), swing(90, 90)] };
        }""")
        self.assertEqual(out["swing"], [2, -2, 10, 0])
        res = out["res"]
        self.assertAlmostEqual(res.pop("raw"), 90, delta=.5, msg="the raw line does snap, so this test can fail")
        for name, r in res.items():
            with self.subTest(name):
                self.assertTrue(r["done"])
                self.assertLess(r["end"], .5)
                # turning all the way round is eased at 3.54 degrees a frame at most: 180 * 3.2 / e / 60, from the spring in drive.js
                self.assertLess(r["map"], 3.54 if name.endswith("10") or name == "back1" else 1.5)
                if not name.startswith("back"):          # a car that turns round on the spot really does reverse its path
                    self.assertLess(r["path"], 12 if name.endswith("10") else 3)
                    self.assertLess(r["arrow"], 8 if name.endswith("10") else 2)
                    self.assertLess(r["off"], 9 if name.endswith("10") else 4)
        self.assertLess(res["north1"]["map"], .1, "crossing north is nothing special")
        self.clean()

    def test_same_time_same_picture(self):
        """How the browser spaces its frames must not matter."""
        p = self.open()
        out = p.evaluate("""async () => {
          const { Track, Glide } = await import('./drive.js');
          const r = (await (await fetch('api/route', { method: 'POST', headers: { 'X-Spark': '1' }, body: JSON.stringify({ city: 'seattle', points: [{ lat: 47.6094, lon: -122.3417 }, { lat: 47.6456, lon: -122.3344 }] }) })).json()).routes[0];
          const key = p => [...p.at.map(x => x.toFixed(9)), p.m.toFixed(5), p.mph.toFixed(5), p.heading.toFixed(5), p.bearing.toFixed(5)].join(), all = [];
          for (const times of [1, 10]) {
            const by = dts => { const g = new Glide(new Track(r), times); let t = 0, i = 0; while (t < 20) { const d = Math.min(20 - t, dts[i++ % dts.length]); g.advance(d); t += d; } return key(g.to(20)); };
            const g = new Glide(new Track(r), times), once = key(g.seek(20)); g.seek(31); const back = key(g.seek(20));
            const h = new Glide(new Track(r), 4); h.speed(times); h.advance(3); h.speed(1); h.speed(times); const fresh = key(h.seek(20));
            all.push(new Set([once, back, fresh, by([1 / 60]), by([1 / 144]), by([.004, .031, .1, .017])]).size);
          }
          return all;
        }""")
        self.assertEqual(out, [1, 1])
        self.clean()

    def test_hold_the_demo_at_a_time(self):
        p = self.trip()
        self.assertIsNone(p.evaluate("__sparkGpsSetTime(3)"), "no demo is running yet")
        p.click("[data-do=demo]")
        see = "(() => { const c = gpsMap.getCenter(); return [c.lng, c.lat, gpsMap.getBearing(), gpsMap.getZoom(), document.querySelector('.puck').style.transform, document.querySelector('#drive').innerText.replace(/\\d+:\\d+ [AP]M/, '')]; })()"
        a = p.evaluate("__sparkGpsSetTime(22.75)")
        first = p.evaluate(see)
        p.wait_for_timeout(400)
        self.assertEqual(p.evaluate(see), first, "it holds still")
        self.assertAlmostEqual(first[0], a["at"][0], places=6)
        self.assertAlmostEqual(first[1], a["at"][1], places=6)
        self.assertAlmostEqual((first[2] - a["bearing"] + 180) % 360 - 180, 0, places=3)
        self.assertNotEqual(p.evaluate("__sparkGpsSetTime(24)"), a)
        self.assertEqual(p.evaluate("__sparkGpsSetTime(22.75)"), a)
        self.assertEqual(p.evaluate(see), first)
        for bad in ("NaN", "-1", "'5'", "undefined"):
            self.assertTrue(p.evaluate("(() => { try { __sparkGpsSetTime(%s); return false; } catch { return true; } })()" % bad), bad)
        p.evaluate("__sparkGpsSetTime(null)")
        self.until(p, "gpsMap.getCenter().lng !== %r" % first[0])
        end = p.evaluate("__sparkGpsSetTime(1e9)")
        self.assertEqual((end["done"], end["mph"], p.inner_text("#turndist")), (True, 0, "Arrived"))
        p.click("#end")
        self.assertIsNone(p.evaluate("__sparkGpsSetTime(1)"))
        self.clean()

    def serve(self, learner, is_demo=False):
        """A server of its own, so what one test learns doesn't reach the others."""
        srv = web.start(server.build({}, learner, is_demo), argparse.Namespace(port=0, lan=False, host_name=[]), ROOT / "data")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(learner.close)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = "http://localhost:%d" % srv.server_address[1]

    def test_the_recorder(self):
        """Steady driving, a red light, a coffee stop, a GPS jump, and two kinds of road."""
        p = self.open()
        out = p.evaluate("""async () => {
          const { Track, Recorder } = await import('./drive.js');
          const c = Array.from({ length: 201 }, (_, i) => [-122.4, 37.7 + i * .0001]);            // about 2.2 km, straight north
          const t = new Track({ coords: c, steps: [], duration_s: 200, roads: [[0, 'Main road', 100], [100, 'Highway', 50]] });
          const half = t.along[100], run = marks => { const r = new Recorder(t); marks.forEach(([m, s]) => r.fix(m, s)); return Object.fromEntries(r.take().map(([k, ...v]) => [k, v])); };
          const steady = []; for (let i = 0; i <= 100; i++) steady.push([t.total * i / 100, 2 * 150 * i / 100]);
          return { half, steady: run(steady), light: run([[0, 0], [100, 10], [103, 40], [101, 60], [120, 72], [200, 80]]), coffee: run([[0, 0], [100, 10], [110, 900], [120, 1500], [200, 1510]]),
            jump: run([[0, 0], [100, 10], [1100, 11], [1200, 20]]), one: run([[50, 5]]), back: run([[500, 0], [400, 10], [600, 20]]) };
        }""")
        half, near = out["half"], lambda got, want: [self.assertAlmostEqual(g, w, delta=max(.2, abs(w) * .02)) for g, w in zip(got, want)]
        near(out["steady"]["Main road"], [half, 100, 150])           # 300 s at one speed: 150 on each half
        near(out["steady"]["Highway"], [half, 50, 150])
        near(out["light"]["Main road"], [200, 100 * 200 / half, 80])
        near(out["coffee"]["Main road"], [180, 100 * 180 / half, 20])
        self.assertAlmostEqual(out["jump"]["Main road"][0], 100 + half - 1100, delta=.2)          # the kilometer it jumped over is left out
        self.assertAlmostEqual(out["jump"]["Highway"][0], 1200 - half, delta=.2)
        self.assertEqual(out["one"], {})
        near(out["back"]["Main road"], [100, 100 * 100 / half, 20])
        self.clean()

    def drive(self, p, slower=1.5):
        """A real drive as the page sees it: location fixes along the chosen route, one every ten seconds."""
        p.click("#locate")
        p.click("#chips button >> nth=1")
        p.wait_for_selector("#options button")
        p.click("[data-do=start]")
        self.until(p, "!!window.fixed")
        return p.evaluate("""async slower => {
          const { Track } = await import('./drive.js');
          const ask = { city: 'san-francisco', points: [{ lat: 37.7952, lon: -122.3934 }, { lat: 37.8023, lon: -122.4058 }] };       // the same trip as on the page
          const r = (await (await fetch('api/route', { method: 'POST', headers: { 'X-Spark': '1' }, body: JSON.stringify(ask) })).json()).routes[0], t = new Track(r), plan = r.map_s ?? r.duration_s, n = Math.ceil(plan * slower / 10); let now = Date.now();
          for (let i = 0; i <= n; i++) { const at = t.place(t.total * i / n); window.fixed({ coords: { longitude: at[0], latitude: at[1], accuracy: 5, speed: 10, heading: 0 }, timestamp: now + i * 10000 }); }
          return { plan, total: t.total };
        }""", slower)

    def learner_page(self, learner):
        self.serve(learner)
        p = self.open(permissions=["geolocation"], geolocation={"latitude": 37.7952, "longitude": -122.3934})
        p.evaluate("() => { navigator.geolocation.watchPosition = fn => { window.fixed = fn; return 1; }; }")
        return p

    def test_a_real_drive_teaches_it(self):
        learner = Learner()
        p = self.learner_page(learner)
        p.click("#private")
        p.get_by_text("Off. No drive is written down.").wait_for()
        p.click("#learn")
        p.get_by_text("Nothing learned yet").wait_for()
        p.click("#aboutx")
        out = self.drive(p)
        self.assertEqual(p.inner_text("#mins"), "You made it")
        self.until(p, "fetch('api/learn').then(r => r.json()).then(d => d.rows.length > 0)")
        state = learner.state("builtin")
        self.assertAlmostEqual(state["meters"], out["total"], delta=out["total"] * .03)
        for r in state["rows"]:
            self.assertAlmostEqual(r["longer"], .5, delta=.12)
        p.click("#end")
        p.wait_for_timeout(200)
        self.assertEqual(learner.state("builtin")["meters"], state["meters"])          # not counted twice
        p.click("[data-do=avoid]")                           # any new plan now carries the learned times
        p.get_by_text("Times fit how you drive").wait_for()
        p.click("[data-do=close]")
        p.click("#private")
        p.wait_for_selector("#pace tbody tr")
        self.assertIn("longer", p.inner_text("#pace"))
        p.click("#clearlearn")
        p.get_by_text("Nothing learned yet").wait_for()
        self.assertEqual(learner.state("builtin")["rows"], [])
        self.clean()

    def test_a_drive_while_it_is_off_tells_nobody(self):
        learner = Learner()
        p, told = self.learner_page(learner), []
        p.on("request", lambda r: told.append(r.url) if "drove" in r.url else None)
        self.drive(p)
        p.click("#end")
        p.wait_for_timeout(300)
        self.assertEqual((told, learner.db), ([], None))
        self.clean()

    def test_the_demo_drive_doesnt_count_and_made_up_trips_say_so(self):
        learner = demo()
        self.serve(learner, True)
        p = self.trip(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        self.assertRegex(p.inner_text("#trip .fit"), r"^Times fit made-up trips\. The map alone says \d+ min\.$")
        before = learner.state("builtin")
        p.click("[data-do=demo]")
        p.evaluate("__sparkGpsSetTime(1e9)")
        p.click("#end")
        p.click("[data-do=close]")
        p.click("#private")
        p.wait_for_selector("#pace tbody tr")
        self.assertEqual((p.locator("#pace tbody tr").count(), learner.state("builtin")), (15, before))
        self.assertIn("These trips are made up", p.inner_text("#learnsays"))
        self.assertLessEqual(p.evaluate("document.querySelector('#about').scrollWidth - document.querySelector('#about').clientWidth"), 0)
        p.click("#learn")
        p.get_by_text("Not used while it is off").wait_for()
        self.clean()

    def test_map_credit_is_never_covered(self):
        shown = """(() => { const a = document.querySelector('.maplibregl-ctrl-attrib a'), r = a.getBoundingClientRect();
          const hit = [.05, .5, .95].every(f => a.contains(document.elementFromPoint(r.left + r.width * f, r.top + r.height / 2)));
          return a.textContent.includes('OpenStreetMap contributors') && a.href === 'https://www.openstreetmap.org/copyright' && r.width > 80 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight && hit; })()"""
        for size in ({"width": 1280, "height": 800}, {"width": 390, "height": 844}, {"width": 375, "height": 667}):
            with self.subTest(size):
                p = self.open(viewport=size)
                self.assertTrue(p.evaluate(shown), "looking around")
                p.click("#chips button >> nth=1")
                p.wait_for_selector("#options button")
                self.assertTrue(p.evaluate(shown), "choosing a route")
                p.click("[data-do=demo]")
                self.assertTrue(p.evaluate(shown), "driving")
                self.clean()


if __name__ == "__main__":
    unittest.main()
