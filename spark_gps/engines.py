"""Ask a Valhalla, OSRM or Photon server that YOU run, and hand back the same shape the built-in router uses.

Use these to cover a whole state or country (docs/YOUR_REGION.md). They only talk to the address in your config.json."""
import json
import urllib.error
import urllib.parse
import urllib.request

from .geo import decode_polyline, meters

VALHALLA_TURN = {1: "straight", 2: "straight", 3: "straight", 4: "arrive", 5: "arrive", 6: "arrive", 7: "straight", 8: "straight", 9: "slight right",
                 10: "right", 11: "sharp right", 12: "uturn", 13: "uturn", 14: "sharp left", 15: "left", 16: "slight left", 17: "straight",
                 18: "right", 19: "left", 20: "right", 21: "left", 22: "straight", 23: "slight right", 24: "slight left", 25: "straight",
                 26: "round", 27: "round", 28: "straight", 29: "straight", 37: "slight right", 38: "slight left"}
VALHALLA_TYPE = {1: "depart", 2: "depart", 3: "depart", 4: "arrive", 5: "arrive", 6: "arrive", 17: "ramp", 18: "ramp", 19: "ramp",
                 20: "exit", 21: "exit", 22: "keep", 23: "keep", 24: "keep", 25: "merge", 26: "roundabout", 27: "continue", 37: "merge", 38: "merge"}


class EngineError(Exception):
    pass


def ask(url, body=None, timeout=15):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"User-Agent": "spark-gps", **({"Content-Type": "application/json"} if body is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read())
            text = d.get("error") or d.get("message") or str(e)
        except ValueError:
            text = str(e)
        raise EngineError(text) from None
    except (OSError, ValueError) as e:
        raise EngineError("can't reach %s (%s)" % (url.split("?")[0], getattr(e, "reason", e))) from None


def measure(route):
    """Adds each step's distance from the start and length."""
    along = [0.0]
    c = route["coords"]
    for p, q in zip(c, c[1:]):
        along.append(along[-1] + meters((p[1], p[0]), (q[1], q[0])))
    steps = route["steps"]
    for s, nxt in zip(steps, steps[1:] + [None]):
        s["at_m"] = round(along[min(s["index"], len(along) - 1)], 1)
        s["length_m"] = round((along[min(nxt["index"], len(along) - 1)] if nxt else along[-1]) - s["at_m"], 1)
    return route


def from_valhalla(trip):
    coords, steps, via, secs = [], [], ("", 0), 0
    for leg_no, leg in enumerate(trip["legs"]):
        base = len(coords)
        coords += decode_polyline(leg["shape"], 6)
        for m in leg["maneuvers"]:
            kind = m["type"]
            name = (m.get("street_names") or [""])[0]
            if m["length"] > via[1] and name:
                via = (name, m["length"])
            last = leg_no == len(trip["legs"]) - 1
            steps.append({"index": base + m["begin_shape_index"], "type": VALHALLA_TYPE.get(kind, "turn") if last or kind not in (4, 5, 6) else "stop",
                          "turn": VALHALLA_TURN.get(kind, "straight"), "name": name, "text": m["instruction"].rstrip(".")})
        secs += leg["summary"]["time"]
    per = 1000 if trip.get("units", "").startswith("k") else 1609.344
    return measure({"engine": "valhalla", "distance_m": round(trip["summary"]["length"] * per, 1), "duration_s": round(secs), "coords": coords,
                    "steps": steps, "limits": [], "via": via[0]})


def valhalla(url, points, avoid_highways=False, alternates=2):
    body = {"locations": [{"lat": a, "lon": b} for a, b in points], "costing": "auto", "units": "miles", "language": "en-US",
            "costing_options": {"auto": {"use_highways": 0.0 if avoid_highways else 1.0}}}
    if len(points) == 2 and alternates:
        body["alternates"] = alternates
    d = ask(url.rstrip("/") + "/route", body)
    return [from_valhalla(d["trip"])] + [from_valhalla(a["trip"]) for a in d.get("alternates", [])]


def osrm_words(m, name, ref):
    kind, mod = m.get("type", ""), m.get("modifier", "straight")
    road = name or ref
    onto = " onto " + road if road else ""
    if kind == "depart":
        ways = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
        return "depart", "straight", "Head %s%s" % (ways[round(m.get("bearing_after", 0) / 45) % 8], " on " + road if road else "")
    if kind == "arrive":
        return "arrive", "arrive", "You have arrived"
    if kind in ("roundabout", "rotary"):
        return "roundabout", "round", "At the roundabout, take exit %s%s" % (m.get("exit", 1), onto)
    if kind == "merge":
        return "merge", "straight", "Merge" + onto
    if kind == "on ramp":
        return "ramp", mod, "Take the ramp" + onto
    if kind == "off ramp":
        return "exit", mod, "Take the exit" + onto
    if kind == "fork":
        return "keep", mod, "Keep %s%s" % ("left" if "left" in mod else "right" if "right" in mod else "straight", onto)
    if mod == "uturn":
        return "turn", "uturn", "Make a U-turn" + onto
    if mod == "straight" or kind == "new name":
        return "continue", "straight", "Continue" + onto
    return "turn", mod, "%s %s%s" % ("Make a" if "sharp" in mod else "Bear" if "slight" in mod else "Turn", mod.replace("slight ", ""), onto)


def from_osrm(r):
    coords, steps, via = [], [], ("", 0)
    legs = r["legs"]
    for k, leg in enumerate(legs):
        for s in leg["steps"]:
            kind, turn, text = osrm_words(s["maneuver"], s.get("name", ""), s.get("ref", ""))
            if kind == "arrive" and k < len(legs) - 1:
                kind, text = "stop", "You have reached your stop"
            pts = s["geometry"]["coordinates"]
            if coords and pts and coords[-1] == pts[0]:
                index, pts = len(coords) - 1, pts[1:]
            else:
                index = len(coords)
            coords += [q for q, before in zip(pts, [None] + pts) if q != before and (not coords or q != coords[-1])]
            steps.append({"index": min(index, max(0, len(coords) - 1)), "type": kind, "turn": turn, "name": s.get("name", ""), "text": text})
            if s["distance"] > via[1] and s.get("name"):
                via = (s["name"], s["distance"])
    return measure({"engine": "osrm", "distance_m": round(r["distance"], 1), "duration_s": round(r["duration"]), "coords": coords, "steps": steps,
                    "limits": [], "via": via[0]})


def osrm(url, points, avoid_highways=False, alternates=2):
    where = ";".join("%.6f,%.6f" % (b, a) for a, b in points)
    q = {"steps": "true", "overview": "full", "geometries": "geojson", "alternatives": str(alternates) if len(points) == 2 and alternates else "false"}
    if avoid_highways:
        q["exclude"] = "motorway"
    d = ask("%s/route/v1/driving/%s?%s" % (url.rstrip("/"), where, urllib.parse.urlencode(q)))
    if d.get("code") != "Ok":
        raise EngineError(d.get("message") or d.get("code") or "no route")
    return [from_osrm(r) for r in d["routes"]]


def photon(url, text, near=None, limit=8):
    q = {"q": text, "limit": limit, "lang": "en"}
    if near:
        q["lat"], q["lon"] = near
    out = []
    for f in ask(url.rstrip("/") + "/api?" + urllib.parse.urlencode(q)).get("features", []):
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"][:2]
        street = " ".join(x for x in (p.get("housenumber"), p.get("street")) if x)
        name = p.get("name") or street or p.get("city") or "Place"
        detail = ", ".join(x for x in (street if street != name else "", p.get("city", ""), p.get("state", "")) if x)
        out.append({"name": name, "detail": detail, "lat": lat, "lon": lon})
    return out


ROUTERS = {"valhalla": valhalla, "osrm": osrm}
