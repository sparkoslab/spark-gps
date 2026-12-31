"""scripts/pack_status.py, on the two packs in the repo and on broken copies; and a city you add yourself."""
import contextlib
import gzip
import io
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import pack_status
import server


class Packs(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.maps = self.root / "maps"
        self.maps.mkdir()
        self.tiles, self.graph = self.maps / "my-city.pmtiles", self.maps / "my-city.graph.json.gz"
        shutil.copy(ROOT / "maps/seattle.pmtiles", self.tiles)
        shutil.copy(ROOT / "maps/seattle.graph.json.gz", self.graph)

    def run_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pack_status.main([str(self.maps)])
        return code, out.getvalue()

    def broken(self, words):
        code, out = self.run_it()
        self.assertEqual(code, 1, out)
        self.assertIn("FIX   ", out)
        self.assertIn(words, out)

    def change(self, **new):
        self.graph.write_bytes(gzip.compress(json.dumps({**json.loads(gzip.decompress(self.graph.read_bytes())), **new}).encode(), 1))

    def test_packs_in_the_repo(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts/pack_status.py"), str(ROOT / "maps")], capture_output=True, text=True, cwd=self.root)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("OK    san-francisco", r.stdout)
        self.assertIn("OK    seattle", r.stdout)

    def test_good_pack_without_the_internet(self):
        with mock.patch.object(socket, "socket", side_effect=AssertionError("tried to use the network")):
            code, out = self.run_it()
        self.assertEqual((code, "1 city pack, 0 with a problem" in out), (0, True), out)

    def test_broken_maps(self):
        whole = self.tiles.read_bytes()
        for data, words in ((whole[:len(whole) // 2], "cut short"), (b"<html>not found</html>", "not a PMTiles"), (b"", "not a PMTiles"),
                            (whole[:7] + b"\2" + whole[8:], "version 2"), (whole[:99] + b"\2" + whole[100:], "pictures"),
                            (whole[:700] + b"junk" * 9 + whole[736:], "description is damaged")):
            with self.subTest(words):
                self.tiles.write_bytes(data)
                self.broken(words)
        self.tiles.unlink()
        self.broken("my-city.pmtiles is missing")

    def test_broken_streets(self):
        whole = self.graph.read_bytes()
        for data in (whole[:9000], whole[:9000] + b"junk" * 9 + whole[9036:], b"nope", gzip.compress(b"[]"), gzip.compress(b"{}")):
            self.graph.write_bytes(data)
            self.broken("street file is damaged")
        self.graph.write_bytes(whole)
        self.change(bbox=[-122.42, 47.54, -122.27, 47.7])
        self.broken("SOUTH WEST NORTH EAST")

    def test_map_smaller_than_the_streets(self):
        self.change(bbox=[47.4, -122.42, 47.7, -122.1])
        self.broken("on the south and east side")

    def test_names_and_strays(self):
        shutil.copy(self.tiles, self.maps / "my-state.pmtiles")
        code, out = self.run_it()
        self.assertEqual((code, "MAP   my-state.pmtiles" in out), (0, True), out)
        self.graph.rename(self.maps / "My City.graph.json.gz")
        self.broken("name it with small letters")

    def test_empty_folder(self):
        self.tiles.unlink()
        self.graph.unlink()
        self.assertEqual(self.run_it()[0], 1)

    def test_added_city_works_without_config(self):
        """It becomes a button, has a place to start from, and routes; nothing is asked of another computer."""
        self.change(name="My City")
        with mock.patch.object(server, "ROOT", self.root), mock.patch.object(socket, "socket", side_effect=AssertionError("tried to use the network")):
            gps = server.Gps({})
            city = gps.info(None)["cities"][0]
            self.assertEqual((city["key"], city["name"], city["tiles"]), ("my-city", "My City", "maps/my-city.pmtiles"))
            g, places = gps.city("my-city")
            start = (city["start"]["lat"], city["start"]["lon"])
            self.assertTrue(g.inside(start))
            needle = places.search("space needle", None)[0]
            self.assertGreater(g.routes([start, (needle["lat"], needle["lon"])])[0]["distance_m"], 500)
            g.places.clear()
            self.assertIsNone(server.middle(g))


if __name__ == "__main__":
    unittest.main()
