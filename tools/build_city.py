"""Turn OpenStreetMap streets into a city file for the built-in router.

    python3 tools/build_city.py KEY roads.json places.json maps/KEY.graph.json.gz "Name" SOUTH WEST NORTH EAST

roads.json and places.json are answers from an Overpass server (https://overpass-turbo.eu) for your box. Put your own numbers in
place of S,W,N,E:

  roads.json
    [out:json][timeout:170];(way[highway~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link)$"](S,W,N,E);)->.r;.r out body;node(w.r);out skel qt;rel[type=restriction](S,W,N,E);out body;

  places.json
    [out:json][timeout:120];(nwr[name][tourism~"^(attraction|museum|gallery|viewpoint|zoo|aquarium)$"](S,W,N,E);nwr[name][leisure~"^(park|stadium)$"](S,W,N,E);nwr[name][railway=station](S,W,N,E);nwr[name][amenity~"^(library|hospital|theatre|university|cafe|fuel|marketplace)$"](S,W,N,E);nwr[name][place~"^(neighbourhood|suburb)$"](S,W,N,E););out center tags;
"""
import sys, json, gzip, math, re, collections
key, roads, poi, out, title = sys.argv[1:6]; box = list(map(float, sys.argv[6:10]))
d = json.load(open(roads)); nodes, ways, rels = {}, [], []
for x in d["elements"]:
    if x["type"] == "node": nodes[x["id"]] = (round(x["lat"], 5), round(x["lon"], 5))
    elif x["type"] == "way": ways.append(x)
    else: rels.append(x)
MPH = {"motorway": 60, "trunk": 40, "primary": 28, "secondary": 25, "tertiary": 23, "unclassified": 20, "residential": 20, "living_street": 10, "motorway_link": 32, "trunk_link": 28, "primary_link": 22, "secondary_link": 20, "tertiary_link": 20}
CLS = list(MPH)
def ok(t):
    if t.get("area") == "yes": return False
    for k in ("motor_vehicle", "vehicle", "access"):
        if k in t: return t[k] not in ("no", "private", "agricultural", "forestry", "emergency", "bus", "psv")
    return True
use = collections.Counter(); W = []
for w in ways:
    t = w.get("tags", {}); nd = [n for n in w["nodes"] if n in nodes]
    if not ok(t) or len(nd) < 2: continue
    W.append((w["id"], t, nd))
    for n in nd: use[n] += 1
    use[nd[0]] += 1; use[nd[-1]] += 1
def dist(a, b):
    r = 6371000; p = math.radians((a[0] + b[0]) / 2); return r * math.hypot(math.radians(b[0] - a[0]), math.radians(b[1] - a[1]) * math.cos(p))
# segments between junctions
segs = []; way_segs = collections.defaultdict(list)
for wid, t, nd in W:
    ow = t.get("oneway"); hw = t["highway"]
    one = 1 if ow in ("yes", "1", "true") or t.get("junction") in ("roundabout", "circular") or (hw == "motorway" and ow != "no") else (-1 if ow == "-1" else 0)
    if one == -1: nd = nd[::-1]; one = 1
    m = re.match(r"(\d+)(?:\s*(mph|km/h)?)", t.get("maxspeed", "")); lim = 0
    if m: lim = int(m.group(1)) if "mph" in t["maxspeed"] else round(int(m.group(1)) * .621)
    st = 0
    for i in range(1, len(nd)):
        if use[nd[i]] > 1 or i == len(nd) - 1:
            pts = nd[st:i + 1]; st = i
            if pts[0] == pts[-1] and len(pts) < 3: continue
            segs.append((wid, t, pts, one, lim)); way_segs[wid].append(len(segs) - 1)
# largest strongly connected part, so every start can reach every end
adj, radj = collections.defaultdict(list), collections.defaultdict(list)
for wid, t, p, one, lim in segs:
    adj[p[0]].append(p[-1]); radj[p[-1]].append(p[0])
    if not one: adj[p[-1]].append(p[0]); radj[p[0]].append(p[-1])
def reach(g, s):
    seen = {s}; q = [s]
    while q:
        for v in g[q.pop()]:
            if v not in seen: seen.add(v); q.append(v)
    return seen
seed = max(adj, key=lambda n: len(adj[n])); best = set()
for s in [seed] + list(adj)[:40]:
    c = reach(adj, s) & reach(radj, s)
    if len(c) > len(best): best = c
    if len(best) > len(adj) * .6: break
keep = [i for i, s in enumerate(segs) if s[2][0] in best and s[2][-1] in best]
def rdp(p, eps=2.0):
    if len(p) < 3: return p
    a, b = p[0], p[-1]; k = math.cos(math.radians(a[0])); mx, ix = 0, 0
    ax, ay, bx, by = a[1] * k, a[0], b[1] * k, b[0]; L = math.hypot(bx - ax, by - ay)
    for i in range(1, len(p) - 1):
        px, py = p[i][1] * k, p[i][0]
        q = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / L if L else math.hypot(px - ax, py - ay)
        if q > mx: mx, ix = q, i
    if mx * 111320 < eps: return [a, b]
    return rdp(p[:ix + 1], eps)[:-1] + rdp(p[ix:], eps)
nid, NL = {}, []
def ni(n):
    if n not in nid: nid[n] = len(NL) // 2; NL.extend([round(nodes[n][0] * 1e5), round(nodes[n][1] * 1e5)])
    return nid[n]
names, nm = [""], {"": 0}
def si(s):
    if s not in nm: nm[s] = len(names); names.append(s)
    return nm[s]
S, newid = [], {}
for i in keep:
    wid, t, p, one, lim = segs[i]; c = [nodes[n] for n in p]; ln = sum(dist(c[j], c[j + 1]) for j in range(len(c) - 1)); g = rdp(c)[1:-1]
    g2 = []; la, lo = round(c[0][0] * 1e5), round(c[0][1] * 1e5)
    for q in g: a, b = round(q[0] * 1e5), round(q[1] * 1e5); g2 += [a - la, b - lo]; la, lo = a, b
    dest = (t.get("destination") or t.get("destination:street") or "").split(";")[0]; ref = t.get("ref", "").split(";")[0]
    newid[i] = len(S)
    S.append([ni(p[0]), ni(p[-1]), round(ln * 10), CLS.index(t["highway"]), si(t.get("name", "")), si(ref), si(dest if "_link" in t["highway"] else ""), lim, one | (2 if t.get("junction") in ("roundabout", "circular") else 0), g2])
# turn rules: "no_*" restrictions via one node
R = []
for r in rels:
    t = r.get("tags", {}); k = t.get("restriction", "")
    if not k or "conditional" in k: continue
    f = [m["ref"] for m in r["members"] if m["role"] == "from" and m["type"] == "way"]; to = [m["ref"] for m in r["members"] if m["role"] == "to" and m["type"] == "way"]; v = [m["ref"] for m in r["members"] if m["role"] == "via" and m["type"] == "node"]
    if len(f) != 1 or len(to) != 1 or len(v) != 1 or v[0] not in nid: continue
    n = v[0]; A = [newid[i] for i in way_segs[f[0]] if i in newid and n in (segs[i][2][0], segs[i][2][-1])]; B = [newid[i] for i in way_segs[to[0]] if i in newid and n in (segs[i][2][0], segs[i][2][-1])]
    if len(A) == 1 and len(B) == 1 and k[:3] in ("no_", "onl"): R.append([A[0], nid[n], B[0], 1 if k[:3] == "onl" else 0])
P = []; seen = set(); RANK = {"place": 0, "tourism": 1, "railway": 2, "leisure": 2, "amenity": 3}
WORD = {"attraction": "Landmark", "neighbourhood": "Neighborhood", "suburb": "Neighborhood", "fuel": "Gas station", "theatre": "Theater", "station": "Station", "viewpoint": "Viewpoint", "cafe": "Cafe", "marketplace": "Market"}
for x in json.load(open(poi))["elements"]:
    t = x.get("tags", {}); c = x.get("center") or x
    if "lat" not in c or not (box[0] <= c["lat"] <= box[2] and box[1] <= c["lon"] <= box[3]): continue
    k = next((q for q in ("tourism", "railway", "leisure", "place", "amenity") if q in t), None); n = t["name"]; kk = (n, round(c["lat"], 2), round(c["lon"], 2))
    if not k or kk in seen: continue
    seen.add(kk); ad = " ".join(z for z in (t.get("addr:housenumber", ""), t.get("addr:street", "")) if z)
    P.append([n, WORD.get(t[k], t[k].replace("_", " ").title()), round(c["lat"], 5), round(c["lon"], 5), RANK[k] * 2 + (0 if "wikidata" in t else 1), ad])
P.sort(key=lambda p: (p[4], p[0]))
o = {"key": key, "name": title, "bbox": box, "attribution": "© OpenStreetMap contributors", "classes": CLS, "mph": [MPH[c] for c in CLS], "strings": names, "nodes": NL, "segs": S, "turns": R, "places": P}
raw = json.dumps(o, separators=(",", ":"), ensure_ascii=False).encode()
with open(out, "wb") as fh:
    with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0, compresslevel=9) as g: g.write(raw)
import os; print(title, "nodes", len(NL) // 2, "of", len(adj), "segs", len(S), "turn rules", len(R), "places", len(P), "KB", os.path.getsize(out) // 1024)
