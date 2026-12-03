"""Starter rule packs. A new programme picks one (or clones any existing rule set) and then edits it freely.

generic   crop-agnostic: works for any crop and region, uses each crop's own canopy threshold and the crop
          calendar only if rules are later scoped to stages
arecanut  the Madhyast arecanut pack (stages from the arecanut crop calendar)"""

from .defaults import ARECANUT_RULE_SET

GENERIC_RULE_SET = {
    "engine": {
        "baseline_period_days": 16,
        "min_baseline_n": 3,
        "min_sd": 0.01,
        "cohort_fields": ["region", "crop", "irrigated"],
        "min_cohort_size": 5,
        "min_canopy_ndvi": None,
        "use_crop_canopy_threshold": True,
        "weather_max_lag_days": 4,
        "weather_min_coverage": 0.8,
    },
    "rules": [
        {
            "code": "R-VEG-01", "name": "Vegetation below the field's own normal",
            "description": "NDVI at least 2 standard deviations below this field's normal for the time of year, on "
                           "two images in a row. Needs a few seasons of history.",
            "category": "other", "severity": 2,
            "when": {"metric": "index.z_self", "index": "NDVI", "op": "<=", "value": -2.0, "persist": 2,
                     "label": "NDVI vs own normal (z)"},
            "action": {"title": "Check crop condition", "advice": "Visit the field: canopy is well below its usual "
                       "level for this time of year.", "priority": "medium", "due_days": 7},
        },
        {
            "code": "R-VEG-02", "name": "Vegetation below similar fields",
            "description": "NDVI at least 2 standard deviations below similar fields (same region, crop, "
                           "irrigation) on the same image dates, twice in a row.",
            "category": "other", "severity": 2,
            "when": {"metric": "index.z_cohort", "index": "NDVI", "op": "<=", "value": -2.0, "persist": 2,
                     "label": "NDVI vs similar fields (z)"},
            "action": {"title": "Check crop condition", "advice": "Visit the field: canopy is weaker than similar "
                       "fields nearby.", "priority": "medium", "due_days": 7},
        },
        {
            "code": "R-VEG-03", "name": "Sudden canopy loss",
            "description": "NDVI fell by 0.15 or more within about 10 days: storm, flood, lodging, fire, or an "
                           "unreported harvest. For annual crops, scope this rule to growing stages.",
            "category": "other", "severity": 3,
            "when": {"metric": "index.delta", "index": "NDVI", "window_days": 10, "op": "<=", "value": -0.15,
                     "label": "NDVI change over 10 days"},
            "action": {"title": "Verify sudden canopy loss", "advice": "Confirm on site whether the crop was damaged "
                       "or harvested.", "priority": "high", "due_days": 3},
        },
        {
            "code": "R-WAT-01", "name": "Moisture stress",
            "description": "Canopy moisture low against own normal or similar fields, during a dry spell.",
            "category": "water", "severity": 2,
            "when": {"all": [
                {"any": [
                    {"metric": "index.z_self", "index": "NDMI", "op": "<=", "value": -1.5,
                     "label": "NDMI vs own normal (z)"},
                    {"metric": "index.z_cohort", "index": "NDMI", "op": "<=", "value": -1.5,
                     "label": "NDMI vs similar fields (z)"},
                ]},
                {"metric": "weather.dry_spell", "threshold_mm": 1.0, "op": ">=", "value": 10,
                 "label": "Days without rain"},
            ]},
            "action": {"title": "Irrigate if possible", "advice": "Crop shows water stress after a dry spell.",
                       "priority": "medium", "due_days": 3},
        },
        {
            "code": "R-DRN-01", "name": "Waterlogging",
            "description": "Water signal rising after heavy rain.",
            "category": "drainage", "severity": 2,
            "when": {"all": [
                {"metric": "index.delta", "index": "NDWI", "window_days": 10, "op": ">=", "value": 0.1,
                 "label": "NDWI rise over 10 days"},
                {"metric": "weather.sum", "field": "rain_mm", "window_days": 10, "op": ">=", "value": 150,
                 "label": "Rainfall in last 10 days (mm)"},
            ]},
            "action": {"title": "Check drainage", "advice": "Look for standing water and clear drains.",
                       "priority": "medium", "due_days": 3},
        },
        {
            "code": "R-DQ-01", "name": "No clear image",
            "description": "No usable optical image for 25 days.",
            "category": "data_quality", "severity": 1, "scope": {"max_data_age_days": 365},
            "when": {"metric": "data.age_days", "collection": "sentinel-2-l2a", "op": ">=", "value": 25,
                     "label": "Days since last clear image"},
            "action": {"title": "Satellite data gap", "advice": "Rely on field scouting until a clear image arrives.",
                       "priority": "low", "due_days": 14, "channels": ["log"]},
            "lifecycle": {"cooldown_days": 30, "expire_after_days": 45, "escalate_after_occurrences": None},
        },
        {
            "code": "R-DQ-02", "name": "Crop not visible at mapped location",
            "description": "Clear images show less canopy than this crop should have (crop library threshold): "
                           "wrong GPS, water, buildings or a cleared field.",
            "category": "data_quality", "severity": 2, "scope": {"max_data_age_days": 365},
            "when": {"metric": "farm.attr", "field": "canopy_below_crop_min", "op": "==", "value": True,
                     "label": "Canopy below crop minimum"},
            "action": {"title": "Verify field location", "advice": "Walk the boundary; the mapped location does not "
                       "show the expected crop canopy.", "priority": "medium", "due_days": 14},
            "lifecycle": {"cooldown_days": 60, "expire_after_days": 90, "escalate_after_occurrences": None},
        },
    ],
}

TEMPLATES = {
    "generic": {"description": "Crop-agnostic starter pack for any region", "rule_set": GENERIC_RULE_SET},
    "arecanut": {"description": "Madhyast arecanut pack", "rule_set": ARECANUT_RULE_SET},
}
