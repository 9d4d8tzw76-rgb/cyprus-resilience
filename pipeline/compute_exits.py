"""Count independent road exits for every populated community, from OpenStreetMap roads.

Method (transparent, reproducible):
- Paved network: every OSM road class from motorway to unclassified/residential, except roads tagged with an
  unpaved surface (OSM convention treats an untagged road as paved). The second count adds unpaved roads and tracks.
- Roads are kept only inside the government-controlled area, the British Sovereign Base Areas and the UN buffer zone
  (OSM relations 3263726, 3263728, 3263909), so routes into the north are not counted.
- Village core: the OSM place node inside the community boundary (else the boundary's interior point),
  with a radius of 0.5 km (<1,000 residents), 0.8 km (<5,000) or 1.5 km (larger).
- "Outside": road points 4 km beyond the core edge, inside the government-controlled area or the Bases.
- Exits = the maximum number of routes from core to outside that share no road segment (max-flow, unit capacity).
- When there is one exit, the minimum cut gives the single road segment every route depends on (the chokepoint).
Usage: python3 -I compute_exits.py OSMDIR LAU_GEOJSON DASHBOARD_JSON OUTDIR
"""
import json, math, sys
from collections import defaultdict
import networkx as nx
import geopandas as gpd
from shapely.geometry import shape, Point
from shapely.prepared import prep
from shapely.strtree import STRtree

OSM, LAU, DASH, OUT = sys.argv[1:5]
R_EARTH = 6371.0088


def hav(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))


areas = {k: shape(v) for k, v in json.load(open(f"{OSM}/areas.json")).items()}
mask = prep(areas["roc_controlled"].union(areas["sba"]).union(areas["buffer_zone"]))
sink_ok = prep(areas["roc_controlled"].union(areas["sba"]))


def build(ways):
    """Compress OSM ways into a graph whose nodes are junctions and ends."""
    use = defaultdict(int)
    for w in ways:
        for i, r in enumerate(w["refs"]):
            use[r] += 2 if i in (0, len(w["refs"]) - 1) else 1
    G = nx.Graph(); pos = {}
    for w in ways:
        refs, xy = w["refs"], w["xy"]
        inside = [mask.contains(Point(*p)) for p in xy]
        start = 0
        for i in range(1, len(refs)):
            if use[refs[i]] >= 2 or i == len(refs) - 1:
                seg = range(start, i + 1)
                if all(inside[j] for j in seg):
                    a, b = refs[start], refs[i]
                    if a != b:
                        L = sum(hav(*xy[j], *xy[j + 1]) for j in range(start, i))
                        mid = xy[(start + i) // 2]
                        pos[a], pos[b] = xy[start], xy[i]
                        if G.has_edge(a, b):
                            G[a][b]["capacity"] += 1
                        else:
                            G.add_edge(a, b, capacity=1, km=L, mid=mid, name=w["name"], ref=w["ref"], hw=w["hw"])
                start = i
    return G, pos


roads = json.load(open(f"{OSM}/roads.json")); tracks = json.load(open(f"{OSM}/tracks.json"))
PAVED = {"asphalt", "paved", "concrete", "paving_stones", "sett", "concrete:plates", "concrete:lanes", "chipseal", "cobblestone"}
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link", "primary_link",
        "secondary_link", "tertiary_link"}


def paved(w):
    s = w.get("surface", "")
    return s == "" or s in PAVED          # OSM convention: a road with no surface tag is assumed paved


paved_roads = [w for w in roads if paved(w)]
print("paved ways:", len(paved_roads), "of", len(roads))
G_road, pos_road = build(paved_roads)
G_all, pos_all = build(roads + tracks)
print("graph:", G_road.number_of_nodes(), "nodes", G_road.number_of_edges(), "edges (roads);",
      G_all.number_of_nodes(), "nodes with tracks")

d = json.load(open(DASH))
com = {c["code"]: c for c in d["communities"] if c["pop_coverage"] == "covered"}
lau = gpd.read_file(LAU); lau["code"] = lau.GISCO_ID.str.split("_").str[1]
lau = lau[lau.code.isin(com)]
places = json.load(open(f"{OSM}/places.json"))
RANK = {"city": 0, "town": 1, "village": 2, "suburb": 3, "hamlet": 4, "neighbourhood": 5, "locality": 6, "isolated_dwelling": 7}
ptree = STRtree([Point(p["lon"], p["lat"]) for p in places])


def core_point(row):
    geom = row.geometry; c = com[row.code]
    cand = [places[i] for i in ptree.query(geom, predicate="contains")]
    if cand:
        names = {c["name_el"], c["name_en"]}
        cand.sort(key=lambda p: (0 if (p["name"] in names or p["name_el"] in names or p["name_en"] in names) else 1,
                                 RANK.get(p["place"], 9), hav(p["lon"], p["lat"], c["lon"], c["lat"])))
        p = cand[0]; return p["lon"], p["lat"], "osm_place"
    rp = geom.representative_point(); return rp.x, rp.y, "boundary_point"


def node_index(pos):
    ids = list(pos); return ids, STRtree([Point(*pos[i]) for i in ids])


idx_road = node_index(pos_road); idx_all = node_index(pos_all)


def exits(G, pos, idx, lon, lat, r):
    ids, tree = idx
    ring = r + 4.0
    dlat = (ring + 1.5) / 111.0; dlon = dlat / math.cos(math.radians(lat))
    from shapely.geometry import box
    local = [ids[i] for i in tree.query(box(lon - dlon, lat - dlat, lon + dlon, lat + dlat))]
    H = G.subgraph(local).copy()
    core = [n for n in H if hav(*pos[n], lon, lat) <= r]
    if not core:
        return None
    sink = [n for n in H if hav(*pos[n], lon, lat) >= ring and sink_ok.contains(Point(*pos[n]))]
    if not sink:
        return {"n": 0, "cut": None}
    big = 10 ** 6
    for n in core: H.add_edge("S", n, capacity=big)
    for n in sink: H.add_edge(n, "T", capacity=big)
    val, (A, B) = nx.minimum_cut(H, "S", "T")
    cut = [(u, v) for u in A for v in H[u] if v in B and "S" not in (u, v) and "T" not in (u, v)]
    return {"n": int(round(val)), "cut": cut, "H": H}


rows = []
for _, row in lau.iterrows():
    c = com[row.code]
    lon, lat, src = core_point(row)
    pop = c["population"]
    r = 0.5 if pop < 1000 else 0.8 if pop < 5000 else 1.5
    e1 = exits(G_road, pos_road, idx_road, lon, lat, r)
    e2 = exits(G_all, pos_all, idx_all, lon, lat, r)
    rec = {"code": row.code, "core_lon": round(lon, 5), "core_lat": round(lat, 5), "core_src": src, "core_r_km": r,
           "exits_road": None if e1 is None else min(e1["n"], 9), "exits_with_tracks": None if e2 is None else min(e2["n"], 9),
           "choke_lon": None, "choke_lat": None, "choke_road": ""}
    rec["cuts"] = []
    if e1 and 1 <= e1["n"] <= 2 and e1["cut"]:
        for u, v in e1["cut"][:2]:
            ed = e1["H"][u][v]
            rec["cuts"].append([round(ed["mid"][0], 5), round(ed["mid"][1], 5), ed["ref"] or ed["name"] or "",
                                round(hav(ed["mid"][0], ed["mid"][1], lon, lat), 1)])
        rec["choke_lon"], rec["choke_lat"], rec["choke_road"], rec["choke_km"] = rec["cuts"][0]
    rows.append(rec)

json.dump(rows, open(f"{OUT}/exits.json", "w"), ensure_ascii=False)
import pandas as pd
df = pd.DataFrame(rows).merge(pd.DataFrame(com.values())[["code", "name_en", "district", "population", "risk_band", "wildfire_pct"]], on="code")
df.to_csv(f"{OUT}/community_exits.csv", index=False)
print(df.exits_road.value_counts(dropna=False).sort_index())
print("core source:", df.core_src.value_counts().to_dict())
one = df[df.exits_road == 1]
print("one-exit communities:", len(one), "people:", int(one.population.sum()))
print(one.sort_values("population", ascending=False).head(25)[["name_en", "district", "population", "exits_with_tracks", "choke_road", "choke_km", "risk_band"]].to_string())
