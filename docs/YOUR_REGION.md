# Use your own area

The repo ships two demo cities. For anywhere else you need three things: a map file, a router and (for house numbers) a search server. All three run on your own computer.

## 1. The map file

Install the [`pmtiles` tool](https://github.com/protomaps/go-pmtiles/releases), pick a recent date from the [Protomaps builds](https://maps.protomaps.com/builds), and cut out a box (west, south, east, north):

```bash
pmtiles extract https://build.protomaps.com/20261229.pmtiles maps/my-region.pmtiles --bbox=-124.8,41.9,-116.4,46.3
```

This is the one moment you download anything. It tells that server which box you picked, so draw it bigger than your neighborhood.

## 2a. One city: the built-in router

Good up to about the size of San Francisco or Seattle. Save the two [Overpass](https://overpass-turbo.eu/) answers described at the top of `tools/build_city.py`, then:

```bash
python3 tools/build_city.py my-city roads.json places.json maps/my-city.graph.json.gz "My City" SOUTH WEST NORTH EAST
```

Name the map file `maps/my-city.pmtiles`. The two files must have the same name, in small letters, digits and dashes. Then check them:

```bash
python3 scripts/pack_status.py
```

It says `OK` or lists what to fix: a missing half, a download that was cut short, a map smaller than the streets, a city where a test trip fails. Restart, and the city shows up as a new button, with trips starting near its middle. No config needed. Keep the box for the map a little bigger than the box for the streets.

Your own packs stay out of git. If you share one, keep the credit "© OpenStreetMap contributors" with it; the data is under the [ODbL](https://www.openstreetmap.org/copyright).

## 2b. A state or more: Valhalla or OSRM

Download your state from [Geofabrik](https://download.geofabrik.de/) as `.osm.pbf`, then run one of these with Docker:

```bash
# Valhalla (better directions). Put the .osm.pbf in ./valhalla first.
docker run -d --name valhalla -p 127.0.0.1:8002:8002 -v "$PWD/valhalla:/custom_files" ghcr.io/valhalla/valhalla-scripted:latest

# or OSRM (faster). Put the .osm.pbf in ./osrm as region.osm.pbf first.
docker run --rm -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend osrm-extract -p /opt/car.lua /data/region.osm.pbf
docker run --rm -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend osrm-partition /data/region.osrm
docker run --rm -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend osrm-customize /data/region.osrm
docker run -d --name osrm -p 127.0.0.1:5000:5000 -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend osrm-routed --algorithm mld /data/region.osrm
```

## 3. House numbers: Photon

[Photon](https://github.com/komoot/photon) is a search server for OpenStreetMap. Follow its README for a country file, then start it so only this computer can reach it (`-listen-ip 127.0.0.1`, port 2322).

## 4. Point the app at them

Copy `config.example.json` to `config.json`, change the names and addresses, restart. `router.engine` is `builtin`, `valhalla` or `osrm`. `search.engine` is `builtin` or `photon`.

Do not put a public server's address in there. It would work, and every trip you plan would be sent to a stranger.
