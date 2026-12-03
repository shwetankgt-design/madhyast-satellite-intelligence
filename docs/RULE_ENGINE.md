# Rule engine guide

Everything about rules is configurable through the API. No code change or deployment is needed. The engine
works for any region and any crop. Rules belong to a **programme** (a set of regions × crops), and each
programme has its own live rule set and its own approvals. See
[ONBOARDING_A_REGION_AND_CROP.md](ONBOARDING_A_REGION_AND_CROP.md).

| What you can change | Where |
|---|---|
| Where and what: regions, crops, crop calendars, programmes | `PUT /v1/regions/{code}`, `PUT /v1/crops/{code}`, `PUT /v1/crops/{code}/calendars/{region}`, `POST /v1/programmes` |
| Add, edit or delete a rule; change thresholds, windows, crop stages, crops, regions, areas, actions | `PUT /v1/rule-sets/{id}/rules/{code}` on a draft |
| Start a new programme's rules | template `generic` or `arecanut`, or clone any rule set |
| Engine settings: baseline period, cohort fields, minimum cohort size, canopy guard, weather lag | `PUT /v1/rule-sets/{id}/engine` |
| Index formulas (band maths) | `PUT /v1/indices/{code}` |
| When jobs run | `PATCH /v1/schedules/{name}` |
| What the builder UI can offer (metrics, operators, attributes, JSON Schema) | `GET /v1/rules/catalogue` |

## Lifecycle of a change

```mermaid
stateDiagram-v2
  [*] --> draft: POST /rule-sets (programme + clone of live / template)
  draft --> draft: edit rules / engine
  draft --> in_review: submit (must validate)
  in_review --> draft: any reviewer rejects (comment required)
  in_review --> approved: 2 approvals, not author or submitter
  approved --> live: activate (previous live set retired atomically)
  live --> retired: another set activated
  retired --> live: rollback
```

Before submitting:

- `POST /v1/rule-sets/{id}/simulate` with `{"start", "end"}` backtests the draft side by side with the live set,
  showing firings, farms, overlap, and precision/recall against LRP field checks.
- `POST /v1/rules/test` runs one rule on one farm and one date and returns the full explanation.

## Anatomy of a rule

```json
{
  "code": "R-KOL-02",
  "name": "Koleroga risk",
  "category": "disease",
  "severity": 3,
  "scope": {"stages": ["monsoon"], "max_data_age_days": 20, "min_valid_fraction": 0.6},
  "when": {"all": [
    {"metric": "index.delta", "index": "NDRE", "window_days": 10, "op": "<=", "value": -0.06,
     "label": "NDRE change over 10 days"},
    {"metric": "weather.count_days", "field": "rh_mean", "cmp_op": ">", "cmp_value": 90,
     "window_days": 10, "op": ">=", "value": 3, "label": "Days with humidity above 90%"}
  ]},
  "fallback": {"after_data_age_days": 15, "confidence": "low",
               "when": {"all": [ "...weather-only conditions..." ]}},
  "action": {"title": "Koleroga protection spray", "advice": "...", "priority": "high", "due_days": 2,
             "channels": ["lrp_app", "whatsapp_lrp"]},
  "lifecycle": {"cooldown_days": 10, "clear_after_evaluations": 2, "expire_after_days": 21,
                "escalate_after_occurrences": 2}
}
```

| Block | Meaning |
|---|---|
| `scope` | When and where the rule runs: `crops`, `regions`, `areas` (admin names at any level), `stages` (from the crop calendar), `months`, farm tiers, a farm pre-condition (`require`), minimum clear-pixel share, maximum data age |
| `when` | Condition tree. `all`, `any`, `not`, nested to any depth |
| `fallback` | Used when optical data is older than N days (monsoon cloud). Fires at lower confidence |
| `action` | Alert title, advice, priority, due date, channels |
| `lifecycle` | Cooldown after close, auto-clear after N clear runs (or `clear_when`), expiry, escalation |

Add `"persist": 3` to any `index.*` condition to require it on the 3 latest usable images in a row.

## Metric catalogue

| Metric | Parameters | Value |
|---|---|---|
| `index.value` | index, stat | Latest value (stat: mean, median, p10, p90, min, max) |
| `index.delta` | index, stat, window_days, tolerance_days | Latest minus the image nearest to N days earlier |
| `index.z_self` | index, stat | SDs from the farm's own normal for this season period |
| `index.z_cohort` | index, stat | SDs from similar farms on the same image date (leave-one-out) |
| `index.slope` | index, stat, window_days | Trend per 30 days |
| `weather.sum` / `weather.mean` | field, window_days | Rain (mm), humidity (%), temperature (°C) |
| `weather.count_days` | field, cmp_op, cmp_value, window_days | Days meeting a comparison |
| `weather.dry_spell` | threshold_mm | Consecutive days with rain below threshold |
| `farm.attr` | field | crop, crop_type, region, country, organisation, irrigated, intercrops, area_ha, area_acres, density_per_ha, tier, canopy_ndvi, canopy_below_crop_min, any admin level by its local name (district, taluk, county, municipality…), admin1…admin5, and `custom.<key>` for any field in the farm record |
| `data.age_days` | collection | Days since last clear image |
| `data.valid_obs` | window_days, collection | Clear images in window |
| `calendar.month` | none | Month of evaluation |
| `calendar.stage` | none | Current crop stage(s) of the farm's crop in its region |

Operators: `<  <=  >  >=  ==  !=  between  in  not_in`.

## Indices (editable)

NDVI, NDRE, GNDVI, NDMI, NDWI and FVC come from Sentinel-2. VH_DB and RVI come from Sentinel-1 radar. New
indices are added with band maths over canonical band names (`B03 B04 B05 B08 B8A B11 B12`, `vv vh`) and the
functions `clip sqrt log10 log abs exp minimum maximum`.

## Engine settings per rule set

`cohort_fields` controls who counts as a "similar farm". The default is region + crop + irrigation; the
arecanut programme uses taluk + irrigation.

The canopy guard pauses crop rules where the mapped spot shows no crop. It works in one of two ways:
- `min_canopy_ndvi`: one fixed threshold for the whole set, or
- `use_crop_canopy_threshold`: each crop's own threshold from the crop library.

New engine settings always default to "off", so existing approved sets never change behaviour.

## Arecanut rules (v2026.4, live)

| Code | Detects | Logic |
|---|---|---|
| R-KOL-02 | Koleroga risk | NDRE drop ≥ 0.06 in 10 days and ≥ 3 days RH > 90%, stage `monsoon`; weather-only fallback when cloudy |
| R-NUT-01 | Nitrogen stress | GNDVI z vs similar farms ≤ −1.5 on 3 images in a row, stages `fertiliser_window_1/2` |
| R-WAT-03 | Water stress | NDMI z (own normal or similar farms) ≤ −1.5 and ≥ 10 dry days, stages `post_monsoon`, `dry_season` |
| R-DRN-04 | Waterlogging | NDWI z ≥ 1.5 or +0.1 in 10 days, and ≥ 200 mm rain in 10 days, stages `monsoon`, `post_monsoon` |
| R-YLD-05 | Yellow leaf disease suspected | GNDVI trend ≤ −0.03/30 days over 90 days and NDRE z ≤ −1 on 3 images |
| R-HRV-06 | Late harvest (proxy) | NDVI z ≥ 1 vs similar farms on 2 images, stage `harvest`, polygon farms only |
| R-DQ-01 | No clear image | ≥ 25 days without a usable image |
| R-DQ-02 | No areca canopy at mapped spot | Median NDVI of clear images < 0.45; crop rules paused for the farm |

A simulation over Oct–Nov 2026 showed v2026.4 (stages) fires exactly like v2026.3 (months).

## Generic template (any crop)

R-VEG-01 below own normal · R-VEG-02 below similar fields · R-VEG-03 sudden canopy loss · R-WAT-01 moisture
stress · R-DRN-01 waterlogging · R-DQ-01 no clear image · R-DQ-02 crop not visible at mapped location.

Thresholds are starting points. Re-validate them every year before the monsoon using
`GET /v1/calibration` (precision and recall per rule per month).
