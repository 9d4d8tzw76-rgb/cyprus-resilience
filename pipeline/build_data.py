"""Clean, combine and score open Cyprus resilience data.
Inputs (raw/): lau_cy.geojson, ba_cy.geojson, earthquakes.txt, fire_stations.csv
Outputs (out/): cleaned CSVs, combined table, dashboard JSON.
"""
import json, sys
import numpy as np, pandas as pd, geopandas as gpd
from shapely.geometry import Point

R = sys.argv[1] if len(sys.argv) > 1 else "raw"
O = sys.argv[2] if len(sys.argv) > 2 else "out"
EA = 3035  # metric CRS (ETRS89-LAEA) for distances/areas

DISTRICTS = {"1": ("Lefkosia", "Λευκωσία"), "2": ("Keryneia", "Κερύνεια"),
             "3": ("Ammochostos", "Αμμόχωστος"), "4": ("Larnaka", "Λάρνακα"),
             "5": ("Lemesos", "Λεμεσός"), "6": ("Pafos", "Πάφος")}
# Greek -> Latin (ELOT 743 simplified) for English place names
TR = dict(zip("αβγδεζηθικλμνξοπρσςτυφχψωάέήίόύώϊϋΐΰ",
              ["a","v","g","d","e","z","i","th","i","k","l","m","n","x","o","p","r","s","s","t","y","f","ch","ps","o",
               "a","e","i","i","o","y","o","i","y","i","y"]))
def latin(s):
    for a, b in [("ού", "ou"), ("ου", "ou"), ("Ού", "Ou"), ("Ου", "Ou"), ("αί", "ai"), ("αι", "ai"), ("Αι", "Ai"),
                 ("εί", "ei"), ("ει", "ei"), ("Ει", "Ei"), ("οί", "oi"), ("οι", "oi"), ("Οι", "Oi")]:
        s = s.replace(a, b)
    import re
    unv = "θκξπστφχψ"
    s = re.sub(r"([αεΑΕ])[υύ](?=[%s])" % unv, lambda m: {"α": "af", "ε": "ef", "Α": "Af", "Ε": "Ef"}[m.group(1)], s)
    s = re.sub(r"([αεΑΕ])[υύ]", lambda m: {"α": "av", "ε": "ev", "Α": "Av", "Ε": "Ev"}[m.group(1)], s)
    out = []
    for ch in s:
        lo = ch.lower()
        if lo in TR:
            t = TR[lo]; out.append(t.capitalize() if ch != lo else t)
        else:
            out.append(ch)
    return "".join(out)

# ---------- 1. Communities (Eurostat GISCO LAU 2024) ----------
lau = gpd.read_file(f"{R}/lau_cy.geojson")
lau["code"] = lau.GISCO_ID.str[3:]
lau["district_code"] = lau.code.str[0]
lau["district"] = lau.district_code.map(lambda d: DISTRICTS[d][0])
lau["district_el"] = lau.district_code.map(lambda d: DISTRICTS[d][1])
lau["name_el"] = lau.LAU_NAME.str.replace("o", "ο").str.strip()  # fix Latin 'o' typos inside Greek names
# source writes the accent on capitals as an apostrophe ('Υψωνας) -> restore the tonos (Ύψωνας)
for k, v in {"'Α": "Ά", "'Ε": "Έ", "'Η": "Ή", "'Ι": "Ί", "'Ο": "Ό", "'Υ": "Ύ", "'Ω": "Ώ"}.items():
    lau["name_el"] = lau.name_el.str.replace(k, v)
lau["name_en"] = lau.name_el.map(latin)
lau["population"] = lau.POP_2024.astype("Int64")
lau["area_km2"] = lau.AREA_KM2.round(2)
lau_m = lau.to_crs(EA)
cent = lau_m.representative_point()
lau["lat"] = cent.to_crs(4326).y.round(4); lau["lon"] = cent.to_crs(4326).x.round(4)
# Coverage flag: population figures exist only for government-controlled areas
lau["pop_coverage"] = np.where(lau.district_code == "2", "no data (outside government-controlled area)",
                       np.where(lau.population.fillna(0) == 0, "zero recorded residents", "covered"))

# ---------- 2. Burnt areas (EFFIS RDA, MODIS) ----------
ba = gpd.read_file(f"{R}/ba_cy.geojson")
ba["fire_date"] = pd.to_datetime(ba.FIREDATE, errors="coerce")
ba["year"] = ba.fire_date.dt.year.astype("Int64")
ba["month"] = ba.fire_date.dt.month.astype("Int64")
ba["area_ha_reported"] = pd.to_numeric(ba.AREA_HA, errors="coerce")
ba_m = ba.to_crs(EA)
ba["area_ha_geom"] = (ba_m.area / 1e4).round(1)
ba_clean = ba[["id", "fire_date", "year", "month", "COMMUNE", "area_ha_reported", "area_ha_geom", "PERCNA2K"]].rename(
    columns={"COMMUNE": "commune_el", "PERCNA2K": "pct_natura2000"})
ba_clean["commune_en"] = ba_clean.commune_el.map(latin)
ba_clean.to_csv(f"{O}/burnt_areas_cy_clean.csv", index=False)

# Intersect burn scars with communities -> burnt ha per community per year
inter = gpd.overlay(lau_m[["code", "geometry"]], ba_m[["year", "month", "geometry"]], how="intersection", keep_geom_type=True)
inter["ha"] = inter.area / 1e4
burn_cy = inter.groupby(["code", "year"]).ha.sum().reset_index()

# ---------- 3. Earthquakes (EMSC FDSN; GSD among contributors) ----------
eq = pd.read_csv(f"{R}/earthquakes.txt", sep="|")
eq.columns = [c.strip("#").strip() for c in eq.columns]
eq["time"] = pd.to_datetime(eq.Time, utc=True, errors="coerce")
eq = eq.rename(columns={"Latitude": "lat", "Longitude": "lon", "Depth/km": "depth_km", "Magnitude": "mag", "MagType": "mag_type"})
eq = eq.dropna(subset=["time", "lat", "lon", "mag"]).drop_duplicates(subset=["EventID"])
eq["year"] = eq.time.dt.year
eq[["EventID", "time", "year", "lat", "lon", "depth_km", "mag", "mag_type", "Author", "EventLocationName"]].to_csv(
    f"{O}/earthquakes_cy_clean.csv", index=False)
eqg = gpd.GeoDataFrame(eq, geometry=gpd.points_from_xy(eq.lon, eq.lat), crs=4326).to_crs(EA)
eq3 = eqg[eqg.mag >= 3.0]
RAD = 30_000
cpts = gpd.GeoDataFrame(lau[["code"]], geometry=cent, crs=EA)
j = gpd.sjoin(eq3[["mag", "year", "geometry"]], cpts.assign(geometry=cpts.buffer(RAD)), predicate="within")
seis = j.groupby("code").agg(eq_m3_30km=("mag", "size"), eq_max_mag_30km=("mag", "max")).reset_index()

# ---------- 4. Fire stations (Cyprus Fire Service, via ERATOSTHENES hub) ----------
fs = pd.read_csv(f"{R}/fire_stations.csv")
fs = fs.rename(columns={"CSC_Name": "name_el", "Address": "address", "Latitude": "lat", "Longitude": "lon"})
fs["name_el"] = fs.name_el.str.replace("Πυρoσβεστικός", "Πυροσβεστικός")  # Latin 'o' typo in source
fs["name_en"] = fs.name_el.str.replace("Πυροσβεστικός Σταθμός ", "").map(latin) + " Fire Station"
fs.loc[fs.name_el.str.startswith("Ε.Μ.Α.Κ"), "name_en"] = "EMAK (Disaster Response Unit)"
fsg = gpd.GeoDataFrame(fs, geometry=gpd.points_from_xy(fs.lon, fs.lat), crs=4326)
fsj = gpd.sjoin(fsg.to_crs(EA), lau_m[["code", "district", "geometry"]], predicate="within")
fs = fs.merge(fsj[["name_el", "code", "district"]], on="name_el", how="left")
fs["type"] = np.where(fs.name_el.str.contains("Αεροδρομ"), "Airport", np.where(fs.name_el.str.startswith("Ε.Μ.Α.Κ"), "Disaster unit", "Urban"))
fs["source"] = "Fire Service open list (ERATOSTHENES hub)"
# Rural stations missing from the open file. Names from the published Fire Service station directory
# (cypruspolicenews.com/archives/3313, 3 Aug 2021). Each is placed at its community's centre (approximate).
RURAL = {"Νήσου": "1105", "Παλαιχωρίου": "1310", "Περιστερώνας": "1361", "Ευρύχου": "1411", "Λευκάρων": "4311",
         "Αθηαίνου": "4202", "Πλατρών": "5351", "Πελενδρίου": "5365", "Αγρού": "5366", "Εφταγώνιας": "5138",
         "Πάχνας": "5308", "Κάτω Πύργου": "1457", "Στρουμπιού": "6122", "Κελοκεδάρων": "6210", "Πέγειας": "6133", "Ξυλοφάγου": "4107"}
cc = lau.set_index("code")
rural = pd.DataFrame([{"name_el": f"Πυροσβεστικός Σταθμός {k}", "name_en": f"{cc.loc[v, 'name_en']} Fire Station (rural)",
                       "address": cc.loc[v, "name_el"], "district": cc.loc[v, "district"], "code": v, "lat": cc.loc[v, "lat"], "lon": cc.loc[v, "lon"],
                       "type": "Rural", "source": "Fire Service station directory; location = community centre"} for k, v in RURAL.items()])
fs = pd.concat([fs, rural], ignore_index=True)
fs[["name_el", "name_en", "type", "address", "district", "code", "lat", "lon", "source"]].to_csv(f"{O}/fire_stations_clean.csv", index=False)
fsm = gpd.GeoDataFrame(fs, geometry=gpd.points_from_xy(fs.lon, fs.lat), crs=4326).to_crs(EA)
def hav_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (the equal-area projection stretches distances ~1% at Cyprus)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(a))
def nearest_km(points):
    P = np.array(points, dtype=float)
    return [round(float(hav_km(la, lo, P[:, 0], P[:, 1]).min()), 1) for la, lo in zip(lau.lat, lau.lon)]
lau["km_to_station"] = nearest_km(list(zip(fs.lat, fs.lon)))
# Public general hospitals with A&E (SHSO/OKYPY; UK FCDO list of hospitals in Cyprus). Located at community centre.
HOSP = [("Nicosia General Hospital", "Γενικό Νοσοκομείο Λευκωσίας", "1012"), ("Makarios Hospital (paediatric)", "Μακάρειο Νοσοκομείο", "1012"),
        ("Limassol General Hospital", "Γενικό Νοσοκομείο Λεμεσού", "5022"), ("Larnaca General Hospital", "Γενικό Νοσοκομείο Λάρνακας", "4000"),
        ("Paphos General Hospital", "Γενικό Νοσοκομείο Πάφου", "6000"), ("Famagusta General Hospital", "Γενικό Νοσοκομείο Αμμοχώστου", "3101")]
hosp = pd.DataFrame([{"name_en": a, "name_el": b, "code": c, "district": cc.loc[c, "district"], "lat": cc.loc[c, "lat"], "lon": cc.loc[c, "lon"]} for a, b, c in HOSP])
hosp.to_csv(f"{O}/hospitals_clean.csv", index=False)
hm = gpd.GeoDataFrame(hosp[hosp.name_en.str.contains("General")], geometry=gpd.points_from_xy(hosp.lon, hosp.lat)[hosp.name_en.str.contains("General").values], crs=4326).to_crs(EA)
lau["km_to_hospital"] = nearest_km([(h.lat, h.lon) for h in hosp.itertuples() if "General" in h.name_en])

# ---------- 5. Combined community table ----------
tot = burn_cy.groupby("code").ha.sum().rename("burnt_ha_2016_2026")
last5 = burn_cy[burn_cy.year >= 2022].groupby("code").ha.sum().rename("burnt_ha_2022_2026")
df = lau.drop(columns="geometry").merge(tot, on="code", how="left").merge(last5, on="code", how="left").merge(seis, on="code", how="left")
for c in ["burnt_ha_2016_2026", "burnt_ha_2022_2026", "eq_m3_30km"]:
    df[c] = df[c].fillna(0)
df["burnt_ha_2016_2026"] = df.burnt_ha_2016_2026.round(1); df["burnt_ha_2022_2026"] = df.burnt_ha_2022_2026.round(1)
df["burnt_share_pct"] = (100 * df.burnt_ha_2016_2026 / (df.area_km2 * 100)).clip(upper=100).round(1)
df["eq_m3_30km"] = df.eq_m3_30km.astype(int)

# ---------- 6. Resilience risk score (scored only where residents are recorded) ----------
s = df.pop_coverage == "covered"
def pct(col):
    r = df.loc[s, col].rank(pct=True, method="average"); return r
df.loc[s, "wildfire_pct"] = pct("burnt_share_pct")
df.loc[s & (df.burnt_share_pct == 0), "wildfire_pct"] = 0.0  # no recorded burn = no wildfire hazard points
df.loc[s, "seismic_pct"] = pct("eq_m3_30km")
df.loc[s, "exposure_pct"] = pct("population")
df.loc[s, "response_gap_pct"] = pct("km_to_station")
df["hazard"] = (df.wildfire_pct + df.seismic_pct) / 2
df["risk_score"] = (100 * (0.4 * df.hazard + 0.3 * df.exposure_pct + 0.3 * df.response_gap_pct)).round(1)
df["risk_band"] = pd.cut(df.risk_score, [-1, 40, 55, 70, 101], labels=["Low", "Moderate", "High", "Very high"]).astype(str)
df.loc[~s, "risk_band"] = "Not scored"
for c in ["wildfire_pct", "seismic_pct", "exposure_pct", "response_gap_pct", "hazard"]:
    df[c] = df[c].round(3)
df["rank"] = df.risk_score.rank(ascending=False, method="min").astype("Int64")

cols = ["code", "name_en", "name_el", "district", "district_el", "population", "area_km2", "lat", "lon", "pop_coverage",
        "burnt_ha_2016_2026", "burnt_ha_2022_2026", "burnt_share_pct", "eq_m3_30km", "eq_max_mag_30km", "km_to_station", "km_to_hospital",
        "wildfire_pct", "seismic_pct", "exposure_pct", "response_gap_pct", "hazard", "risk_score", "risk_band", "rank"]
df[cols].sort_values(["rank", "code"]).to_csv(f"{O}/cyprus_resilience_communities.csv", index=False)

# Community x year table (the "keyed by community and year" deliverable)
years = list(range(2016, 2027))
cy = pd.MultiIndex.from_product([df.code, years], names=["code", "year"]).to_frame(index=False)
cy = cy.merge(burn_cy.rename(columns={"ha": "burnt_ha"}), on=["code", "year"], how="left")
eqc = gpd.sjoin(eqg[eqg.mag >= 3][["year", "geometry"]], cpts.assign(geometry=cpts.buffer(RAD)), predicate="within").groupby(["code", "year"]).size().rename("eq_m3_30km").reset_index()
cy = cy.merge(eqc, on=["code", "year"], how="left").fillna({"burnt_ha": 0, "eq_m3_30km": 0})
cy = cy.merge(df[["code", "name_en", "district", "population"]], on="code")
cy["burnt_ha"] = cy.burnt_ha.round(1); cy["eq_m3_30km"] = cy.eq_m3_30km.astype(int)
cy.to_csv(f"{O}/cyprus_community_year.csv", index=False)

# ---------- 7. Dashboard payload ----------
geo = lau[["code", "geometry"]].copy()
geo["geometry"] = geo.geometry.simplify(0.0015, preserve_topology=True)
def rings(g):
    polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
    return [[[round(x, 4), round(y, 4)] for x, y in p.exterior.coords] for p in polys]
feat = {r.code: rings(r.geometry) for r in geo.itertuples()}
comm = df[cols].replace({np.nan: None})
comm["population"] = comm.population.astype(object).where(comm.population.notna(), None)
burn_ym = inter.groupby(["code", "year", "month"]).ha.sum().reset_index()
burn_rows = [[r.code, int(r.year), int(r.month), round(r.ha, 1)] for r in burn_ym.itertuples() if r.ha >= 0.05]
fires = [{"year": int(r.year), "month": int(r.month), "ha": float(r.area_ha_reported), "place": r.COMMUNE, "place_en": latin(r.COMMUNE),
          "lon": round(r.geometry.centroid.x, 4), "lat": round(r.geometry.centroid.y, 4)} for r in ba.itertuples() if pd.notna(r.year)]
land = lau.geometry.union_all()
eq3w = eq[eq.mag >= 3.0].copy()
eq3w["off"] = ~gpd.points_from_xy(eq3w.lon, eq3w.lat).within(land)
quakes = [{"y": int(r.year), "m": float(r.mag), "lat": round(r.lat, 3), "lon": round(r.lon, 3), "d": float(r.depth_km) if pd.notna(r.depth_km) else None, "off": bool(r.off)}
          for r in eq3w.itertuples()]
stations = fs[["name_en", "name_el", "district", "type", "lat", "lon"]].to_dict("records")
hospitals = hosp.to_dict("records")
payload = {"communities": json.loads(comm.to_json(orient="records")), "shapes": feat, "burn": burn_rows, "fires": fires,
           "quakes": quakes, "stations": stations, "hospitals": hospitals,
           "meta": {"eq_last": str(eq.time.max())[:10], "fire_last": str(ba.fire_date.max())[:10], "built": "2026-12-02"}}
json.dump(payload, open(f"{O}/dashboard_data.json", "w"), ensure_ascii=False, separators=(",", ":"))
print("ok", len(df), "communities;", int(s.sum()), "scored;", len(ba), "burn scars;", len(eq), "quakes;", len(fs), "stations")
