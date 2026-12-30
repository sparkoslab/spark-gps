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
        self.assertEqual((self.bad, self.away), ([], []))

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


if __name__ == "__main__":
    unittest.main()
