#!/usr/bin/env python3
"""Fetch live hazard data for Cyprus and write live.json for the dashboard.

Sources
  - Earthquakes: EMSC SeismicPortal FDSN event service (CC BY 4.0). No key needed.
  - Fire hotspots: NASA FIRMS area API (VIIRS + MODIS near real-time). Needs a free MAP_KEY
    in the environment variable FIRMS_MAP_KEY.
  - Fire weather: Open-Meteo forecast API (CC BY 4.0), no key. 72 h of hourly temperature, humidity
    and wind for a grid of points over Cyprus, turned into the Fosberg Fire Weather Index (FFWI).

Each event is matched to the community it falls in (or the nearest one), the people living nearby,
the nearest fire station and the nearest A&E hospital, using data/base.json.

Optional alerts: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to get a message for each new alert.

Standard library only, so it runs anywhere Python 3.9+ is installed.
Usage:  python scripts/fetch_live.py            (live)
        python scripts/fetch_live.py --mock DIR (use DIR/emsc.json, DIR/firms.csv, DIR/openmeteo.json and optional DIR/drone.geojson instead of the internet)
"""
import csv, io, json, math, os, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("BASE_PATH") or os.path.join(ROOT, "data", "base.json")
OUT = os.environ.get("LIVE_OUT") or os.path.join(ROOT, "live.json")
STATE = os.environ.get("STATE_PATH") or os.path.join(ROOT, "state", "alerts_sent.json")

BBOX = {"minlat": 34.0, "maxlat": 36.0, "minlon": 31.5, "maxlon": 35.0}   # same box as the historical catalogue
FIRMS_AREA = "31.9,34.4,34.8,35.8"                                         # west,south,east,north
FIRMS_SOURCES = ["VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "VIIRS_SNPP_NRT", "MODIS_NRT"]
QUAKE_DAYS, FIRE_DAYS = 7, 2
UA = {"User-Agent": "CyprusResiliencePicture/1.0 (open-data demonstrator)"}

# Places that show up as satellite "hotspots" because they are hot all the time.
# Coordinates are approximate: check them against the first weeks of real data and adjust.
INDUSTRIAL = [
    ("Vasilikos power station / cement works", 34.722, 33.312, 2.5),
    ("Dhekelia power station", 34.976, 33.736, 2.0),
    ("Moni power station", 34.713, 33.192, 2.0),
]

# Alert rules (kept simple so a planner can read and change them)
FIRE_ALERT_KM = 5          # fire cluster within this distance of a community with residents
QUAKE_ALERT_MAG = 4.0      # any quake this strong inside the box
QUAKE_NEAR_MAG, QUAKE_NEAR_KM = 3.0, 30   # or this strong within this distance of residents


# ---------------------------------------------------------------- helpers
def km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

def in_ring(lon, lat, ring):
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]; xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside

def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")

def now_utc():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- context from the static data
class Context:
    def __init__(self, base):
        self.comm = [c for c in base["communities"]]
        self.shapes = base["shapes"]
        self.stations = base["stations"]
        self.hospitals = [h for h in base["hospitals"] if "General" in h["name_en"]]

    def locate(self, lat, lon):
        """Community containing the point, else the nearest by centre. Returns (community, km, onland)."""
        for c in self.comm:
            for ring in self.shapes.get(c["code"], []):
                if in_ring(lon, lat, ring):
                    return c, 0.0, True
        best = min(self.comm, key=lambda c: km(lat, lon, c["lat"], c["lon"]))
        return best, round(km(lat, lon, best["lat"], best["lon"]), 1), False

    def nearest(self, items, lat, lon):
        best = min(items, key=lambda s: km(lat, lon, s["lat"], s["lon"]))
        return best, round(km(lat, lon, best["lat"], best["lon"]), 1)

    def around(self, lat, lon, radius):
        near = [(c, km(lat, lon, c["lat"], c["lon"])) for c in self.comm]
        near = [(c, d) for c, d in near if d <= radius and (c.get("population") or 0) > 0]
        near.sort(key=lambda x: x[1])
        return near

    def enrich(self, lat, lon, radius):
        c, dist, onland = self.locate(lat, lon)
        st, st_km = self.nearest(self.stations, lat, lon)
        ho, ho_km = self.nearest(self.hospitals, lat, lon)
        near = self.around(lat, lon, radius)
        return {
            "community_code": c["code"], "community": c["name_en"], "community_el": c["name_el"],
            "district": c["district"], "km_to_community": dist, "onland": onland,
            "radius_km": radius, "pop_within": int(sum(x["population"] for x, _ in near)),
            "communities_within": len(near),
            "high_risk_within": sum(1 for x, _ in near if x.get("risk_band") in ("High", "Very high")),
            "nearby": [{"name": x["name_en"], "name_el": x["name_el"], "km": round(d, 1), "pop": x["population"],
                        "band": x.get("risk_band")} for x, d in near[:5]],
            "station": st["name_en"], "station_el": st["name_el"], "station_km": st_km,
            "hospital": ho["name_en"], "hospital_el": ho["name_el"], "hospital_km": ho_km,
        }


# ---------------------------------------------------------------- earthquakes (EMSC)
def fetch_quakes(mock=None):
    if mock:
        txt = open(os.path.join(mock, "emsc.json"), encoding="utf-8").read(); status = 200
    else:
        start = (now_utc() - timedelta(days=QUAKE_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
        q = dict(BBOX, start=start, format="json", limit=500, orderby="time")
        status, txt = get("https://www.seismicportal.eu/fdsnws/event/1/query?" + urllib.parse.urlencode(q))
    if status == 204 or not txt.strip():
        return []                                   # FDSN "no events" answer
    out = []
    for f in json.loads(txt).get("features", []):
        p = f.get("properties", {}); g = (f.get("geometry") or {}).get("coordinates") or [None, None, None]
        lat = p.get("lat", g[1]); lon = p.get("lon", g[0])
        if lat is None or lon is None or p.get("mag") is None:
            continue
        out.append({"id": "eq-" + str(p.get("unid") or f.get("id")), "time": p.get("time"),
                    "mag": round(float(p["mag"]), 1), "magtype": p.get("magtype"),
                    "depth_km": p.get("depth") if p.get("depth") is not None else (abs(g[2]) if g[2] is not None else None),
                    "lat": round(float(lat), 3), "lon": round(float(lon), 3),
                    "region": p.get("flynn_region"), "source": p.get("auth")})
    return out


# ---------------------------------------------------------------- fire hotspots (NASA FIRMS)
def fetch_hotspots(key, mock=None):
    rows = []
    texts = []
    if mock:
        texts.append(("MOCK", open(os.path.join(mock, "firms.csv"), encoding="utf-8").read()))
    else:
        for src in FIRMS_SOURCES:
            status, txt = get(f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{src}/{FIRMS_AREA}/{FIRE_DAYS}")
            if not txt.lower().startswith("latitude"):
                raise RuntimeError(f"FIRMS {src}: {txt.strip()[:120]}")   # e.g. "Invalid MAP_KEY."
            texts.append((src, txt))
    for src, txt in texts:
        for r in csv.DictReader(io.StringIO(txt)):
            try:
                t = r["acq_time"].zfill(4)
                when = datetime.strptime(r["acq_date"] + t, "%Y-%m-%d%H%M").replace(tzinfo=timezone.utc)
                conf = r.get("confidence", "")
                conf = {"l": "low", "n": "nominal", "h": "high"}.get(conf, conf)
                if conf.isdigit():
                    conf = "low" if int(conf) < 30 else ("high" if int(conf) >= 80 else "nominal")
                rows.append({"lat": float(r["latitude"]), "lon": float(r["longitude"]), "time": when.isoformat(),
                             "conf": conf, "frp": float(r.get("frp") or 0), "sensor": r.get("instrument") or src})
            except (KeyError, ValueError):
                continue
    return rows

def cluster(points, link_km=1.5):
    """Group hotspot pixels that are within link_km of each other into one fire."""
    groups, seen = [], [False] * len(points)
    for i in range(len(points)):
        if seen[i]:
            continue
        stack, members = [i], []
        seen[i] = True
        while stack:
            k = stack.pop(); members.append(points[k])
            for j in range(len(points)):
                if not seen[j] and km(points[k]["lat"], points[k]["lon"], points[j]["lat"], points[j]["lon"]) <= link_km:
                    seen[j] = True; stack.append(j)
        groups.append(members)
    return groups


# ---------------------------------------------------------------- fire weather (Open-Meteo + Fosberg)
def ffwi(t_c, rh, ws_kmh):
    """Fosberg Fire Weather Index (Fosberg 1978): 0-100, from temperature, humidity and wind."""
    if t_c is None or rh is None or ws_kmh is None:
        return None
    T = t_c * 9 / 5 + 32; H = max(0.0, min(100.0, rh)); U = ws_kmh * 0.621371
    if H < 10:
        m = 0.03229 + 0.281073 * H - 0.000578 * H * T
    elif H <= 50:
        m = 2.22749 + 0.160107 * H - 0.01478 * T
    else:
        m = 21.0606 + 0.005565 * H * H - 0.00035 * H * T - 0.483199 * H
    x = m / 30
    eta = 1 - 2 * x + 1.5 * x * x - 0.5 * x ** 3
    return round(max(0.0, min(100.0, eta * math.sqrt(1 + U * U) / 0.3002)), 1)

def weather_grid(ctx, step=0.2):
    """Forecast points every ~20 km that lie within 10 km of a populated community."""
    pts = []
    lat = 34.55
    while lat <= 35.45:
        lon = 32.25
        while lon <= 34.45:
            if any(km(lat, lon, c["lat"], c["lon"]) <= 10 for c in ctx.comm if (c.get("population") or 0) > 0):
                pts.append((round(lat, 2), round(lon, 2)))
            lon += step
        lat += step
    return pts

def fetch_weather(ctx, mock=None):
    pts = weather_grid(ctx)
    if mock:
        data = json.load(open(os.path.join(mock, "openmeteo.json"), encoding="utf-8"))
    else:
        q = {"latitude": ",".join(str(a) for a, _ in pts), "longitude": ",".join(str(b) for _, b in pts),
             "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m",
             "forecast_days": 3, "timezone": "Asia/Nicosia", "wind_speed_unit": "kmh"}
        _, txt = get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q))
        data = json.loads(txt)
    if isinstance(data, dict):
        data = [data]
    out_pts, times = [], None
    for d in data:
        h = d.get("hourly") or {}
        times = times or h.get("time")
        T, RH, WS, WD = (h.get(k) or [] for k in ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m"))
        F = [ffwi(T[i], RH[i], WS[i]) for i in range(len(T))]
        days = {}
        for i, t in enumerate(h.get("time") or []):
            day = t[:10]
            if F[i] is None:
                continue
            cur = days.get(day)
            if cur is None or F[i] > cur["ffwi"]:
                days[day] = {"date": day, "ffwi": F[i], "t": T[i], "rh": RH[i], "ws": WS[i], "wd": WD[i], "hour": t[11:16]}
        out_pts.append({"lat": round(d.get("latitude"), 3), "lon": round(d.get("longitude"), 3),
                        "days": sorted(days.values(), key=lambda x: x["date"]),
                        "f": [round(v) if v is not None else None for v in F],
                        "ws": [round(v, 1) if v is not None else None for v in WS],
                        "wd": [round(v) if v is not None else None for v in WD]})
    return {"times": times or [], "points": out_pts,
            "bands": {"low": 20, "moderate": 35, "high": 50}, "index": "Fosberg Fire Weather Index (indicative)"}


# ---------------------------------------------------------------- drone sightings (optional)
# Set DRONE_FEED_URL to a GeoJSON or CSV feed and/or DRONE_INBOX to a folder where a drone system
# drops .geojson / .json / .csv files. Format: docs/DRONE_DATA_FORMAT.md. Only location, time,
# confidence, source and a short note are read: no images, no video, no personal data.
DRONE_HOURS = 48
CY_BOX = (34.4, 35.8, 32.0, 34.7)   # lat min, lat max, lon min, lon max


def _drone_rows_from_geojson(obj):
    feats = obj.get("features", []) if isinstance(obj, dict) else []
    for f in feats:
        g, p = f.get("geometry") or {}, f.get("properties") or {}
        if g.get("type") != "Point" or len(g.get("coordinates") or []) < 2:
            continue
        lon, lat = g["coordinates"][:2]
        yield {"lat": lat, "lon": lon, **{k: p.get(k) for k in ("id", "time", "confidence", "source", "note")}}


def _drone_rows_from_csv(text):
    for r in csv.DictReader(io.StringIO(text)):
        r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
        yield {k: r.get(k) for k in ("lat", "lon", "id", "time", "confidence", "source", "note")}


def _drone_rows(name, text):
    return list(_drone_rows_from_csv(text) if name.lower().endswith(".csv") else _drone_rows_from_geojson(json.loads(text)))


def fetch_drone(ctx, mock=None):
    url, inbox = os.environ.get("DRONE_FEED_URL", "").strip(), os.environ.get("DRONE_INBOX", "").strip()
    if mock:
        path = os.path.join(mock, "drone.geojson")
        url, inbox = "", ""
        if not os.path.exists(path):
            return None
        rows_mock = _drone_rows("drone.geojson", open(path, encoding="utf-8").read())
    if not mock and not url and not inbox:
        return None
    rows = rows_mock if mock else []
    if url:
        _, txt = get(url)
        rows += _drone_rows(url.split("?")[0], txt)
    if inbox and os.path.isdir(inbox):
        for fn in sorted(os.listdir(inbox)):
            try:
                rows += _drone_rows(fn, open(os.path.join(inbox, fn), encoding="utf-8").read())
            except Exception as e:
                print(f"drone inbox: skipped {fn}: {e}")
    cutoff = now_utc() - timedelta(hours=DRONE_HOURS)
    out, seen = [], set()
    for r in rows:
        try:
            lat, lon = float(r["lat"]), float(r["lon"])
        except (TypeError, ValueError, KeyError):
            continue
        if not (CY_BOX[0] <= lat <= CY_BOX[1] and CY_BOX[2] <= lon <= CY_BOX[3]):
            continue
        try:
            t = datetime.fromisoformat(str(r.get("time") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if t < cutoff and not mock:
            continue
        conf = "confirmed" if str(r.get("confidence") or "").lower().startswith("conf") else "possible"
        sid = str(r.get("id") or f"drone-{t.isoformat()[:16]}-{lat:.3f}-{lon:.3f}")[:80]
        if sid in seen:
            continue
        seen.add(sid)
        d = {"id": sid, "lat": round(lat, 5), "lon": round(lon, 5), "time": t.isoformat(timespec="seconds"),
             "confidence": conf, "source": str(r.get("source") or "Drone")[:60], "note": str(r.get("note") or "")[:200]}
        d.update(ctx.enrich(lat, lon, FIRE_ALERT_KM))
        d["alert"] = d["pop_within"] > 0
        out.append(d)
    return sorted(out, key=lambda d: d["time"], reverse=True)


# ---------------------------------------------------------------- alerts
def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, headers=UA), timeout=20)
        return True
    except Exception as e:                     # never let an alert failure stop the update
        print("Telegram failed:", e)
        return False


def write_atomic(path, text):
    """Write to a temporary file, then swap it in, so the web server never serves a half-written file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def main():
    mock = sys.argv[sys.argv.index("--mock") + 1] if "--mock" in sys.argv else None
    base = json.load(open(BASE, encoding="utf-8"))
    ctx = Context(base)
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        prev = {}
    out = {"checked_at": now_utc().isoformat(timespec="seconds"), "sources": {}, "quakes": [], "fires": [], "hotspots": [], "alerts": []}

    # Earthquakes
    try:
        qs = fetch_quakes(mock)
        for q in qs:
            q.update(ctx.enrich(q["lat"], q["lon"], 30))
            q["alert"] = q["mag"] >= QUAKE_ALERT_MAG or (q["mag"] >= QUAKE_NEAR_MAG and q["pop_within"] > 0)
        out["quakes"] = sorted(qs, key=lambda q: q["time"] or "", reverse=True)
        out["sources"]["emsc"] = {"ok": True, "count": len(qs), "window_days": QUAKE_DAYS}
    except Exception as e:
        out["quakes"] = prev.get("quakes", [])
        out["sources"]["emsc"] = {"ok": False, "error": str(e)[:200], "window_days": QUAKE_DAYS,
                                  "stale_since": (prev.get("sources", {}).get("emsc") or {}).get("ok_at") or prev.get("checked_at")}
    if out["sources"]["emsc"].get("ok"):
        out["sources"]["emsc"]["ok_at"] = out["checked_at"]

    # Fire hotspots
    key = os.environ.get("FIRMS_MAP_KEY", "").strip()
    try:
        if not key and not mock:
            raise RuntimeError("No FIRMS_MAP_KEY set: add it as a repository secret")
        pts = fetch_hotspots(key, mock)
        fires = []
        for g in cluster(pts):
            lat = sum(p["lat"] for p in g) / len(g); lon = sum(p["lon"] for p in g) / len(g)
            times = sorted(p["time"] for p in g)
            ind = next((n for n, a, b, r in INDUSTRIAL if km(lat, lon, a, b) <= r), None)
            confs = {p["conf"] for p in g}
            f = {"id": f"fire-{times[0][:13]}-{lat:.2f}-{lon:.2f}", "lat": round(lat, 4), "lon": round(lon, 4),
                 "first_seen": times[0], "last_seen": times[-1], "pixels": len(g),
                 "max_frp": round(max(p["frp"] for p in g), 1),
                 "confidence": "high" if "high" in confs else ("nominal" if "nominal" in confs else "low"),
                 "sensors": sorted({p["sensor"] for p in g}), "industrial": ind}
            f.update(ctx.enrich(lat, lon, FIRE_ALERT_KM))
            f["alert"] = (ind is None and f["confidence"] != "low" and f["pop_within"] > 0)
            fires.append(f)
        out["fires"] = sorted(fires, key=lambda f: f["last_seen"], reverse=True)
        out["hotspots"] = [[round(p["lat"], 4), round(p["lon"], 4), p["time"], p["conf"], p["frp"]] for p in pts]
        out["sources"]["firms"] = {"ok": True, "count": len(pts), "fires": len(fires), "window_days": FIRE_DAYS, "ok_at": out["checked_at"]}
    except Exception as e:
        out["fires"], out["hotspots"] = prev.get("fires", []), prev.get("hotspots", [])
        out["sources"]["firms"] = {"ok": False, "error": str(e)[:200], "window_days": FIRE_DAYS,
                                   "stale_since": (prev.get("sources", {}).get("firms") or {}).get("ok_at")}

    # Fire weather
    try:
        out["weather"] = fetch_weather(ctx, mock)
        out["sources"]["weather"] = {"ok": True, "points": len(out["weather"]["points"]), "ok_at": out["checked_at"]}
    except Exception as e:
        out["weather"] = prev.get("weather")
        out["sources"]["weather"] = {"ok": False, "error": str(e)[:200],
                                     "stale_since": (prev.get("sources", {}).get("weather") or {}).get("ok_at")}

    # Drone sightings (only when a feed or inbox is configured)
    try:
        dr = fetch_drone(ctx, mock)
        if dr is not None:
            out["drone"] = dr
            out["sources"]["drone"] = {"ok": True, "count": len(dr), "ok_at": out["checked_at"]}
    except Exception as e:
        out["drone"] = prev.get("drone", [])
        out["sources"]["drone"] = {"ok": False, "error": str(e)[:200], "stale_since": (prev.get("sources", {}).get("drone") or {}).get("ok_at")}

    # Alerts (new ones only are messaged)
    try:
        sent = set(json.load(open(STATE, encoding="utf-8")))
    except Exception:
        sent = set()
    for f in out["fires"]:
        if f["alert"]:
            out["alerts"].append({"id": f["id"], "type": "fire", "time": f["last_seen"],
                "en": f"Fire hotspot near {f['community']} ({f['district']}): {f['pop_within']:,} residents within {FIRE_ALERT_KM} km. Nearest station {f['station']} ({f['station_km']} km).",
                "el": f"Εστία πυρκαγιάς κοντά σε {f['community_el']}: {f['pop_within']:,} κάτοικοι σε {FIRE_ALERT_KM} χλμ. Πλησιέστερος σταθμός {f['station_el']} ({f['station_km']} χλμ.)."})
    for q in out["quakes"]:
        if q["alert"]:
            where = f"near {q['community']}" if q["onland"] or q["km_to_community"] < 15 else f"{q['km_to_community']} km from {q['community']}"
            out["alerts"].append({"id": q["id"], "type": "quake", "time": q["time"],
                "en": f"M{q['mag']} earthquake {where}: {q['pop_within']:,} residents within 30 km.",
                "el": f"Σεισμός {q['mag']} κοντά σε {q['community_el']}: {q['pop_within']:,} κάτοικοι σε 30 χλμ."})
    for d in out.get("drone", []):
        if d["alert"]:
            out["alerts"].append({"id": d["id"], "type": "drone", "time": d["time"],
                "en": f"Drone sighting ({d['confidence']}) near {d['community']} ({d['district']}) from {d['source']}: {d['pop_within']:,} residents within {FIRE_ALERT_KM} km. Nearest station {d['station']} ({d['station_km']} km).",
                "el": f"Εντοπισμός από drone ({'επιβεβαιωμένος' if d['confidence'] == 'confirmed' else 'πιθανός'}) κοντά σε {d['community_el']}: {d['pop_within']:,} κάτοικοι σε {FIRE_ALERT_KM} χλμ. Πλησιέστερος σταθμός {d['station_el']} ({d['station_km']} χλμ.)."})
    out["alerts"].sort(key=lambda a: a["time"] or "", reverse=True)
    for a in out["alerts"]:
        if a["id"] not in sent and not mock:
            telegram("Cyprus Resilience Picture\n" + a["en"] + "\nNot an official warning. Emergency: 112")
            sent.add(a["id"])
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    write_atomic(STATE, json.dumps(sorted(sent)[-2000:]))
    write_atomic(OUT, json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    s = out["sources"]
    print(f"checked {out['checked_at']} | quakes: {s['emsc'].get('ok')} | fires: {s['firms'].get('ok')} | weather: {s['weather'].get('ok')} | alerts: {len(out['alerts'])}")


if __name__ == "__main__":
    main()
