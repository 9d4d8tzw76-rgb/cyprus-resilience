# Drone sighting data format

How a drone system, or a control-room operator, sends fire sightings to the Cyprus Resilience Picture.

## What we take, and what we never take

We take only five things: **location, time, how sure, source and a short note**.

We never take images, video, flight tracks or anything about people. The dashboard needs only the point where the fire is.

## Three ways to send sightings

| Way | Who it suits | What happens |
|---|---|---|
| **Type it in** | A pilot on the radio or phone to the control room | The operator opens the **Drone** tab, types the coordinates (or pastes a Google Maps link) and presses *Check and open as incident*. |
| **Load a file** | Sightings exported after a flight | The operator chooses *Load file* in the **Drone** tab. Formats: GeoJSON or CSV, as below. |
| **Automatic feed** | A drone system that can publish data | The system either publishes a feed address (`DRONE_FEED_URL`) or copies files into the server's `drone_inbox` folder. The server checks for new sightings on every update cycle (15 minutes by default). |

## GeoJSON (preferred)

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "geometry": { "type": "Point", "coordinates": [32.4985, 34.8177] },
      "properties": {
        "id": "FD2-2027-07-14-1342",
        "time": "2027-07-14T13:42:00+03:00",
        "confidence": "confirmed",
        "source": "Forestry drone 2",
        "note": "Smoke column, light wind from NW"
      }
    }
  ]
}
```

GeoJSON coordinates are **longitude first, then latitude**, which is the standard order.

## CSV

```
lat,lon,time,confidence,source,note
34.8177,32.4985,2027-07-14T13:42:00+03:00,confirmed,Forestry drone 2,Smoke column
```

## Fields

| Field | Required | Meaning |
|---|---|---|
| location | yes | WGS84 latitude and longitude, in decimal degrees |
| `time` | yes | When the fire was seen. ISO 8601 with a time zone, for example `2027-07-14T13:42:00+03:00`. |
| `confidence` | no | `confirmed` (the pilot saw fire) or `possible` (smoke or heat to check). Default: `possible`. |
| `source` | no | Which drone or team, at most 60 characters. Default: `Drone`. |
| `id` | no | A unique ID from the drone system, at most 80 characters. Repeats are ignored. |
| `note` | no | Free text, at most 200 characters. Do not include names or personal details. |

## Checks the server applies

- **Location:** points outside Cyprus (latitude 34.4–35.8, longitude 32.0–34.7) are rejected.
- **Time:** sightings older than 48 hours, or with an unreadable time, are skipped.
- **Bad files:** a broken file is skipped and logged. It never stops the rest of the update.
- **Alerts:** every sighting within 5 km of a community with residents becomes an alert. It is sent to Telegram too, if Telegram is set up.

## What the dashboard does with each sighting

1. **Cross-checks it.** It looks for a NASA satellite hotspot within 2 km and 6 hours, and checks whether the point is near a known industrial heat source (Vasilikos, Dhekelia or Moni), in the sea, or outside the government-controlled area. It also checks whether another sighting has probably already reported the same fire. The verdict is one of: *Confirmed by satellite*, *Check before dispatch* or *Not yet seen by satellite*.
2. **Opens it as an incident.** The dashboard draws the wind-based danger zones and names the communities to evacuate first. It warns when every paved road out of a village runs through a danger zone. It then lists the nearest fire stations and reception towns, and drafts the public warning in Greek and English.
