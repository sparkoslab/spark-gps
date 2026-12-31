# Spark GPS

Maps, search and turn-by-turn directions from your own computer. Nobody learns where you are or where you're going, because nothing is looked up online.

![A trip across San Francisco](docs/desktop.jpg)

## Try it in three commands

Two demo cities are included, San Francisco and Seattle. Both work with the internet unplugged: map, search and directions, with no requests to anyone else.

```bash
git clone https://github.com/sparkoslab/spark-gps
cd spark-gps
python3 server.py
```

Open <http://localhost:8332>, pick a place and press **Demo drive**. Python 3.9 or newer is all it needs. If that port is taken, add `--port 18332`.

![Driving](docs/drive-desktop.jpg)

## What it does

- A dark 3D map that stays sharp at every zoom
- Search for places, streets and street corners
- Up to three routes, with miles, minutes and every turn
- A driving view with the next turn, your speed and the speed limit where the map knows it
- New directions when you leave the route
- A demo drive that glides through corners, at whatever rate your screen draws
- A counter that shows how many requests went to the outside. It should say 0.
- Voice, off until you turn it on, and only with voices that are stored on your device

Your saved places stay in your browser. The server keeps no history at all.

## Your own area

The built-in router handles a city. For a state or a country, point the app at your own [Valhalla](https://github.com/valhalla/valhalla) or [OSRM](https://github.com/Project-OSRM/osrm-backend), and at [Photon](https://github.com/komoot/photon) for house numbers. [docs/YOUR_REGION.md](docs/YOUR_REGION.md) has the steps.

To add a city, put its two files in `maps/` and check them. This reads the files, tries one trip and tells you what's wrong, if anything:

```bash
python3 scripts/pack_status.py
```

## Filming the demo drive

While a demo drive is on, `__sparkGpsSetTime(12.5)` in the browser console holds it at exactly 12.5 seconds and returns where everything is. The same time, speed and route always give the same position and camera, so you can record it frame by frame. Wait for `gpsMap.loaded()` before each picture. `__sparkGpsSetTime(null)` lets it run again.

## What it can't do

- It knows nothing about traffic, closed roads or red lights, so real trips take longer than it says.
- The demo cities find landmarks, streets and corners, not house numbers. That needs Photon.
- We compared eight demo trips with a public OSRM server. Seven matched within about 5% in miles and 11% in minutes. One was 8.1 miles where OSRM found 6.5.
- Browsers only share your location with `localhost` or an `https` address. To drive with it on a phone, put it behind your own https address.
- The driving view has not been road-tested, only run with a pretend car. The smooth camera is for the demo drive; with real GPS the map moves once per fix. Look at the road, not at the screen.

```bash
python3 -m unittest discover tests
```

The browser tests also need `pip install playwright` and `playwright install chromium`; without them they are skipped.

## Thanks

Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, under the ODbL. Map tiles from [Protomaps](https://protomaps.com), drawn by [MapLibre](https://maplibre.org). The code in this repo is MIT; the files in `web/vendor` and `web/fonts` keep their own terms.
