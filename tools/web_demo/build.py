#!/usr/bin/env python3
"""Builds the demo that runs in a browser with no server: https://sparkoslab.github.io/demo/gps/

  python3 tools/web_demo/build.py OUT_FOLDER

It is never edited by hand. The page is this repo's own web/ folder with the changes listed in PATCH below, its cities are the files in maps/,
and engine.js stands in for the server. If the app changes so much that a patch no longer fits, the build stops and says so.
The four pictures beside this file come from pictures.py. Run that too if the map or its look changes.
"""
import base64
import gzip
import hashlib
import html
import json
import math
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WEB, MAPS = ROOT / "web", ROOT / "maps"
sys.path.insert(0, str(ROOT))
import server  # noqa: E402
from spark_gps import eta_learn  # noqa: E402

REPO, SITE, URL = "https://github.com/sparkoslab/spark-gps", "https://sparkoslab.github.io/", "https://sparkoslab.github.io/demo/gps/"
SAY = "Demo drive, pretend car. Not for real driving."
TITLE = "Offline Maps and Directions Demo: No Account, No Tracking"
ABOUT = "Try a private map app in your browser: search San Francisco or Seattle, compare up to three routes and ride along in 3D. Nothing to install, no account."
CITIES = ("san-francisco", "seattle")                        # only these two, so a city of your own never ends up on a website


# ---------- the map files: which piece is where, and which letters the labels need ----------
def number(b, i):
    """A protobuf number: (value, where the next thing starts)."""
    value = shift = 0
    while True:
        c = b[i]
        i, value, shift = i + 1, value | (c & 127) << shift, shift + 7
        if c < 128:
            return value, i


def fields(b):
    """Every field of a protobuf message: (number, value, all its bytes)."""
    i = 0
    while i < len(b):
        start = i
        key, i = number(b, i)
        if key & 7 == 0:
            value, i = number(b, i)
        else:
            n, i = number(b, i) if key & 7 == 2 else ({1: 8, 5: 4}[key & 7], i)
            value, i = b[i:i + n], i + n
        yield key >> 3, value, b[start:i]


def contents(b):
    """The table of contents of a .pmtiles file that has it in one piece, as these two do: (tile number, how many tiles look the same, first byte, size)."""
    at = lambda i: int.from_bytes(b[i:i + 8], "little")
    d, i, cols = gzip.decompress(b[at(8):at(8) + at(16)]), 0, []
    n, i = number(d, i)
    for _ in range(4):
        col = []
        for _ in range(n):
            v, i = number(d, i)
            col.append(v)
        cols.append(col)
    ids, runs, sizes, places = cols
    assert at(48) == 0 and all(runs), "a bigger map file: its table of contents is in several pieces"
    tile = start = 0
    for k in range(n):
        tile, start = tile + ids[k], start + sizes[k - 1] if k and not places[k] else places[k] - 1
        yield tile, runs[k], at(56) + start, sizes[k]


def tile_number(z, x, y):
    """Where a tile stands in the file: along a Hilbert curve, as the PMTiles format says."""
    n, s = ((1 << 2 * z) - 1) // 3, 1 << z
    while s > 1:
        s //= 2
        rx, ry = int(x & s > 0), int(y & s > 0)
        n += s * s * (3 * rx ^ ry)
        if not ry:
            if rx:
                x, y = s - 1 - (x & s - 1), s - 1 - (y & s - 1)
            x, y = y, x
    return n


def opening(b, view):
    """The pieces of the map a phone shows first, so it can ask for them before the program that draws them has arrived."""
    lat, lon, zoom = view[0], view[1], view[2] - .7
    z = int(zoom)
    world, part = 2 ** z, 512 * 2 ** (zoom - z)
    x, y = (lon + 180) / 360 * world, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * world
    span = lambda at, px: range(int(at - px / part), int(at + px / part) + 1)
    want = [tile_number(z, i, j) for i in span(x, 195) for j in span(y, 410)]
    return sorted({(start, size) for tile, run, start, size in contents(b) if any(tile <= w < tile + run for w in want)})


def letters(b):
    """Every character in a name on this map, in small and in capital letters."""
    out = set()
    for _, _, start, n in contents(b):
        for f, layer, _ in fields(gzip.decompress(b[start:start + n])):
            if f != 3:
                continue
            parts = list(fields(layer))
            keys, values = [v.decode() for n, v, _ in parts if n == 3], [v for n, v, _ in parts if n == 4]
            for n, v, _ in parts:
                if n == 2:
                    tags = next((t for m, t, _ in fields(v) if m == 2), b"")
                    i = 0
                    while i < len(tags):
                        k, i = number(tags, i)
                        x, i = number(tags, i)
                        if keys[k] in ("name", "name:en"):
                            out.update(s.decode() for m, s, _ in fields(values[x]) if m == 1)
    text = "".join(out)
    return {ord(c) for c in text + text.upper() + text.lower()}


def thinner(b, keep):
    """A font file with only the letters the two maps use."""
    size, whole = lambda n: bytes([n & 127 | 128]) + size(n >> 7) if n > 127 else bytes([n]), b""
    for f, stack, _ in fields(b):
        assert f == 1
        body = b"".join(raw for n, v, raw in fields(stack) if n != 3 or next(x for m, x, _ in fields(v) if m == 1) in keep)
        whole += b"\x0a" + size(len(body)) + body
    return whole


def known():
    """What the made-up drives of --demo taught it, in the order its database gives the lines."""
    learner = eta_learn.demo()
    return {"on": True, "meters": learner.setting("meters"), "rows": [list(r) for r in learner.rows("builtin")]}


def facts(files):
    info = server.Gps({}, eta_learn.demo(), True).info(None)
    info["cities"] = [c for c in info["cities"] if c["key"] in CITIES]
    assert [c["key"] for c in info["cities"]] == list(CITIES)
    out = {}
    for c in info["cities"]:
        b, streets = files[c["key"]]
        end = int.from_bytes(b[24:32], "little") + int.from_bytes(b[32:40], "little")
        assert end == int.from_bytes(b[56:64], "little") < 16384, "the map file has changed: its first piece is not the table of contents"
        out[c["key"]] = {"name": c["name"], "size": len(b), "v": hashlib.sha256(b).hexdigest()[:8], "head": base64.b64encode(b[:end]).decode(), "streets": hashlib.sha256(streets).hexdigest()[:8], "first": opening(b, c["view"]), "mb": round(len(gzip.compress(streets, 6)) / 1e6, 1)}
    # first.js is the small script that starts before everything else
    first = "const FIRST = %s;\n" % json.dumps({k: {"url": "maps/%s.pmtiles?v=%s" % (k, m["v"]), "pieces": m.pop("first")} for k, m in out.items()}, separators=(",", ":"))
    return first, {"INFO": info, "MAPS": out, "KNOWN": known()}


# ---------- what is different from the app ----------
PATCH = {   # file -> (old text, new text, how many times) or (first words, last words, new text): everything from the first up to the last
    "app.js": [
        ("const $ = s =>", "const $ = s =>", 1),
        ("async function api(path, body) {", "function toast(t)", "const api = (path, body) => DEMO.ask(path, body);\n"),
        ("const saved = () =>", "const phone = ()", "let kept = []; const saved = () => [...kept];      // only until the next refresh\n"),
        ("localStorage.setItem('places', JSON.stringify(l.slice(0, 50)));", "kept = l.slice(0, 50);", 1), ("'Saved in this browser'", "'Saved until you refresh'", 1), ("localStorage.removeItem('places');", "kept = [];", 1),
        ("new pmtiles.Protocol().tile", "DEMO.protocol()", 1), ("console.error('map: ' + (e.error && e.error.message))", "{ console.warn('map: ' + (e.error && e.error.message)); DEMO.trouble(); }", 1), ("  chips();\n}\nfunction whenReady", "  chips(); DEMO.idle(c.key);\n}\nfunction whenReady", 1),
        ("container: 'map', style: mapStyle(c.tiles),", "container: 'map', style: DEMO.streetsFirst(mapStyle(c.tiles)),", 1),
        ("    map.on('contextmenu',", "    DEMO.live();\n    map.on('contextmenu',", 1), ("{ top: 60, left: 40,", "{ top: 60, left: 50,", 1),
        # no location, so no real drive: this page never asks where you are
        ("""<button data-do="demo"${S.me ? '' : ' class="primary"'}>Demo drive</button><button data-do="start"${S.me ? ' class="primary"' : ''}>Start</button>""", """<button data-do="demo" class="primary">Demo drive</button>""", 1),
        ("  if (d === 'start')", "  if (d === 'save')", ""), ("  S.rec = !demo", "  if (demo) roll();", ""), ("  else S.watch =", "}\nfunction cam(p)", ""), ("  if (demo) roll();", "  roll();", 1),
        ("function onFix(g)", "function hud(mph)", ""), ("tellDrive(); S.rec = null; ", "", 1), ("if (S.watch !== null) navigator.geolocation.clearWatch(S.watch); S.watch = null; ", "", 1), (", watch: null,", ",", 1), (", rec: null }", " }", 1),
        ("function locate(thenStart)", "$('#tilt').onclick", ""), ("if (!S.from) return toast('Tap the arrow to use your location first.');", "", 1), ("Track, Glide, Recorder,", "Track, Glide,", 1),
        # somebody who asked their device for less motion gets a flat map that doesn't turn
        ("bearing: p.bearing ?? p.heading, pitch: 60,", "...(calm.matches ? { bearing: 0, pitch: 0 } : { bearing: p.bearing ?? p.heading, pitch: 60 }),", 1),
        # your place is in the address, and the keyboard keeps its place too
        ("if (b) openCity(d.cities.find(c => c.key === b.dataset.key)); };\n  openCity(d.cities[0]);", "if (b) { openCity(d.cities.find(c => c.key === b.dataset.key)); note(true); } };\n  show().catch(DEMO.noMap);", 1),
        ("async function go(place) {\n", "async function go(place) {\n  const first = !S.to;\n", 1), (".addTo(map); await plan();\n", ".addTo(map); await plan(); note(first); focusOn(S.to ? '#options button' : '#chips button');\n", 1),
        ("card(); draw(); return; }\n  const d =", "card(); draw(); note(); focusOn(`[data-pick=\"${S.pick}\"]`); return; }\n  const d =", 1), ("if (d === 'close') clearTrip();", "if (d === 'close') leave();", 1),
        ("S.avoid = !S.avoid; plan(); }", "S.avoid = !S.avoid; plan().then(() => { note(); focusOn('[data-do=avoid]'); }); }", 1), ("if (d === 'demo') drive(true);", "if (d === 'demo') { drive(true); note(true); focusOn('#end'); }", 1),
        ("$('#trip').hidden = true; $('#browse').hidden = false; if (flag) flag.remove(); if (map) draw(); }", "$('#trip').hidden = true; $('#browse').hidden = false; if (flag) flag.remove(); if (map) draw(); focusOn('#chips button'); }", 1),
        ("if (S.routes.length) { card(); fit(); }", "if (S.routes.length) { card(); fit(); focusOn('[data-do=demo]'); }", 1), ("$('#end').onclick = endDrive;", "$('#end').onclick = leave;", 1), ("toast(i >= 0 ? 'Removed' : 'Saved until you refresh'); card();", "toast(i >= 0 ? 'Removed' : 'Saved until you refresh'); card(); focusOn('[data-do=save]');", 1),
        # the counter: what came from this site, and whether anything went anywhere else
        ("const hosts = {}; const count = e => { try { const u = new URL(e.name); if (u.protocol.startsWith('http')) hosts[u.host] = (hosts[u.host] || 0) + 1; }", "const hosts = {}; let bytes = 0; const count = e => { try { const u = new URL(e.name); if (u.protocol.startsWith('http')) { hosts[u.host] = (hosts[u.host] || 0) + 1; bytes += e.transferSize || 0; } }", 1),
        ("`${hosts[location.host] || 0} requests went to ${location.host}.`", "`${hosts[location.host] || 0} requests went to this site, ${location.host}, for ${(bytes / 1e6).toFixed(1)} MB.`", 1),
        ("out ? out + ' requests left this computer' : 'Nothing left this computer'", "out + ' requests to other sites'", 1),
        ("'These trips are made up and only in memory. '", "'These trips are made up. Your demo drives are not added. '", 1), ("It adds up how long you take on each kind of road, by time of day. It never writes down where or when you drove, and it stays on the computer Spark GPS runs on.", "In the installed app it adds up how long your real drives take on each kind of road, by time of day, and keeps that on your own computer, without where or when you drove.", 1),
        ("Off. No drive is written down. Switched on, it learns how long you take on each kind of road, so the times fit you.", "Off. The times come from the map alone.", 1), ("Nothing learned yet. Real drives count, demo drives don’t.", "Nothing learned. Refresh the page to get the made-up trips back.", 1),
        ("}).catch(e => toast(/WebGL/i.test(e.message)", "\n", "}).catch(DEMO.noMap);")],
    "index.html": [
        ("<head>\n", "</head>", "HEAD"), ("<body>\n", '<body>\n<h1 class="sr">Offline maps and directions demo</h1>\n<div class="demobar" role="note">%s</div>\nNOSCRIPT' % SAY, 1),
        ('<div id="map" aria-label="Map"></div>\n', '<div id="map" aria-label="Map"></div>\n<a class="credit" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>\n', 1),
        ('<button id="locate"', "\n", '<button id="what" class="round glass float" aria-label="About this demo">About</button>'),
        ("<span>Nothing left this computer</span>", "<span>0 requests to other sites</span>", 1), ("<span>requests to other servers</span>", "<span>requests to other sites</span>", 1),
        ("The map, fonts, search and directions all came from the server you started. The browser is told to block anything else.", "That is the app, the fonts, the streets and the map pieces you looked at. Search and directions are worked out in your browser and sent to nobody. The site’s host, GitHub, can see which files and map pieces you load, as on any web page. The browser is told to block every other address.", 1),
        ("Places you save stay in this browser.", "Places you save are gone after a refresh. The trip on the screen is in this page’s address, so you can share it.", 1),
        ("Demo times leave out traffic.</p>", 'Demo times leave out traffic. <a href="maps/LICENSE.txt">Map license</a></p>', 1),
        ('<div id="toast" role="status"></div>\n', "ABOUTDIALOG" + '<div id="toast" role="status"></div>\n', 1), ('<script src="vendor/pmtiles.js"></script>\n<script type="module" src="app.js"></script>\n', "", 1)],
}
DIALOG = f"""<dialog id="demo" class="glass float" aria-labelledby="demoh">
  <div class="row"><h2 class="grow" id="demoh">About this demo</h2><button id="demox" class="round" aria-label="Close"><svg class="i" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
  <h3>What you are looking at</h3><p>Spark GPS, a free map app, with its two demo cities. Pick a place, choose a route and press Demo drive: a pretend car follows the streets and the speed limits. Nobody asks for your location.</p>
  <h3>What it can't do</h3><p>It knows nothing about traffic, closed roads or red lights, and it finds streets and landmarks, not house numbers. It was never tested on a real road. Don't drive with it.</p>
  <h3>Use it without the internet</h3><p>This page loads map pieces as you look around. The installed app has the whole map on your own computer and works with the internet unplugged. It needs Python 3.9 or newer. If you like it, a star on GitHub helps other people find it.</p>
  <a class="btn primary" href="{REPO}#try-it-in-three-commands" target="_blank" rel="noopener">How to install it</a>
  <p class="fine">Map data © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>, under the <a href="maps/LICENSE.txt">Open Database License</a>. <a href="/">Spark OS Lab</a> · <a href="LICENSE.txt">Free for personal use</a> · <a href="/licensing/">Commercial license</a> · <a href="vendor/LICENSES.txt">Parts by others</a></p>
</dialog>
<section id="nomap" class="glass float" role="alert" hidden><h2>No map here</h2><p></p><a class="btn primary" href="{REPO}" target="_blank" rel="noopener">See pictures of the app</a></section>
"""
NOSCRIPT = '<noscript><p style="padding:48px 20px">The demo needs JavaScript. <a href="%s">The app\'s page on GitHub</a> has pictures of it.</p></noscript>\n' % REPO
ODBL = """The map (.pmtiles) and the streets and places (.json) in this folder are made from OpenStreetMap data.

(c) OpenStreetMap contributors, https://www.openstreetmap.org/copyright
Available under the Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/

Map tiles: Protomaps, https://protomaps.com, daily build of 2026-12-29, cut to San Francisco and Seattle.
Streets and places: made with tools/build_city.py in %s
""" % REPO


def patched(name):
    s = (WEB / name).read_text(encoding="utf-8")
    for a, b, c in PATCH[name]:
        if isinstance(c, int):
            assert s.count(a) == c, "%s has changed. Expected %d, found %d of: %s" % (name, c, s.count(a), a[:90])
            s = s.replace(a, b)
        else:
            i = s.find(a)
            j = s.find(b, i)
            assert s.count(a) == 1 and j > i, "%s has changed. Can't find: %s ... %s" % (name, a[:60], b[:60])
            s = s[:i] + c + s[j:]
    return s


def head(version):
    org, site = {"@type": "Organization", "@id": SITE + "#org", "name": "Spark OS Lab", "url": SITE}, {"@type": "WebSite", "@id": SITE + "#website", "name": "Spark OS Lab", "url": SITE, "publisher": {"@id": SITE + "#org"}}
    app = {"@type": "WebApplication", "@id": URL + "#app", "url": URL, "name": "Spark GPS browser demo", "description": ABOUT, "image": URL + "card.jpg", "applicationCategory": "TravelApplication", "operatingSystem": "Any",
           "browserRequirements": "Needs JavaScript and WebGL 2.", "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}, "sameAs": REPO, "publisher": {"@id": SITE + "#org"}, "isPartOf": {"@id": SITE + "#website"}}
    m = lambda kind, rows: "\n".join('<meta %s="%s" content="%s">' % (kind, k, html.escape(v)) for k, v in rows.items())
    alt = "Spark GPS in a browser: a 3D demo drive through San Francisco with the next turn and the speed limit"
    return "\n".join(["<head>", '<meta charset="utf-8">', '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">',
                      # the browser itself holds the page to its promise: nothing may come from, or go to, another address
                      '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\'; worker-src \'self\' blob:; connect-src \'self\'; style-src \'self\' \'unsafe-inline\'; img-src \'self\' data: blob:; base-uri \'none\'; form-action \'self\'">',
                      "<title>%s</title>" % TITLE, m("name", {"description": ABOUT, "theme-color": "#171203", "referrer": "no-referrer"}), '<link rel="canonical" href="%s">' % URL,
                      m("property", {"og:type": "website", "og:site_name": "Spark OS Lab", "og:url": URL, "og:title": TITLE, "og:description": ABOUT, "og:image": URL + "card.jpg", "og:image:type": "image/jpeg", "og:image:width": "1200", "og:image:height": "630", "og:image:alt": alt}),
                      m("name", {"twitter:card": "summary_large_image", "twitter:site": "@sparkoslab", "twitter:title": TITLE, "twitter:description": ABOUT, "twitter:image": URL + "card.jpg", "twitter:image:alt": alt}),
                      '<link rel="icon" href="icon.svg">', '<link rel="apple-touch-icon" href="icon-180.png">', '<link rel="stylesheet" href="style.css">',
                      '<script src="first.js" async></script>',
                      *('<link rel="modulepreload" href="%s">' % f for f in ("vendor/maplibre-gl.mjs", "drive.js", "style.js", "turns.js", "vendor/maplibre-gl-worker.mjs?v=" + version)),
                      '<script src="vendor/pmtiles.js" defer></script>', '<script type="module" src="app.js"></script>',
                      '<script type="application/ld+json">\n%s\n</script>' % json.dumps({"@context": "https://schema.org", "@graph": [org, site, app]}, ensure_ascii=False, indent=1), ""])


def build(out):
    out = Path(out)
    if out.exists():
        assert not any(out.iterdir()) or (out / "worker.js").is_file(), "%s has other files in it" % out
        shutil.rmtree(out)
    for d in ("vendor", "maps"):
        (out / d).mkdir(parents=True)
    files = {k: ((MAPS / (k + ".pmtiles")).read_bytes(), gzip.decompress((MAPS / (k + ".graph.json.gz")).read_bytes())) for k in CITIES}
    for k, (tiles_, streets) in files.items():
        (out / "maps" / (k + ".pmtiles")).write_bytes(tiles_)
        (out / "maps" / (k + ".json")).write_bytes(streets)
    (out / "maps/LICENSE.txt").write_text(ODBL, encoding="utf-8")
    keep = set().union(*(letters(b) for b, _ in files.values()))
    for f in sorted((WEB / "fonts").glob("*/*.pbf")):
        if any(int(f.stem.split("-")[0]) <= c <= int(f.stem.split("-")[1]) for c in keep):
            (out / "fonts" / f.parent.name).mkdir(parents=True, exist_ok=True)
            (out / "fonts" / f.parent.name / f.name).write_bytes(thinner(f.read_bytes(), keep))
    for f in ("fonts/OFL.txt", "vendor/maplibre-gl.mjs", "vendor/maplibre-gl-worker.mjs", "vendor/pmtiles.js", "drive.js", "style.js", "turns.js", "icon.svg"):
        shutil.copyfile(WEB / f, out / f)
    (out / "vendor/LICENSES.txt").write_text((WEB / "vendor/README.md").read_text(encoding="utf-8") + "\n" + (WEB / "vendor/MAPLIBRE_LICENSE.txt").read_text(encoding="utf-8"), encoding="utf-8")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE.txt")                                # .txt, or a browser downloads it instead of showing it
    for f in ("card.jpg", "icon-180.png", *("open-%s.webp" % k for k in CITIES)):           # made by pictures.py
        shutil.copyfile(HERE / f, out / f)

    note = "/* Made by tools/web_demo/build.py in %s. Don't edit this copy. Free for personal use: PolyForm Noncommercial 1.0.0. */\n" % REPO
    first, data = facts(files)
    (out / "first.js").write_text(note + first + (HERE / "first.js").read_text(encoding="utf-8"), encoding="utf-8")
    app = patched("app.js")
    start = app.index("const $ = s =>")
    app = app[:start] + "const DEMO_DATA = %s;\n" % json.dumps(data, ensure_ascii=False, separators=(",", ":")) + app[start:].replace("\n// ---- map ----\n", (HERE / "demo.js").read_text(encoding="utf-8") + "\n// ---- map ----\n", 1)
    assert "const DEMO = " in app, "app.js has changed: where does the map begin?"
    for word in ("localStorage", "sessionStorage", "indexedDB", "document.cookie", "sendBeacon", "XMLHttpRequest", "WebSocket", "EventSource", "getUserMedia", "geolocation", "http://", "api/drove"):
        assert word not in app, "the demo must not contain " + word
    (out / "app.js").write_text(note + app, encoding="utf-8")
    (out / "worker.js").write_text(note + (HERE / "engine.js").read_text(encoding="utf-8"), encoding="utf-8")
    (out / "style.css").write_text("".join(f.read_text(encoding="utf-8") + "\n" for f in (WEB / "vendor/maplibre-gl.css", WEB / "glass.css", WEB / "gps.css", HERE / "demo.css")), encoding="utf-8")
    version = (WEB / "vendor/maplibre-gl.mjs").read_text(encoding="utf-8").split("maplibre-gl-js/blob/v", 1)[1].split("/", 1)[0]
    (out / "index.html").write_text(patched("index.html").replace("HEAD</head>", head(version) + "</head>", 1).replace("NOSCRIPT", NOSCRIPT, 1).replace("ABOUTDIALOG", DIALOG, 1), encoding="utf-8")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    o = build(sys.argv[1])
    print("built %s: %d files, %d KB" % (o, sum(f.is_file() for f in o.rglob("*")), sum(f.stat().st_size for f in o.rglob("*") if f.is_file()) // 1024))
