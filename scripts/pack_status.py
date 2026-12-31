#!/usr/bin/env python3
"""Check the offline city packs in maps/ before you rely on them. Reads files only: no internet, nothing changed.

    python3 scripts/pack_status.py              every pack in maps/
    python3 scripts/pack_status.py some/folder  packs in another folder

A city pack is two files with the same name:

    maps/my-city.pmtiles         the map you see (cut out with the pmtiles tool)
    maps/my-city.graph.json.gz   streets and places for directions and search (made by tools/build_city.py)

docs/YOUR_REGION.md shows how to make both. Ends with exit code 1 if any pack has a problem."""
import gzip
import json
import re
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spark_gps.router import Graph, NoRoute

GRAPH, TILES = ".graph.json.gz", ".pmtiles"
LAYERS = {"earth", "water", "roads", "places"}     # the Protomaps layers web/style.js can't do without


class Bad(Exception):
    pass


def read_tiles(path):
    """The facts in a PMTiles v3 file's header: box as (south, west, north, east), zooms, layer names, credit."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        h = f.read(127)
        if len(h) < 127 or h[:7] != b"PMTiles":
            raise Bad("the map is not a PMTiles file")
        if h[7] != 3:
            raise Bad("the map is PMTiles version %d; version 3 is needed" % h[7])
        n = struct.unpack("<11Q", h[8:96])
        if max(n[i] + n[i + 1] for i in (0, 2, 4, 6)) > size:
            raise Bad("the map file is cut short; copy or download it again")
        if h[99] != 1:
            raise Bad("the map holds pictures, not vector tiles")
        if h[97] not in (1, 2):
            raise Bad("the map's description is packed in a way this check can't read; use gzip")
        f.seek(n[2])
        raw = f.read(n[3])
    try:
        about = json.loads(gzip.decompress(raw) if h[97] == 2 else raw)
        layers = {x["id"] for x in about.get("vector_layers", [])}
    except (OSError, EOFError, zlib.error, ValueError, KeyError, TypeError, AttributeError):
        raise Bad("the map's description is damaged") from None
    w, s, e, nn = (v / 1e7 for v in struct.unpack("<4i", h[102:118]))
    return {"box": (s, w, nn, e), "zoom": (h[100], h[101]), "layers": layers, "credit": str(about.get("attribution") or "")}


def read_graph(path):
    """The street file, loaded by the same code the app uses."""
    try:
        g = Graph(path)
        s, w, n, e = g.bbox
        if not (-90 <= s < n <= 90 and -180 <= w < e <= 180):
            raise Bad("the box must be SOUTH WEST NORTH EAST, in that order")
        if not g.segs:
            raise Bad("the street file has no streets in it")
        return g
    except (OSError, EOFError, zlib.error, ValueError, KeyError, IndexError, TypeError):
        raise Bad("the street file is damaged or was not made by tools/build_city.py") from None


def try_trip(g):
    """Drive corner to corner once: the southwest-most junction to the northeast-most."""
    a, b = min(g.nodes, key=sum), max(g.nodes, key=sum)
    try:
        return g.routes([a, b], alternates=0)[0]
    except NoRoute as e:
        raise Bad("a test trip across the city failed: %s" % e) from None


def check(folder, key):
    """(facts to print, problems) for one pack."""
    facts, bad, g, t = [], [], None, None
    graph, tiles = folder / (key + GRAPH), folder / (key + TILES)
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", key) or key == "custom":
        bad.append("name it with small letters, digits and dashes, like my-city")
    if tiles.is_file():
        try:
            t = read_tiles(tiles)
            facts.append("map: zoom %d to %d, %.1f MB" % (*t["zoom"], tiles.stat().st_size / 1e6))
            if LAYERS - t["layers"]:
                bad.append("the map has no layer called %s; use a Protomaps basemap" % ", ".join(sorted(LAYERS - t["layers"])))
            if "openstreetmap" not in t["credit"].lower():
                facts.append("note: the map file itself carries no OpenStreetMap credit; the app shows it anyway")
        except Bad as e:
            bad.append(str(e))
    else:
        bad.append("%s is missing: the map would be blank" % tiles.name)
    try:
        g = read_graph(graph)
        facts.insert(0, "%s: %d street pieces, %d places" % (g.name, len(g.segs), len(g.places)))
        r = try_trip(g)
        facts.append("test trip: %.1f miles, %d steps" % (r["distance_m"] / 1609.344, len(r["steps"])))
    except Bad as e:
        bad.append(str(e))
    if g and t:
        (s, w, n, e), (ts, tw, tn, te) = g.bbox, t["box"]
        gaps = {"south": ts - s, "west": tw - w, "north": n - tn, "east": e - te}
        short = [k for k, v in gaps.items() if v > .001]
        if short:
            bad.append("the map stops short of the streets on the %s side; cut it out with a bigger box" % " and ".join(short))
    return facts, bad


def main(argv):
    folder = Path(argv[0]) if argv else ROOT / "maps"
    if not folder.is_dir():
        print("There is no folder %s" % folder)
        return 1
    keys = sorted(p.name[:-len(GRAPH)] for p in folder.glob("*" + GRAPH))
    broken = 0
    for k in keys:
        facts, bad = check(folder, k)
        broken += bool(bad)
        print("%s  %s" % ("FIX " if bad else "OK  ", k))
        for line in facts + ["-> " + b for b in bad]:
            print("      " + line)
    for p in sorted(folder.glob("*" + TILES)):
        if p.name[:-len(TILES)] not in keys:
            print("MAP   %s\n      a map with no street file: it only shows up if config.json names it (docs/YOUR_REGION.md, step 4)" % p.name)
    print("%d city pack%s, %d with a problem" % (len(keys), "" if len(keys) == 1 else "s", broken) if keys else "No city packs in %s" % folder)
    return 1 if broken or not keys else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
