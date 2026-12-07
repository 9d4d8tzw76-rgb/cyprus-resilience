"""Build the government-controlled area (OSM relation 3263726) and the British Sovereign Base Areas (3263728) as polygons."""
import sys, osmium, shapely.wkb, json
from shapely.geometry import mapping
PBF, OUT = sys.argv[1], sys.argv[2]
WANT = {3263726: "roc_controlled", 3263728: "sba", 3263909: "buffer_zone"}
wkb = osmium.geom.WKBFactory()
class A(osmium.SimpleHandler):
    def __init__(s): super().__init__(); s.res = {}
    def area(s, a):
        if not a.from_way() and a.orig_id() in WANT:
            s.res[WANT[a.orig_id()]] = shapely.wkb.loads(wkb.create_multipolygon(a), hex=True)
h = A(); h.apply_file(PBF, locations=True)
for k, g in h.res.items():
    print(k, g.geom_type, round(g.area, 4), g.bounds)
json.dump({k: mapping(g) for k, g in h.res.items()}, open(f"{OUT}/areas.json", "w"))
