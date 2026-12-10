# Cyprus Resilience Picture: live version

A dashboard of wildfire, earthquake and response-gap risk for every community in Cyprus. It updates itself every 15 minutes with new earthquakes (EMSC), satellite fire hotspots (NASA FIRMS) and a three-day fire-weather forecast (Open-Meteo).

**Planning tools (right of the map):**
- **Incident:** place a fire on the map or start from a live hotspot. Wind-aware zones show the communities to evacuate first and those to prepare, plus reception towns upwind and the nearest stations and A&E. One click gives a printable **situation report** and a **public warning draft** in Greek and English, sized for SMS. The tool never sends anything.
- **Coverage:** add temporary or seasonal posts, or mark stations unavailable, and see who gains or loses cover (10 km straight-line).
- **Fire weather:** the Fosberg fire weather index for every community, for today and the next two days, with the high-risk communities to pre-position near.
- **Earthquake shaking:** click a live earthquake to map estimated shaking by community (Allen, Wald & Worden 2012 intensity equation, an indicative guide).

> **Not an official warning system.** It uses public data and can lag hours behind real events. In an emergency call **112**.

---

## Setup (about 20 minutes, no coding)

### 1. Get a free NASA FIRMS key
1. Go to https://firms.modaps.eosdis.nasa.gov/api/map_key/
2. Enter your email address. The key (a long string of letters and numbers) arrives by email.

### 2. Create a GitHub account and a repository
1. Sign up at https://github.com (free).
2. Click **New repository**. Name it something like `cyprus-resilience`, set it to **Public**, and click **Create repository**.
3. On the empty repository page, click **uploading an existing file**. Drag in **everything inside this folder**, including the hidden `.github` folder, then click **Commit changes**.
   - On a Mac, press `Cmd + Shift + .` in Finder to show the hidden `.github` folder. On Windows, turn on *View › Hidden items*.
   - If the browser won't upload the folder, create the file by hand: **Add file › Create new file**, name it `.github/workflows/update-live.yml`, and paste in the contents of that file.

### 3. Add your key as a secret
1. In the repository, go to **Settings › Secrets and variables › Actions › New repository secret**.
2. Name: `FIRMS_MAP_KEY`. Value: your key from step 1. Click **Add secret**.

### 4. Turn on the website
1. Go to **Settings › Pages**.
2. Under **Build and deployment › Source**, choose **GitHub Actions**.

### 5. Run it the first time
1. Go to the **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Click **Update live data and publish site**, then **Run workflow**.
3. After 1–2 minutes it turns green. Your site is at `https://<your-username>.github.io/cyprus-resilience/`.

After that it runs on its own every 15 minutes.

### 6. Optional: Telegram alerts on your phone
1. In Telegram, message **@BotFather**, send `/newbot` and follow the steps. Copy the **token** it gives you.
2. Send any message to your new bot. Then open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and copy the number after `"chat":{"id":`.
3. Add two more secrets (as in step 3): `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.

You'll then get one message per new alert.

---

## What counts as an alert
Change these in `scripts/fetch_live.py`, near the top:
- **Fire:** a hotspot cluster (not low confidence, not a known industrial site) within **5 km** of a community with residents.
- **Earthquake:** **M4.0+** anywhere in the box around Cyprus, or **M3.0+** within **30 km** of a community with residents.

## Things to check in the first weeks
- **Industrial heat sources.** Power stations and cement works show up as permanent "fires". Three are pre-marked (Vasilikos, Dhekelia, Moni) with **approximate** coordinates. If any other spot shows up every day, add it to the `INDUSTRIAL` list.
- **Is it still running?** The Live panel shows "checked X min ago". If that's more than an hour, open the **Actions** tab to see the error. GitHub can pause schedules in repositories that see no activity for a long time. If that happens, click **Enable workflow**.
- **Fire-weather bands are indicative.** The Fosberg index cut-offs (20 / 35 / 50) are a starting point. Compare them with the Forestry Department's daily alert level over a season and adjust.
- **Source outages.** If EMSC, FIRMS or Open-Meteo is down, the panel says "unavailable" and keeps the last good data. Nothing breaks.

## How it works
| File | What it does |
|---|---|
| `index.html` | The dashboard. Loads `live.json` and checks again every 5 minutes |
| `live.json` | Latest live data, rewritten by the script every 15 minutes |
| `scripts/fetch_live.py` | Downloads earthquakes and hotspots, and matches each to the nearest community, station and hospital |
| `data/base.json` | The static base: communities, boundaries, risk scores, stations, hospitals |
| `state/alerts_sent.json` | Remembers which alerts were already sent, so you aren't messaged twice |
| `.github/workflows/update-live.yml` | The 15-minute schedule and website publishing |
| `pipeline/` | Scripts that rebuild the base data from the raw sources |
| `data/exits.json`, `data/community_exits.csv` | Paved routes out of every community, with the single road each one depends on (from OpenStreetMap) |
| `tests/` | **Made-up** sample data (earthquakes, hotspots, weather) for checking the script: `python scripts/fetch_live.py --mock tests` |

## Ways out and the power–water cascade
**Ways out** (map layer and tool tab) counts how many separate paved roads lead out of each village, using OpenStreetMap roads inside the government-controlled area and the Bases. A ✕ on the map marks the one road a single-route village depends on. When you place an incident, the tool warns if every paved route out of a village passes through a danger zone.

**Cascade** (tool tab) lets you switch off a power station or desalination plant and shows what follows: the electricity shortfall, how many people would face rotating cuts, and how much drinking water each network loses. "Replay 2011" switches off Vasilikos. Every figure is from a public source and can be edited under *Assumptions*.

These are calculated once, not live. To refresh them with a newer OpenStreetMap file (download `cyprus-latest.osm.pbf` from download.geofabrik.de):
```
python3 -I pipeline/extract_osm.py cyprus-latest.osm.pbf osm/
python3 -I pipeline/extract_areas.py cyprus-latest.osm.pbf osm/
python3 -I pipeline/compute_exits.py osm/ lau_cy.geojson out/dashboard_data.json osm/
python3 -I pipeline/add_infra.py out/ osm/exits.json pipeline/infra_config.json
python3 -I pipeline/assemble.py out/ pipeline/template_live.html index.html
```

## Drone sightings and the patrol plan
**Drone** tab: a pilot or control-room operator types in a fire sighting (or loads a GeoJSON/CSV file). The dashboard cross-checks it against NASA satellite hotspots and known industrial heat sources, then opens it as a full incident with danger zones, ways-out warnings, nearest stations and a draft public warning. A drone system can also send sightings automatically: add a repository secret `DRONE_FEED_URL` pointing at its GeoJSON or CSV feed. The format is described in `docs/DRONE_DATA_FORMAT.md`. Only location, time, confidence, source and a short note are read.

**Patrol plan** tab: ranks communities for the chosen forecast day by fire weather, past burns, residents, distance from a fire station and roads out. It groups the top ones into numbered patrol areas with the best time window. The plan downloads as KML or GeoJSON.

## Data sources and credits
- Earthquakes: EMSC-CSEM SeismicPortal, https://www.seismicportal.eu (CC BY 4.0)
- Fire hotspots: NASA FIRMS, part of NASA's LANCE, https://earthdata.nasa.gov/firms
- Weather forecast: Open-Meteo, https://open-meteo.com (CC BY 4.0). Fire weather index: Fosberg (1978)
- Shaking estimate: intensity prediction equation of Allen, Wald & Worden (2012), hypocentral form
- Burnt areas: EFFIS / Copernicus Emergency Management Service, © European Union (CC BY 4.0)
- Communities and population: Eurostat GISCO LAU 2024, © EuroGeographics for the administrative boundaries
- Fire stations: Cyprus Fire Service. Hospitals: OKYPY (State Health Services Organisation)
- Roads and plant positions: © OpenStreetMap contributors, Open Database License 1.0 (Geofabrik extract)
- Power stations: EAC. Demand and availability: Cyprus TSO figures as reported in the press. Desalination: Water Development Department, EAC and press reports (each figure's source is listed in the dashboard)

Only open, unclassified data. No personal data. Nobody is identified, tracked or targeted.
