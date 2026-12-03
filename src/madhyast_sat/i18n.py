"""Farmer-language text (FR-SAT-06/12). Kannada first for Shivamogga; English fallback. Rule actions use their own
translations when the rule defines them, then this dictionary, then English.
Kannada strings are drafts for review by the programme's Kannada agronomy team."""

REVIEW_NOTE = "Kannada text is a draft for review by the programme's Kannada agronomy team."

LABEL_TEXT = {
    "plant_health": {"en": "Plant Health", "kn": "ಸಸ್ಯ ಆರೋಗ್ಯ"},
    "crop_vigour": {"en": "Crop Vigour", "kn": "ಬೆಳೆ ಚೈತನ್ಯ"},
    "leaf_water": {"en": "Leaf Water", "kn": "ಎಲೆ ನೀರು"},
    "ground_cover": {"en": "Ground Cover", "kn": "ನೆಲ ಹೊದಿಕೆ"},
    "moisture_stress": {"en": "Moisture Stress", "kn": "ತೇವಾಂಶ ಒತ್ತಡ"},
}
STATUS_TEXT = {
    "Healthy": {"en": "Healthy", "kn": "ಆರೋಗ್ಯಕರ"},
    "Monitor": {"en": "Monitor", "kn": "ಗಮನಿಸಿ"},
    "Act": {"en": "Act now", "kn": "ಈಗ ಕ್ರಮ ಕೈಗೊಳ್ಳಿ"},
    None: {"en": "No clear image", "kn": "ಸ್ಪಷ್ಟ ಚಿತ್ರ ಇಲ್ಲ"},
}
TEXT = {
    "hello": {"en": "Hello", "kn": "ನಮಸ್ಕಾರ"},
    "stale": {"en": "No clear satellite image recently. Your LRP will visit before giving advice.",
              "kn": "ಇತ್ತೀಚೆಗೆ ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರ ಸಿಕ್ಕಿಲ್ಲ. ಸಲಹೆ ನೀಡುವ ಮೊದಲು ನಿಮ್ಮ LRP ಭೇಟಿ ನೀಡುತ್ತಾರೆ."},
    "ask_expert": {"en": "Ask the agronomy expert", "kn": "ಕೃಷಿ ತಜ್ಞರನ್ನು ಕೇಳಿ"},
}
ACTION_TEXT = {  # arecanut pack defaults by rule code
    "R-KOL-02": {"kn": {"title": "ಕೊಳೆ ರೋಗ ತಡೆ ಸಿಂಪಡಣೆ",
                        "advice": "ಮುಂದಿನ ಜೋರು ಮಳೆಯ ಮೊದಲು ಗೊನೆಗಳಿಗೆ 1% ಬೋರ್ಡೋ ಮಿಶ್ರಣ ಸಿಂಪಡಿಸಿ. ಬಿದ್ದ ಕಾಯಿಗಳನ್ನು "
                                  "ಸಂಗ್ರಹಿಸಿ ನಾಶಮಾಡಿ."}},
    "R-NUT-01": {"kn": {"title": "ಸಾರಜನಕ ಗೊಬ್ಬರ ಹಾಕಿ",
                        "advice": "ಬೆಳೆ ಪದ್ಧತಿಯ ಪ್ರಕಾರ ಮುಂದಿನ ಕಂತಿನ ಸಾರಜನಕ ಗೊಬ್ಬರ ಹಾಕಿ."}},
    "R-WAT-03": {"kn": {"title": "ನೀರಾವರಿ ಆರಂಭಿಸಿ",
                        "advice": "ಒಣ ತಿಂಗಳುಗಳಲ್ಲಿ ಪ್ರತಿ ಅಡಿಕೆ ಮರಕ್ಕೆ 4 ದಿನಕ್ಕೊಮ್ಮೆ ಸುಮಾರು 175 ಲೀಟರ್ ನೀರು ಕೊಡಿ."}},
    "R-DRN-04": {"kn": {"title": "ಬಸಿಗಾಲುವೆ ಸ್ವಚ್ಛಗೊಳಿಸಿ",
                        "advice": "ಬಸಿಗಾಲುವೆಗಳನ್ನು ತೆರೆದು ಸ್ವಚ್ಛಗೊಳಿಸಿ; ತಗ್ಗು ಭಾಗದಲ್ಲಿ ನಿಂತ ನೀರು ಪರಿಶೀಲಿಸಿ."}},
    "R-YLD-05": {"kn": {"title": "ಹಳದಿ ಎಲೆ ರೋಗ ಪರಿಶೀಲನೆ",
                        "advice": "ಹೊರಗಿನ ಎಲೆಗಳ ಹಳದಿತನ ಪರಿಶೀಲಿಸಿ; ಪ್ರಯೋಗಾಲಯಕ್ಕೆ ಎಲೆ ಮಾದರಿ ಸಂಗ್ರಹಿಸಿ."}},
    "R-HRV-06": {"kn": {"title": "ಕೊಯ್ಲು ಯೋಜನೆ ಮತ್ತು CFC ಸ್ಲಾಟ್ ಕಾಯ್ದಿರಿಸಿ",
                        "advice": "ತೋಟದಲ್ಲಿ ಕಾಯಿ ಹಣ್ಣಾಗಿರುವುದನ್ನು ಖಚಿತಪಡಿಸಿ ಸಂಸ್ಕರಣಾ ಸ್ಲಾಟ್ ಕಾಯ್ದಿರಿಸಿ."}},
    "R-DQ-02": {"kn": {"title": "ತೋಟದ ಸ್ಥಳ ಪರಿಶೀಲನೆ",
                       "advice": "ತೋಟಕ್ಕೆ ಭೇಟಿ ನೀಡಿ ಗಡಿಯಲ್ಲಿ ನಡೆಯಿರಿ; ನಕ್ಷೆಯ ಸ್ಥಳದಲ್ಲಿ ಅಡಿಕೆ ಮರಗಳು ಕಾಣುತ್ತಿಲ್ಲ."}},
}
ZONE_SIGNAL = {
    "healthy": "Within the normal range for similar farms",
    "nutrient_stress": "Red-edge / green NDVI low: chlorophyll or nitrogen shortage",
    "water_stress": "NDMI low: canopy drier than similar farms",
    "waterlogged": "NDWI high: standing water",
    "low_vigour": "NDVI and ground cover low: thin or late canopy",
    "cloudy": "Cloud or shadow on this image",
}


def label(key: str, lang: str) -> str:
    return LABEL_TEXT.get(key, {}).get(lang) or LABEL_TEXT.get(key, {}).get("en", key)


def status(s: str | None, lang: str) -> str:
    return STATUS_TEXT.get(s, STATUS_TEXT[None]).get(lang) or STATUS_TEXT.get(s, STATUS_TEXT[None])["en"]


def t(key: str, lang: str) -> str:
    return TEXT[key].get(lang) or TEXT[key]["en"]


def action_text(alert, lang: str) -> dict:
    if lang != "en":
        own = ((alert.evidence or {}).get("translations") or {}).get(lang)
        tr = own or ACTION_TEXT.get(alert.rule_code, {}).get(lang)
        if tr:
            return {"title": tr["title"], "advice": tr["advice"], "lang": lang}
    return {"title": alert.title, "advice": alert.advice, "lang": "en"}
