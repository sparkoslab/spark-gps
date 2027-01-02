#!/usr/bin/env python3
"""Makes the demo's four pictures from the demo itself: the opening streets of both cities, the preview card and the icon.

  python3 tools/web_demo/build.py OUT_FOLDER
  python3 tools/web_demo/pictures.py http://localhost:8000/the/folder/      then build again (needs Pillow and Playwright)

The address must come from a web server that can send a part of a file, as GitHub Pages does.
"""
import io
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ICON = (HERE.parents[1] / "web/icon.svg").read_text().replace('rx="15" ', "")
CARD = """() => {
  for (const s of ['.demobar', '#drive', '#tools', '#private', '.maplibregl-ctrl-bottom-right']) document.querySelectorAll(s).forEach(e => e.style.display = 'none');
  const say = (text, css) => { const q = document.createElement('div'); q.textContent = text; q.style.cssText = css; return q; }, e = say('', 'position:fixed;z-index:9;inset:0 auto 0 0;width:640px;padding:0 90px 0 56px;display:flex;flex-direction:column;justify-content:center;gap:22px;background:linear-gradient(90deg,#000 62%,transparent)');
  e.append(say('Maps and directions in your browser', 'font-size:56px;font-weight:700;line-height:1.06;letter-spacing:-.035em;color:#fff'), say('No account. No tracking. Nothing to install.', 'font-size:25px;line-height:1.35;color:#b9cbd6'), say('Demo drive, pretend car.', 'font-size:22px;color:#ffd27a'));
  document.body.append(e, say('© OpenStreetMap contributors', 'position:fixed;z-index:9;right:14px;bottom:10px;font-size:15px;color:#b9cbd6'));
}"""


def main(url):
    with sync_playwright() as p:
        b = p.chromium.launch()
        still = "() => window.gpsMap && gpsMap.loaded() && !gpsMap.isMoving()"
        for key in ("san-francisco", "seattle"):
            g = b.new_context(viewport={"width": 430, "height": 964}, device_scale_factor=1.5).new_page()        # 32 of the 964 are the notice above the map
            g.goto(url + "#city=" + key)
            g.wait_for_function(still)
            g.wait_for_timeout(1500)
            g.evaluate("() => { gpsMap.getStyle().layers.filter(l => l.type === 'symbol').forEach(l => gpsMap.removeLayer(l.id)); document.querySelectorAll('body > :not(#map), .maplibregl-marker, .maplibregl-control-container').forEach(e => e.style.display = 'none'); }")
            g.wait_for_timeout(1000)
            Image.open(io.BytesIO(g.screenshot(clip={"x": 0, "y": 32, "width": 430, "height": 932}))).convert("RGB").save(HERE / ("open-%s.webp" % key), quality=38, method=6)
        g = b.new_context(viewport={"width": 1200, "height": 630}).new_page()
        g.goto(url + "#city=san-francisco&to=37.8023,-122.4058&name=Coit+Tower&drive=0")
        g.wait_for_function("() => window.__sparkGpsSetTime && __sparkGpsSetTime(38)")
        g.evaluate("() => { document.querySelector('#map').style.top = 0; gpsMap.resize(); gpsMap.jumpTo({ padding: { top: 200, bottom: 0, left: 520, right: 0 } }); }")
        g.wait_for_function("() => gpsMap.loaded()")
        g.evaluate(CARD)
        g.wait_for_timeout(1200)
        Image.open(io.BytesIO(g.screenshot())).convert("RGB").save(HERE / "card.jpg", quality=86, optimize=True, progressive=True)
        g = b.new_context(viewport={"width": 180, "height": 180}).new_page()
        g.set_content("<style>body{margin:0;background:#000}svg{width:180px;height:180px;display:block}</style>" + ICON)
        Image.open(io.BytesIO(g.screenshot())).convert("RGB").save(HERE / "icon-180.png", optimize=True)
        b.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
