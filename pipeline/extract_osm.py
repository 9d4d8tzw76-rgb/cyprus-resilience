"""Extract drivable roads, place nodes and critical-infrastructure sites from the Cyprus OSM extract.
Usage: python3 -I extract_osm.py cyprus.osm.pbf OUTDIR
"""
import json, sys
import osmium

PBF, OUT = sys.argv[1], sys.argv[2]
DRIVE = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
         "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link", "road"}
TRACK = {"track"}


def centroid(coords):
    xs = [c[0] for c in coords]; ys = [c[1] for c in coords]
    return [sum(xs) / len(xs), sum(ys) / len(ys)]


class H(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.roads, self.tracks, self.places, self.sites = [], [], [], []

    def _site(self, kind, tags, lonlat, osm_id):
        self.sites.append({"kind": kind, "id": osm_id, "lon": round(lonlat[0], 5), "lat": round(lonlat[1], 5),
                           "tags": {tg.k: tg.v for tg in tags}})

    def classify(self, tags):
        t = {tg.k: tg.v for tg in tags}
        txt = " ".join(t.values()).lower()
        if t.get("power") in ("plant",):
            return "power_plant"
        if t.get("power") == "substation":
            return "substation"
        if "desal" in txt or "αφαλάτ" in txt or t.get("water_works") == "desalination" or t.get("man_made") == "desalination_plant":
            return "desal"
        if t.get("man_made") == "water_works" or t.get("man_made") == "wastewater_plant":
            return "water_works"
        return None

    def node(self, n):
        t = n.tags
        if "place" in t and t["place"] in ("city", "town", "village", "hamlet", "suburb", "neighbourhood", "isolated_dwelling", "locality"):
            self.places.append({"id": n.id, "place": t["place"], "name": t.get("name", ""), "name_en": t.get("name:en", ""),
                                "name_el": t.get("name:el", ""), "lon": n.location.lon, "lat": n.location.lat})
        k = self.classify(t)
        if k:
            self._site(k, t, (n.location.lon, n.location.lat), f"n{n.id}")

    def way(self, w):
        t = w.tags
        hw = t.get("highway")
        try:
            coords = [(nd.lon, nd.lat) for nd in w.nodes]
            refs = [nd.ref for nd in w.nodes]
        except osmium.InvalidLocationError:
            return
        if hw in DRIVE or hw in TRACK:
            if t.get("access") in ("no", "private") or t.get("motor_vehicle") in ("no", "private"):
                return
            rec = {"id": w.id, "hw": hw, "name": t.get("name:en") or t.get("name", ""), "ref": t.get("ref", ""),
                   "oneway": t.get("oneway", ""), "surface": t.get("surface", ""), "tracktype": t.get("tracktype", ""), "refs": refs, "xy": [[round(a, 6), round(b, 6)] for a, b in coords]}
            (self.roads if hw in DRIVE else self.tracks).append(rec)
            return
        k = self.classify(t)
        if k and len(coords) > 0:
            self._site(k, t, centroid(coords), f"w{w.id}")

    def area(self, a):
        pass


h = H()
h.apply_file(PBF, locations=True)
json.dump(h.roads, open(f"{OUT}/roads.json", "w"))
json.dump(h.tracks, open(f"{OUT}/tracks.json", "w"))
json.dump(h.places, open(f"{OUT}/places.json", "w"), ensure_ascii=False)
json.dump(h.sites, open(f"{OUT}/sites.json", "w"), ensure_ascii=False, indent=0)
print(len(h.roads), "road ways;", len(h.tracks), "tracks;", len(h.places), "places;", len(h.sites), "sites")
