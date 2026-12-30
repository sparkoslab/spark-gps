"""Place search inside a city file: landmarks, parks, stations, cafes, street names and corners. No house numbers: those need
a Photon server (see docs/YOUR_REGION.md)."""
import re

from .geo import meters

SHORT = {"st": "street", "ave": "avenue", "av": "avenue", "blvd": "boulevard", "dr": "drive", "rd": "road", "ln": "lane", "pl": "place",
         "hwy": "highway", "ct": "court", "ter": "terrace", "pkwy": "parkway", "sq": "square", "mt": "mount", "ctr": "center", "n": "north",
         "s": "south", "e": "east", "w": "west", "ne": "northeast", "nw": "northwest", "se": "southeast", "sw": "southwest"}


def words(text):
    return [SHORT.get(w, w) for w in re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("\u2019", ""))]


class PlaceIndex:
    def __init__(self, graph):
        self.g = graph
        self.places = [(words(p[0]), p) for p in graph.places]
        self.street = {}                       # street name -> its segments
        for i, s in enumerate(graph.segs):
            if s[4]:
                self.street.setdefault(graph.strings[s[4]], []).append(i)
        self.streets = [(words(n), n) for n in self.street]

    @staticmethod
    def score(q, have):
        """Every typed word must start a word of the name; whole words and matches at the front count more."""
        total = 0
        for k, w in enumerate(q):
            best = 0
            for j, h in enumerate(have):
                if h == w:
                    best = max(best, 3 + (j == k))
                elif h.startswith(w):
                    best = max(best, 1.5 + (j == k))
            if not best:
                return 0
            total += best
        return total / (len(q) + 0.15 * len(have))

    def middle(self, name, near):
        """A point on the street: the nearest one when we know where you are, otherwise its middle block."""
        segs = self.street[name]
        pts = [self.g.lines[i][len(self.g.lines[i]) // 2] for i in segs]
        return min(pts, key=lambda p: meters(p, near)) if near else sorted(pts)[len(pts) // 2]

    def corners(self, a, b):
        def nodes(name):
            return {n for i in self.street[name] for n in self.g.segs[i][:2]}
        na, nb = nodes(a), nodes(b)
        if na & nb:
            return na & nb
        at = self.g.nodes                      # no shared junction (one of them is closed to cars there): the closest pair within 150 ft
        near = min(((meters(at[x], at[y]), x) for x in na for y in nb if abs(at[x][0] - at[y][0]) < 5e-4), default=(1e9, 0))
        return {near[1]} if near[0] < 46 else set()

    def search(self, text, near=None, limit=8):
        parts = [words(p) for p in re.split(r"\s*(?:&|\band\b|\bat\b|/)\s*", text.strip(), maxsplit=1, flags=re.I)]
        out = []
        if len(parts) == 2 and all(parts):
            first, second = ([n for w, n in self.streets if self.score(p, w)] for p in parts)
            for a in first[:40]:
                for b in second[:40]:
                    for n in list(self.corners(a, b))[:1] if a != b else ():
                        lat, lon = self.g.nodes[n]
                        out.append((9, {"name": "%s & %s" % (a, b), "detail": "Corner", "lat": lat, "lon": lon}))
        q = words(text)
        if q:
            for w, p in self.places:
                s = self.score(q, w)
                if s:
                    out.append((s + 1.2 - p[4] * 0.12, {"name": p[0], "detail": " · ".join(x for x in (p[1], p[5]) if x), "lat": p[2], "lon": p[3]}))
            for w, n in self.streets:
                s = self.score(q, w)
                if s:
                    lat, lon = self.middle(n, near)
                    out.append((s + 0.4, {"name": n, "detail": "Street", "lat": lat, "lon": lon}))
        if near:
            out = [(s - min(1.0, meters(near, (r["lat"], r["lon"])) / 20000), r) for s, r in out]
        out.sort(key=lambda x: (-x[0], len(x[1]["name"])))
        seen, res = set(), []
        for _, r in out:
            k = (r["name"], round(r["lat"], 3), round(r["lon"], 3))
            if k not in seen:
                seen.add(k)
                res.append(r)
        return res[:limit]

    def describe(self, p):
        """A short name for a point on the map: the nearest corner."""
        _, seg, _, _ = self.g.snap(p)
        a, b = self.g.segs[seg][:2]
        here = self.g.strings[self.g.segs[seg][4]]
        for n in sorted((a, b), key=lambda n: meters(self.g.nodes[n], p)):
            for e in self.g.out[n]:
                cross = self.g.strings[self.g.segs[e >> 1][4]]
                if cross and here and cross != here:
                    return "Near %s & %s" % (here, cross)
        return "On " + here if here else "Dropped pin"
