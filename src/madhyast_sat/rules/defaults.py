"""Seed content: index definitions, a crop library, the Shivamogga region with its arecanut calendar, and the
arecanut rule pack. After seeding, everything is edited through the API (draft -> review -> two approvals -> live).
Nothing here is required: a deployment for another country or crop configures its own regions, crops, calendars
and programmes through the API and starts from the generic template."""

S2 = "sentinel-2-l2a"
S1 = "sentinel-1-rtc"

INDEX_DEFINITIONS = [
    {"code": "NDVI", "name": "Normalised Difference Vegetation Index", "collection": S2,
     "expression": "(B08 - B04) / (B08 + B04)", "valid_min": -1, "valid_max": 1,
     "description": "Overall canopy vigour."},
    {"code": "NDRE", "name": "Normalised Difference Red Edge", "collection": S2,
     "expression": "(B08 - B05) / (B08 + B05)", "valid_min": -1, "valid_max": 1,
     "description": "Chlorophyll in the crown; reacts early to disease such as Koleroga."},
    {"code": "GNDVI", "name": "Green NDVI", "collection": S2,
     "expression": "(B08 - B03) / (B08 + B03)", "valid_min": -1, "valid_max": 1,
     "description": "Leaf greenness; used for nitrogen stress and yellow leaf disease."},
    {"code": "NDMI", "name": "Normalised Difference Moisture Index", "collection": S2,
     "expression": "(B08 - B11) / (B08 + B11)", "valid_min": -1, "valid_max": 1,
     "description": "Canopy water content; drops under water stress."},
    {"code": "NDWI", "name": "Normalised Difference Water Index", "collection": S2,
     "expression": "(B03 - B08) / (B03 + B08)", "valid_min": -1, "valid_max": 1,
     "description": "Open or standing water signal; used for waterlogging."},
    {"code": "FVC", "name": "Fractional Vegetation Cover", "collection": S2,
     "expression": "clip(((B08 - B04) / (B08 + B04) - 0.15) / 0.70, 0, 1) ** 2", "valid_min": 0, "valid_max": 1,
     "description": "Share of ground covered by canopy, from NDVI between soil (0.15) and full canopy (0.85)."},
    {"code": "VH_DB", "name": "Sentinel-1 VH backscatter (dB)", "collection": S1,
     "expression": "10 * log10(vh)", "valid_min": -35, "valid_max": 5,
     "description": "Radar canopy signal; works through monsoon cloud."},
    {"code": "RVI", "name": "Radar Vegetation Index", "collection": S1,
     "expression": "4 * vh / (vv + vh)", "valid_min": 0, "valid_max": 1.5,
     "description": "Radar-based canopy density."},
]

# ---------------------------------------------------------------- crops (a starting library; add any crop via API)
# canopy_ndvi_min: median NDVI below which the mapped spot is "not this crop". Null for annual crops, which are bare
# soil between seasons.
CROP_LIBRARY = [
    {"code": "arecanut", "name": "Arecanut", "scientific_name": "Areca catechu", "crop_type": "perennial",
     "canopy_ndvi_min": 0.45, "description": "Tall single-stem areca trees, often with pepper or banana intercrops"},
    {"code": "coconut", "name": "Coconut", "scientific_name": "Cocos nucifera", "crop_type": "perennial",
     "canopy_ndvi_min": 0.40},
    {"code": "coffee", "name": "Coffee", "scientific_name": "Coffea arabica / C. canephora", "crop_type": "perennial",
     "canopy_ndvi_min": 0.50},
    {"code": "tea", "name": "Tea", "scientific_name": "Camellia sinensis", "crop_type": "perennial",
     "canopy_ndvi_min": 0.50},
    {"code": "rubber", "name": "Rubber", "scientific_name": "Hevea brasiliensis", "crop_type": "perennial",
     "canopy_ndvi_min": 0.55},
    {"code": "oil_palm", "name": "Oil palm", "scientific_name": "Elaeis guineensis", "crop_type": "perennial",
     "canopy_ndvi_min": 0.50},
    {"code": "banana", "name": "Banana", "scientific_name": "Musa spp.", "crop_type": "perennial",
     "canopy_ndvi_min": 0.40},
    {"code": "sugarcane", "name": "Sugarcane", "scientific_name": "Saccharum officinarum", "crop_type": "perennial"},
    {"code": "rice", "name": "Rice (paddy)", "scientific_name": "Oryza sativa", "crop_type": "annual"},
    {"code": "wheat", "name": "Wheat", "scientific_name": "Triticum aestivum", "crop_type": "annual"},
    {"code": "maize", "name": "Maize", "scientific_name": "Zea mays", "crop_type": "annual"},
    {"code": "soybean", "name": "Soybean", "scientific_name": "Glycine max", "crop_type": "annual"},
    {"code": "cotton", "name": "Cotton", "scientific_name": "Gossypium hirsutum", "crop_type": "annual"},
]

SHIVAMOGGA_REGION = {
    "code": "shivamogga", "name": "Shivamogga arecanut belt", "country": "IN", "timezone": "Asia/Kolkata",
    "bbox": (74.6, 13.4, 75.9, 14.6), "collections": ["sentinel-2-l2a", "sentinel-1-rtc"],
    "admin_levels": ["district", "taluk", "village"],
}

ARECANUT_SHIVAMOGGA_CALENDAR = [
    {"name": "monsoon", "start": "06-01", "end": "09-30"},
    {"name": "post_monsoon", "start": "10-01", "end": "10-31"},
    {"name": "dry_season", "start": "11-01", "end": "05-31"},
    {"name": "fertiliser_window_1", "start": "05-01", "end": "06-30"},
    {"name": "fertiliser_window_2", "start": "09-01", "end": "10-31"},
    {"name": "harvest", "start": "11-01", "end": "02-28"},
]

ARECA_PROGRAMME = {"code": "areca-shivamogga", "name": "Arecanut monitoring, Shivamogga",
                   "description": "Madhyast farm-to-market programme", "regions": ["shivamogga"],
                   "crops": ["arecanut"]}

# ---------------------------------------------------------------- arecanut rule pack (seasons come from the calendar)

ARECANUT_RULE_SET = {
    "engine": {
        "baseline_period_days": 16,
        "min_baseline_n": 3,
        "min_sd": 0.01,
        "cohort_fields": ["taluk", "irrigated"],
        "min_cohort_size": 5,
        "min_canopy_ndvi": 0.45,
        "weather_max_lag_days": 4,
        "weather_min_coverage": 0.8,
    },
    "rules": [
        {
            "code": "R-KOL-02",
            "name": "Koleroga risk",
            "description": "Red-edge drop during a wet spell. Fruit rot (Phytophthora) spreads in continuous rain "
                           "and high humidity.",
            "category": "disease",
            "severity": 3,
            "scope": {"stages": ["monsoon"], "max_data_age_days": 20},
            "when": {"all": [
                {"metric": "index.delta", "index": "NDRE", "window_days": 10, "op": "<=", "value": -0.06,
                 "label": "NDRE change over 10 days"},
                {"metric": "weather.count_days", "field": "rh_mean", "cmp_op": ">", "cmp_value": 90,
                 "window_days": 10, "op": ">=", "value": 3, "label": "Days with humidity above 90%"},
            ]},
            "fallback": {
                "after_data_age_days": 15,
                "confidence": "low",
                "note": "No clear image for 15+ days (monsoon cloud). Weather-only risk.",
                "when": {"all": [
                    {"metric": "weather.count_days", "field": "rh_mean", "cmp_op": ">", "cmp_value": 90,
                     "window_days": 7, "op": ">=", "value": 5, "label": "Humid days in last 7"},
                    {"metric": "weather.sum", "field": "rain_mm", "window_days": 7, "op": ">=", "value": 150,
                     "label": "Rainfall in last 7 days (mm)"},
                ]},
            },
            "action": {"title": "Koleroga protection spray",
                       "advice": "Spray Bordeaux mixture 1% on bunches before the next heavy spell. Collect and "
                                 "destroy fallen nuts.",
                       "priority": "high", "due_days": 2, "channels": ["lrp_app", "whatsapp_lrp"]},
            "lifecycle": {"cooldown_days": 10, "clear_after_evaluations": 2, "expire_after_days": 21,
                          "escalate_after_occurrences": 2},
        },
        {
            "code": "R-NUT-01",
            "name": "Nitrogen stress",
            "description": "Leaves less green than similar farms on three or more usable images, in a fertiliser "
                           "window.",
            "category": "nutrient",
            "severity": 2,
            "scope": {"stages": ["fertiliser_window_1", "fertiliser_window_2"]},
            "when": {"metric": "index.z_cohort", "index": "GNDVI", "op": "<=", "value": -1.5, "persist": 3,
                     "label": "GNDVI vs similar farms (z)"},
            "action": {"title": "Nitrogen top-up",
                       "advice": "Apply the next nitrogen split as per the package of practices.",
                       "priority": "medium", "due_days": 7, "channels": ["lrp_app"]},
        },
        {
            "code": "R-WAT-03",
            "name": "Water stress",
            "description": "Canopy drier than normal after the rains stopped.",
            "category": "water",
            "severity": 2,
            "scope": {"stages": ["post_monsoon", "dry_season"]},
            "when": {"all": [
                {"any": [
                    {"metric": "index.z_self", "index": "NDMI", "op": "<=", "value": -1.5,
                     "label": "NDMI vs own normal (z)"},
                    {"metric": "index.z_cohort", "index": "NDMI", "op": "<=", "value": -1.5,
                     "label": "NDMI vs similar farms (z)"},
                ]},
                {"metric": "weather.dry_spell", "threshold_mm": 1.0, "op": ">=", "value": 10,
                 "label": "Days without rain"},
            ]},
            "action": {"title": "Start post-monsoon irrigation",
                       "advice": "Begin irrigation; areca needs about 175 litres per areca tree every 4 days "
                                 "in dry months.",
                       "priority": "medium", "due_days": 3, "channels": ["lrp_app", "whatsapp_lrp"]},
        },
        {
            "code": "R-DRN-04",
            "name": "Waterlogging",
            "description": "Standing water signal after heavy rain.",
            "category": "drainage",
            "severity": 2,
            "scope": {"stages": ["monsoon", "post_monsoon"]},
            "when": {"all": [
                {"any": [
                    {"metric": "index.z_cohort", "index": "NDWI", "op": ">=", "value": 1.5,
                     "label": "NDWI vs similar farms (z)"},
                    {"metric": "index.delta", "index": "NDWI", "window_days": 10, "op": ">=", "value": 0.1,
                     "label": "NDWI rise over 10 days"},
                ]},
                {"metric": "weather.sum", "field": "rain_mm", "window_days": 10, "op": ">=", "value": 200,
                 "label": "Rainfall in last 10 days (mm)"},
            ]},
            "action": {"title": "Clear field drains",
                       "advice": "Open and clear drainage channels; check low-lying patches for standing water.",
                       "priority": "medium", "due_days": 3, "channels": ["lrp_app"]},
        },
        {
            "code": "R-YLD-05",
            "name": "Yellow leaf disease suspected",
            "description": "Slow, persistent yellowing over three months, below similar farms.",
            "category": "disease",
            "severity": 3,
            "when": {"all": [
                {"metric": "index.slope", "index": "GNDVI", "window_days": 90, "op": "<=", "value": -0.03,
                 "label": "GNDVI trend per 30 days"},
                {"metric": "index.z_cohort", "index": "NDRE", "op": "<=", "value": -1.0, "persist": 3,
                 "label": "NDRE vs similar farms (z)"},
            ]},
            "action": {"title": "Scout for yellow leaf disease",
                       "advice": "Inspect crowns for yellowing of outer whorl; collect leaf samples for the lab.",
                       "priority": "medium", "due_days": 7, "channels": ["lrp_app"]},
            "lifecycle": {"cooldown_days": 60, "expire_after_days": 60},
        },
        {
            "code": "R-HRV-06",
            "name": "Late harvest",
            "description": "Canopy still lusher than similar farms in the harvest window. Proxy signal; "
                           "needs field calibration.",
            "category": "harvest",
            "severity": 1,
            "scope": {"stages": ["harvest"], "tiers": ["polygon"]},
            "when": {"metric": "index.z_cohort", "index": "NDVI", "op": ">=", "value": 1.0, "persist": 2,
                     "label": "NDVI vs similar farms (z)"},
            "action": {"title": "Plan harvest round and book CFC slot",
                       "advice": "Confirm nut maturity on site and book a processing slot at the CFC.",
                       "priority": "low", "due_days": 14, "channels": ["lrp_app"]},
        },
        {
            "code": "R-DQ-01",
            "name": "No clear image",
            "description": "No usable optical image for 25 days. Advisory runs on weather only until it clears.",
            "category": "data_quality",
            "severity": 1,
            "scope": {"max_data_age_days": 365},
            "when": {"metric": "data.age_days", "collection": S2, "op": ">=", "value": 25,
                     "label": "Days since last clear image"},
            "action": {"title": "Satellite data gap", "advice": "Rely on LRP scouting until a clear image arrives.",
                       "priority": "low", "due_days": 14, "channels": ["log"]},
            "lifecycle": {"cooldown_days": 30, "expire_after_days": 45, "escalate_after_occurrences": None},
        },
        {
            "code": "R-DQ-02",
            "name": "No areca canopy at mapped location",
            "description": "Clear images show water, bare ground or buildings at the farm's mapped spot. The GPS "
                           "pin or boundary is probably wrong. Crop rules are paused for this farm until fixed.",
            "category": "data_quality",
            "severity": 2,
            "scope": {"max_data_age_days": 365},
            "when": {"metric": "farm.attr", "field": "canopy_ndvi", "op": "<", "value": 0.45,
                     "label": "Median NDVI of clear images (last 120 days)"},
            "action": {"title": "Verify farm location",
                       "advice": "Visit the farm and walk the boundary; the mapped location does not show areca "
                                 "canopy.",
                       "priority": "medium", "due_days": 14, "channels": ["lrp_app"]},
            "lifecycle": {"cooldown_days": 60, "expire_after_days": 90, "escalate_after_occurrences": None},
        },
    ],
}

SCHEDULES = [
    {"name": "ingest-sentinel-2", "cron": "15 */6 * * *", "job_kind": "ingest_scenes",
     "payload": {"collection": S2}},
    {"name": "ingest-sentinel-1", "cron": "45 */12 * * *", "job_kind": "ingest_scenes",
     "payload": {"collection": S1}},
    {"name": "weather-daily", "cron": "30 2 * * *", "job_kind": "fetch_weather", "payload": {"days": 20}},
    {"name": "evaluate-daily", "cron": "0 4 * * *", "job_kind": "evaluate_rules", "payload": {"trigger": "daily"}},
    {"name": "baselines-weekly", "cron": "0 3 * * 0", "job_kind": "compute_baselines", "payload": {}},
    {"name": "expire-alerts", "cron": "30 4 * * *", "job_kind": "expire_alerts", "payload": {}},
    {"name": "dispatch-notifications", "cron": "*/5 * * * *", "job_kind": "dispatch_notifications", "payload": {}},
    {"name": "escalate-overdue", "cron": "10 * * * *", "job_kind": "escalate_overdue", "payload": {}},
]


# Kept for readers of older code and tests.
RULE_SET_V2026_2 = ARECANUT_RULE_SET
