"""Crop calendars: named stages as month-day ranges that may wrap the year end (e.g. 11-01 to 02-28).
Southern-hemisphere and multi-season crops are just different calendars."""

import re
from datetime import date

_MMDD = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


def _key(mmdd: str) -> int:
    m, d = mmdd.split("-")
    return int(m) * 100 + int(d)


def stages_on(calendar: list[dict], day: date) -> list[str]:
    k = day.month * 100 + day.day
    out = []
    for st in calendar or []:
        start, end = _key(st["start"]), _key(st["end"])
        inside = start <= k <= end if start <= end else (k >= start or k <= end)
        if inside:
            out.append(st["name"])
    return out


def validate_stages(stages: list[dict]) -> list[str]:
    errors, names = [], set()
    for i, st in enumerate(stages):
        name = st.get("name") if isinstance(st, dict) else None
        if not name or not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", name):
            errors.append(f"stage {i}: name must be lower_snake_case (2-40 chars)")
        elif name in names:
            errors.append(f"stage {i}: duplicate name '{name}'")
        names.add(name)
        for f in ("start", "end"):
            if not isinstance(st, dict) or not _MMDD.match(str(st.get(f, ""))):
                errors.append(f"stage {i}: {f} must be MM-DD")
    return errors
