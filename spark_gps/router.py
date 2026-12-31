"""The built-in router: turn-by-turn driving directions over a small street graph, in plain Python.

A city file (maps/<city>.graph.json.gz, made by tools/build_city.py from OpenStreetMap) holds every drivable street between two
junctions as one segment. Each segment becomes one or two directed edges. The search is A* over edges, not junctions, so turn
restrictions ("no left turn") and turn costs work. It knows one-way streets, but not traffic, closures or traffic lights.
"""
import gzip
import heapq
import json
import math
import time
from collections import defaultdict

from .eta_learn import road
from .geo import bearing, meters, project, turn_angle

CELL = 0.0025          # snapping grid, about 900 ft
MPS = 0.44704
STRAIGHT_S = 2.0        # average wait per block; set so city trips match OSRM's no-traffic times
TOP_SPEED = 65 * MPS   # must be at least the fastest edge, or A* stops being exact


class NoRoute(Exception):
    pass


class Graph:
    def __init__(self, path):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        self.key, self.name, self.bbox = d["key"], d["name"], d["bbox"]
        self.strings, self.classes, self.places = d["strings"], d["classes"], d["places"]
        flat = d["nodes"]
        self.nodes = [(flat[i] / 1e5, flat[i + 1] / 1e5) for i in range(0, len(flat), 2)]
        self.segs, self.lines = d["segs"], []
        self.out = defaultdict(list)            # junction -> directed edges leaving it
        self.grid = defaultdict(list)
        self.secs = []                          # seconds per segment
        for i, (a, b, dm, cls, _, _, _, limit, flags, shape) in enumerate(self.segs):
            pts, (la, lo) = [self.nodes[a]], (flat[a * 2], flat[a * 2 + 1])
            for j in range(0, len(shape), 2):
                la, lo = la + shape[j], lo + shape[j + 1]
                pts.append((la / 1e5, lo / 1e5))
            pts.append(self.nodes[b])
            self.lines.append(pts)
            mph = d["mph"][cls]
            if limit:
                mph = min(62, limit * 0.95) if self.classes[cls] == "motorway" else min(mph, limit)
            self.secs.append(dm / 10 / (mph * MPS))
            self.out[a].append(i * 2)
            if not flags & 1:
                self.out[b].append(i * 2 + 1)
            for p, q in zip(pts, pts[1:]):
                for cy in range(int(min(p[0], q[0]) / CELL), int(max(p[0], q[0]) / CELL) + 1):
                    for cx in range(math.floor(min(p[1], q[1]) / CELL), math.floor(max(p[1], q[1]) / CELL) + 1):
                        cell = self.grid[(cy, cx)]
                        if not cell or cell[-1] != i:
                            cell.append(i)
        self._heading, self._turn = {}, {}
        self.banned, self.only = defaultdict(set), {}
        for frm, via, to, only in d["turns"]:
            if only:
                self.only.setdefault((frm, via), set()).add(to)
            else:
                self.banned[(frm, via)].add(to)

    # ---- small look-ups. A directed edge is segment * 2 + (1 if driven backwards) ----
    def ends(self, e):
        a, b = self.segs[e >> 1][:2]
        return (b, a) if e & 1 else (a, b)

    def line(self, e):
        pts = self.lines[e >> 1]
        return pts[::-1] if e & 1 else pts

    def label(self, e):
        s = self.segs[e >> 1]
        return self.strings[s[4]] or self.strings[s[5]]

    def kind(self, e):
        return self.classes[self.segs[e >> 1][3]]

    def heading(self, e, at_end):
        """Compass heading of the first (or last) 80 ft of an edge, so a tiny kink at the corner doesn't decide the turn."""
        key = e * 2 + at_end
        if key not in self._heading:
            self._heading[key] = self._measure_heading(e, at_end)
        return self._heading[key]

    def _measure_heading(self, e, at_end):
        pts = self.line(e)
        if at_end:
            pts = pts[::-1]
        far = pts[-1]
        for p in pts[1:]:
            if meters(pts[0], p) >= 25:
                far = p
                break
        return bearing(far, pts[0]) if at_end else bearing(pts[0], far)

    def inside(self, p):
        s, w, n, e = self.bbox
        return s <= p[0] <= n and w <= p[1] <= e

    def snap(self, p, reach_m=1200):
        """The nearest street: (meters away, segment, distance along it in meters, point on it)."""
        best, cy, cx = None, int(p[0] / CELL), math.floor(p[1] / CELL)
        for ring in range(0, 6):
            for y in range(cy - ring, cy + ring + 1):
                for x in range(cx - ring, cx + ring + 1):
                    if max(abs(y - cy), abs(x - cx)) != ring:
                        continue
                    for i in self.grid.get((y, x), ()):
                        along = 0.0
                        for a, b in zip(self.lines[i], self.lines[i][1:]):
                            d, t, q = project(p, a, b)
                            step = meters(a, b)
                            if best is None or d < best[0]:
                                best = (d, i, along + t * step, q)
                            along += step
            if best and best[0] < ring * CELL * 80000:
                break
        if not best or best[0] > reach_m:
            raise NoRoute("There is no street in this map near that point.")
        return best

    def allowed(self, e, nxt, node):
        s, t = e >> 1, nxt >> 1
        if t in self.banned.get((s, node), ()):
            return False
        must = self.only.get((s, node))
        return not must or t in must

    def turn_cost(self, e, nxt):
        """Seconds a corner costs: waiting to turn left takes longer than going straight."""
        c = self._turn.get((e, nxt))
        if c is None:
            a = turn_angle(self.heading(e, True), self.heading(nxt, False))
            c = STRAIGHT_S if abs(a) < 35 else 60.0 if abs(a) > 160 else 9.0 if a < 0 else 5.0
            if self.kind(nxt) in ("motorway", "motorway_link"):
                c = 0.0
            self._turn[(e, nxt)] = c
        return c

    # ---- the search ----
    def path(self, start, goal, avoid_highways=False, dearer=None, pace=None):
        _, s_seg, s_at, _ = start
        _, g_seg, g_at, g_pt = goal
        s_len, g_len = (max(0.1, sum(meters(a, b) for a, b in zip(self.lines[i], self.lines[i][1:]))) for i in (s_seg, g_seg))

        slow = [pace[road(k)] for k in self.classes] if pace else None          # how much longer this driver takes on each kind of street
        top = TOP_SPEED / min(1, *slow) if pace else TOP_SPEED                  # and the fastest that can make anything

        def corner(e, nxt):
            c = self.turn_cost(e, nxt)
            return c * slow[self.segs[nxt >> 1][3]] if slow else c

        def price(e):
            c = self.secs[e >> 1]
            if slow:
                c *= slow[self.segs[e >> 1][3]]
            if avoid_highways and self.kind(e) in ("motorway", "motorway_link", "trunk"):
                c *= 8
            return c * dearer.get(e >> 1, 1.0) if dearer else c

        def ways(seg):
            return (seg * 2,) if self.segs[seg][8] & 1 else (seg * 2, seg * 2 + 1)

        def left_from(e, at, length):                    # share of the edge still to drive from a point on it
            return at / length if e & 1 else 1 - at / length

        goal_share = {e: 1 - left_from(e, g_at, g_len) for e in ways(g_seg)}
        heap, cost, came = [], {}, {}
        n = 0
        for e in ways(s_seg):
            share = left_from(e, s_at, s_len)
            if e in goal_share and share >= 1 - goal_share[e]:           # the goal is ahead on the same street
                return [e]
            cost[e] = price(e) * share
            h = meters(self.nodes[self.ends(e)[1]], g_pt) / top
            heapq.heappush(heap, (cost[e] + h, n, e, False))
            n += 1
        done = set()
        while heap:
            _, _, e, final = heapq.heappop(heap)
            if final:
                out = [e]
                while e in came:
                    e = came[e]
                    out.append(e)
                return [out[0]] + out[1:] if len(out) == 1 else out[::-1]
            if e in done:
                continue
            done.add(e)
            node = self.ends(e)[1]
            for nxt in self.out[node]:
                if nxt == e ^ 1 and len(self.out[node]) > 1:             # no U-turn unless it's a dead end
                    continue
                if not self.allowed(e, nxt, node):
                    continue
                c = cost[e] + corner(e, nxt)
                if nxt in goal_share:
                    g = c + price(nxt) * goal_share[nxt]
                    key = ("goal", nxt)
                    if g < cost.get(key, 1e18):
                        cost[key] = g
                        came[key] = e
                        heapq.heappush(heap, (g, n, key, True))
                        n += 1
                c += price(nxt)
                if nxt not in done and c < cost.get(nxt, 1e18):
                    cost[nxt] = c
                    came[nxt] = e
                    h = meters(self.nodes[self.ends(nxt)[1]], g_pt) / top
                    heapq.heappush(heap, (c + h, n, nxt, False))
                    n += 1
        raise NoRoute("No way to drive there on this map.")

    def routes(self, points, avoid_highways=False, alternates=2, pace=None):
        """points = [(lat, lon), ...]. Returns the best route, then up to `alternates` that are really different.
        pace: from eta_learn, to choose by how fast this driver is. The times that come back are always the map's."""
        snaps = [self.snap(p) for p in points]
        legs = [self._edges(a, b, avoid_highways, None, pace) for a, b in zip(snaps, snaps[1:])]
        out = [self._describe(snaps, legs)]
        if len(points) == 2:
            dearer, began = {}, time.monotonic()
            for _ in range(alternates + 1):
                if time.monotonic() - began > 1.5:       # the first route matters most; don't keep the driver waiting for others
                    break
                for e in legs[0]:
                    dearer[e >> 1] = dearer.get(e >> 1, 1.0) * 1.45
                try:
                    legs = [self._edges(snaps[0], snaps[1], avoid_highways, dearer, pace)]
                except NoRoute:
                    break
                r = self._describe(snaps, legs)
                used = set(r["_segs"])
                fresh = all(self._shared(used, o["_segs"]) < 0.72 for o in out)
                if fresh and r["duration_s"] < out[0]["duration_s"] * 1.4 + 60:
                    out.append(r)
                if len(out) > alternates:
                    break
        for r in out:
            r.pop("_segs")
        return out

    def _shared(self, used, other):
        o = set(other)
        total = sum(self.segs[i][2] for i in used) or 1
        return sum(self.segs[i][2] for i in used & o) / total

    def _edges(self, a, b, avoid_highways=False, dearer=None, pace=None):
        return [e[1] if isinstance(e, tuple) else e for e in self.path(a, b, avoid_highways, dearer, pace)]

    # ---- edges -> a line on the map and spoken steps ----
    def _describe(self, snaps, legs):
        coords, steps, limits, roads, seconds, seg_ids = [], [], [], [], 0.0, []
        for k, edges in enumerate(legs):
            a, b = snaps[k], snaps[k + 1]
            marks = []                                   # where each edge starts in coords
            for i, e in enumerate(edges):
                pts = self.line(e)
                first, last = i == 0, i == len(edges) - 1
                if first or last:
                    pts = self._cut(pts, a[3] if first else None, b[3] if last else None)
                marks.append(max(0, len(coords) - (1 if coords else 0)))
                for p in pts:
                    q = [round(p[1], 6), round(p[0], 6)]
                    if not coords or coords[-1] != q:
                        coords.append(q)
                marks[-1] = min(marks[-1], len(coords) - 1)
                length = sum(meters(p, q) for p, q in zip(pts, pts[1:]))
                full = max(0.1, self.segs[e >> 1][2] / 10)
                took = self.secs[e >> 1] * min(1, length / full) + (self.turn_cost(edges[i - 1], e) if i else 0)
                seconds += took
                r = road(self.kind(e))
                if not roads or roads[-1][1] != r:
                    roads.append([marks[-1], r, 0])          # where a kind of road starts, and how long all of it takes
                roads[-1][2] += took
                lim = self.segs[e >> 1][7]
                if not limits or limits[-1][1] != lim:
                    limits.append([marks[-1], lim])
                seg_ids.append(e >> 1)
            steps += self._steps(edges, marks, k == len(legs) - 1, len(coords) - 1)
        along = [0.0]
        for p, q in zip(coords, coords[1:]):
            along.append(along[-1] + meters((p[1], p[0]), (q[1], q[0])))
        for s, nxt in zip(steps, steps[1:] + [None]):
            s["at_m"] = round(along[s["index"]], 1)
            s["length_m"] = round((along[nxt["index"]] if nxt else along[-1]) - along[s["index"]], 1)
        main = defaultdict(float)
        for i in seg_ids:
            main[self.strings[self.segs[i][4]] or self.strings[self.segs[i][5]]] += self.segs[i][2]
        main.pop("", None)
        return {"engine": "builtin", "distance_m": round(along[-1], 1), "duration_s": round(seconds), "coords": coords, "steps": steps,
                "limits": limits, "roads": roads, "via": max(main, key=main.get) if main else "", "_segs": seg_ids}

    @staticmethod
    def _cut(pts, start, end):
        def place(p):
            best, at = None, 0
            for j in range(len(pts) - 1):
                d, t, q = project(p, pts[j], pts[j + 1])
                if best is None or d < best[0]:
                    best, at = (d, q), j + t
            return at, best[1]
        lo, a = place(start) if start else (0, pts[0])
        hi, b = place(end) if end else (len(pts) - 1, pts[-1])
        return [a] + [pts[j] for j in range(len(pts)) if lo < j < hi] + [b]

    def _steps(self, edges, marks, last_leg, end_index):
        steps = []

        def add(i, kind, turn, name, text):
            steps.append({"index": marks[i], "type": kind, "turn": turn, "name": name, "text": text})

        ways = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
        go = ways[round(self.heading(edges[0], False) / 45) % 8]
        name = self.label(edges[0])
        add(0, "depart", "straight", name, "Head %s%s" % (go, " on " + name if name else ""))
        i = 1
        while i < len(edges):
            p, e = edges[i - 1], edges[i]
            node = self.ends(e)[0]
            if self.segs[e >> 1][8] & 2:                 # roundabout: count the ways out until we leave it
                j, exits = i, 0
                while j < len(edges) and self.segs[edges[j] >> 1][8] & 2:
                    exits += any(not self.segs[o >> 1][8] & 2 for o in self.out[self.ends(edges[j])[1]])
                    j += 1
                if j < len(edges):
                    n, to = max(1, exits), self.label(edges[j])
                    th = "th" if 10 < n % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
                    add(i, "roundabout", "round", to, "At the roundabout, take the %d%s exit%s" % (n, th, " onto " + to if to else ""))
                i = j + 1
                continue
            angle = turn_angle(self.heading(p, True), self.heading(e, False))
            others = [o for o in self.out[node] if o != p ^ 1 and o != e]
            was, now = self.label(p), self.label(e)
            ramp, was_ramp = self.kind(e).endswith("_link"), self.kind(p).endswith("_link")
            side = "left" if angle < 0 else "right"
            size = abs(angle)
            if ramp and not was_ramp and self.kind(e) in ("motorway_link", "trunk_link"):
                to = self.strings[self.segs[e >> 1][6]] or self._next_name(edges, i)
                word = "Take the exit" if self.kind(p) in ("motorway", "trunk") else "Take the ramp"
                add(i, "exit" if word.endswith("exit") else "ramp", side if size > 6 or others else "straight", to, word + (" toward " + to if to else ""))
            elif was_ramp and self.kind(e) in ("motorway", "trunk") and size < 45:
                add(i, "merge", "straight", now, "Merge onto " + now if now else "Merge")
            elif size > 160:
                add(i, "turn", "uturn", now, "Make a U-turn" + (" onto " + now if now else ""))
            elif size >= 40 and (others or was != now):
                strength = "sharp " if size > 125 else ""
                target = now or (self._next_name(edges, i) if ramp else "")
                add(i, "turn", strength + side, target, "%s %s%s" % ("Make a sharp" if strength else "Turn", side, " onto " + target if target else ""))
            elif others and size >= 16 and any(abs(turn_angle(self.heading(p, True), self.heading(o, False))) < 40 for o in others):
                target = now or self._next_name(edges, i)
                add(i, "keep", "slight " + side, target, "Keep %s%s" % (side, " onto " + target if target and target != was else ""))
            elif now and was and now != was and not ramp and not was_ramp:
                add(i, "continue", "straight", now, "Continue onto " + now)
            i += 1
        steps.append({"index": end_index, "type": "arrive" if last_leg else "stop", "turn": "arrive", "name": "",
                      "text": "You have arrived" if last_leg else "You have reached your stop"})
        return steps

    def _next_name(self, edges, i):
        for e in edges[i:]:
            if not self.kind(e).endswith("_link"):
                return self.label(e)
        return ""
