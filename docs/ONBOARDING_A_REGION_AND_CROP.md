# Onboarding any region and any crop

Nothing in the platform is tied to Shivamogga or arecanut:
- Sentinel-1/2 imagery and NASA POWER weather are global.
- Areas and distances are computed in the local UTM zone of each farm.
- Seasons come from crop calendars, which can be set per region and handle both hemispheres.
- Admin levels use local names: taluk, county, municipio and so on.

Example: monitoring coffee in Sul de Minas, Brazil, alongside arecanut in India. Every step is an API call
and is recorded in the audit log.

## 1. Region: where

```http
PUT /v1/regions/sul-de-minas
{
  "name": "Sul de Minas", "country": "BR", "timezone": "America/Sao_Paulo",
  "geometry": {"type": "Polygon", "coordinates": [[[-46.5,-22.0],[-45.0,-22.0],[-45.0,-21.0],[-46.5,-21.0],[-46.5,-22.0]]]},
  "collections": ["sentinel-2-l2a", "sentinel-1-rtc"],
  "max_cloud_pct": 80,
  "admin_levels": ["state", "municipality"]
}
```

- Any Polygon or MultiPolygon in lon/lat is accepted, up to 30° across and 4 million km².
- A region that crosses the date line must be split into two.
- Imagery is searched only in the 1° grid cells that contain monitored farms.

## 2. Crop: what

The crop library ships with 13 crops: arecanut, coconut, coffee, tea, rubber, oil palm, banana, sugarcane,
rice, wheat, maize, soybean and cotton. Add others with:

```http
PUT /v1/crops/cocoa
{"name": "Cocoa", "scientific_name": "Theobroma cacao", "crop_type": "perennial", "canopy_ndvi_min": 0.5}
```

`canopy_ndvi_min` drives the location check: a farm whose clear images show less canopy than this is
flagged for GPS verification. Leave it null for annual crops, which are bare soil between seasons.

## 3. Crop calendar: when

```http
PUT /v1/crops/coffee/calendars/sul-de-minas
{"stages": [
  {"name": "flowering",   "start": "09-01", "end": "11-30"},
  {"name": "fruit_fill",  "start": "12-01", "end": "04-30"},
  {"name": "harvest",     "start": "05-01", "end": "09-30"},
  {"name": "dry_season",  "start": "05-01", "end": "09-30"}
]}
```

- Stages may overlap and may wrap the year end (for example `11-01` to `02-28`).
- Use `/calendars/default` for a crop-wide fallback calendar.

## 4. Programme: regions × crops, with its own rules and approvals

```http
POST /v1/programmes
{"code": "coffee-minas", "name": "Coffee, Sul de Minas", "regions": ["sul-de-minas"], "crops": ["coffee"],
 "template": "generic"}
```

This creates a **draft** rule set, from either:
- the `generic` template: crop-agnostic rules for vegetation drop vs own normal and vs similar fields,
  sudden canopy loss, moisture stress, waterlogging, data gap and location check; or
- `"clone_from_rule_set": <id>`, a copy of any existing rule set.

Edit the draft, simulate it, then submit. It needs two approvals before it is activated. Each programme has
its own live rule set, so changing one never affects another.

## 5. Farms

```http
POST /v1/farms/import            (or: madhyast-sat import-farms farms.geojson)
{"type": "FeatureCollection", "features": [
  {"type": "Feature",
   "geometry": {"type": "Polygon", "coordinates": [[...walked boundary...]]},
   "properties": {
     "external_id": "BR-MG-000123", "farmer_name": "...", "crop": "coffee",
     "area_ha": 4.2, "irrigated": false, "organisation": "Cooxupé",
     "admin": [{"level_name": "state", "name": "Minas Gerais"}, {"level_name": "municipality", "name": "Varginha"}],
     "attrs": {"variety": "Catuai", "planting_year": 2015}
   }}
]}
```

| Rule | Behaviour |
|---|---|
| Polygon geometry | Treated as a walked boundary and checked against FR-GIS-04 (auto-close gaps ≤ 25 m, repair GPS jitter, reject real self-crossings) |
| Point geometry | Treated as a GPS pin and monitored as a lower-confidence circular footprint |
| `region` property | Optional. If omitted, it is detected from the farm's location |
| `attrs` | Every key becomes a rule attribute: `custom.variety`, `custom.planting_year`, … |
| Limits | Up to 20,000 features per call; bad features are reported one by one and do not block the rest |

## 6. Rules in local vocabulary

```json
{"code": "R-FLW-01", "name": "Weak flowering", "category": "other", "severity": 2,
 "scope": {"crops": ["coffee"], "stages": ["flowering"], "areas": ["Varginha", "Três Pontas"]},
 "when": {"all": [
   {"metric": "index.z_cohort", "index": "NDVI", "op": "<=", "value": -1.5, "persist": 2},
   {"metric": "farm.attr", "field": "custom.variety", "op": "in", "value": ["Catuai", "Mundo Novo"]},
   {"metric": "farm.attr", "field": "municipality", "op": "!=", "value": "Lavras"}
 ]},
 "action": {"title": "Check flowering", "advice": "...", "priority": "medium"}}
```

## 7. People

Field officers' territories can be set by region codes or by admin area names at any level:

```http
PATCH /v1/users/42
{"roles": ["field_officer"], "territory": {"regions": ["sul-de-minas"], "areas": ["Varginha"]}}
```

New alerts go to the least-loaded officer whose territory covers the farm.

## 8. Run

Nothing else to do. The scheduler ingests every enabled region, processes scenes, fetches weather for each
farm's 0.5° cell, and evaluates every live programme. To trigger by hand:

- `POST /v1/pipeline/ingest {"region": "sul-de-minas"}`
- `POST /v1/pipeline/evaluate {"programme": "coffee-minas"}`

## Limits to know

- **Weather:** NASA POWER's 0.5° grid is coarse for mountains. Add a finer provider per region when needed;
  `weather_provider` is already a per-region setting.
- **Southern hemisphere baselines:** these are day-of-year bins of each farm's own history, so they need no
  change.
- **Very cloudy regions** (humid tropics in the wet season): rely on the Sentinel-1 radar indices and
  weather-only fallbacks, as the Koleroga rule does.
