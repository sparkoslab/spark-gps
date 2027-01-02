# Spark GPS

[![License: free for personal use](https://img.shields.io/badge/license-PolyForm_Noncommercial_1.0.0-blue)](LICENSE) [![Commercial use: paid license](https://img.shields.io/badge/commercial_use-paid_license-orange)](COMMERCIAL_LICENSE.md)

Maps, search and turn-by-turn directions from your own computer. Nobody learns where you are or where you're going, because nothing is looked up online.

**[Try it in your browser](https://sparkoslab.github.io/demo/gps/)**, nothing to install: search San Francisco or Seattle, compare routes and ride along with a pretend car.

![A trip across San Francisco](docs/desktop.jpg)

## Try it in three commands

Two demo cities are included, San Francisco and Seattle. Both work with the internet unplugged: map, search and directions, with no requests to anyone else.

```bash
git clone https://github.com/sparkoslab/spark-gps
cd spark-gps
python3 server.py
```

Open <http://localhost:8332>, pick a place and press **Demo drive**. Python 3.9 or newer and git are all it needs. If that port is taken, add `--port 18332`.

> **Tried:** the demo, on a Mac (Python 3.9) and in a bare Linux container (Python 3.14), clicked through in Chromium and in WebKit, the engine Safari uses. The browser demo was clicked through in those two and in Firefox, at phone and desktop size. **Not proven yet:** driving with it on a real road, a real phone, Windows.

![Driving](docs/drive-desktop.jpg)

## What it does

- A dark 3D map that stays sharp at every zoom
- Search for places, streets and street corners
- Up to three routes, with miles, minutes and every turn
- A driving view with the next turn, your speed and the speed limit where the map knows it
- New directions when you leave the route
- A demo drive that glides through corners, at whatever rate your screen draws
- A counter that shows how many requests went to the outside. It should say 0.
- Times that fit how you drive, if you switch that on
- Voice, off until you turn it on, and only with voices that are stored on your device

Your saved places stay in your browser. The server keeps no history, unless you switch on what comes next.

## Times that fit you

The map knows the speed limit. It doesn't know your morning commute. Click **Nothing left this computer** and switch on **Learn my pace**, and Spark GPS compares how long your real drives take with what the map said. Later times, and which route counts as fastest, follow from that. It is off until you switch it on.

To see it with four weeks of made-up drives, which stay in memory and leave your own history alone:

```bash
python3 server.py --demo
```

![What it learned from made-up drives](docs/pace.jpg)

**What it writes down:** one line for each kind of road (highway, main road, side street) at each time of day (weekday morning, midday and evening, weekend day, night), with miles, the map's time and your time added up. **No places, no dates and no list of trips.** The file is `~/.spark-os/gps_history.db`, on the computer that runs Spark GPS, readable only by your user account. It is made when you switch this on. **Clear what it learned** empties it and overwrites what was there.

How it counts:

- Only real drives with **Start** count, not the demo drive. A stop of more than three minutes is left out, a red light isn't.
- One short trip changes little. After about ten minutes on a kind of road at a time of day, your own driving counts as much as the guess.
- Old driving fades: ten newer hours on the same line cut its weight in half.
- With Valhalla or OSRM it learns one pace for all roads, because their answers don't say which part is which kind.
- Everybody who uses this server shares one pace. The time of day is the server's clock.
- It is an average, not traffic. It can't know about today's accident.

## Your own area

The built-in router handles a city. For a state or a country, point the app at your own [Valhalla](https://github.com/valhalla/valhalla) or [OSRM](https://github.com/Project-OSRM/osrm-backend), and at [Photon](https://github.com/komoot/photon) for house numbers. [docs/YOUR_REGION.md](docs/YOUR_REGION.md) has the steps.

To add a city, put its two files in `maps/` and check them. This reads the files, tries one trip and tells you what's wrong, if anything:

```bash
python3 scripts/pack_status.py
```

## Filming the demo drive

While a demo drive is on, `__sparkGpsSetTime(12.5)` in the browser console holds it at exactly 12.5 seconds and returns where everything is. The same time, speed and route always give the same position and camera, so you can record it frame by frame. Wait for `gpsMap.loaded()` before each picture. `__sparkGpsSetTime(null)` lets it run again.

## What it can't do

- It knows nothing about traffic, closed roads or red lights, so real trips take longer than it says, until it has learned your pace.
- Learning has been tested with simulated location fixes, not on the road.
- The demo cities find landmarks, streets and corners, not house numbers. That needs Photon.
- We compared eight demo trips with a public OSRM server. Seven matched within about 5% in miles and 11% in minutes. One was 8.1 miles where OSRM found 6.5.
- Browsers only share your location with `localhost` or an `https` address. To drive with it on a phone, put it behind your own https address.
- The driving view has not been road-tested, only run with a pretend car. The smooth camera is for the demo drive; with real GPS the map moves once per fix. Look at the road, not at the screen.

```bash
python3 -m unittest discover tests
python3 tools/web_demo/build.py out/gps     # rebuild the browser demo
```

The browser tests also need `pip install playwright` and `playwright install chromium`; without them they are skipped. `tests/test_web_demo.py` asks the browser demo and the real server the same random trips and searches and compares every answer. It needs Node. `GPS_QUESTIONS=6000` asks that many.

## Thanks

Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, under the ODbL. Map tiles from [Protomaps](https://protomaps.com), drawn by [MapLibre](https://maplibre.org). The files in `web/vendor` and `web/fonts` keep their own terms.

## License

**Free for personal use**: your home, your home lab, learning and hobby projects, under the [PolyForm Noncommercial License 1.0.0](LICENSE). **If you use it to make money, you need a paid license**: [what counts, and how to get one](COMMERCIAL_LICENSE.md).

Everything up to commit [`217a2d7`](https://github.com/sparkoslab/spark-gps/tree/217a2d7) came out under MIT, and those copies stay MIT.
