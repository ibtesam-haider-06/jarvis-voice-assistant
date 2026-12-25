"""Daily prayer times from the free Aladhan API (cached per day so it works offline after first fetch)."""
import datetime as dt
import json

import requests

from .store import DATA

PRAYERS = ["Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"]
CACHE = DATA / "prayer_cache.json"


def get_prayer_times(profile: dict, day: dt.date | None = None) -> dict:
    """Returns {"Fajr": "05:31", ...} in 24h local time. Empty dict if city not set / offline."""
    day = day or dt.date.today()
    city, country = profile.get("city"), profile.get("country")
    if not city or not country:
        return {}
    school = 1 if str(profile.get("asr_method", "hanafi")).lower() == "hanafi" else 0
    method = int(profile.get("prayer_calc_method", 1))
    key = f"{day.isoformat()}|{city}|{country}|{method}|{school}"

    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        cache = {}
    if key in cache:
        return cache[key]

    try:
        r = requests.get(
            f"https://api.aladhan.com/v1/timingsByCity/{day.strftime('%d-%m-%Y')}",
            params={"city": city, "country": country, "method": method, "school": school},
            timeout=10,
        )
        r.raise_for_status()
        timings = r.json()["data"]["timings"]
        times = {p: timings[p].split(" ")[0] for p in PRAYERS}  # drop " (PKT)" suffix
    except Exception as e:
        print(f"[prayer] could not fetch prayer times: {e}")
        return {}

    cache = {k: v for k, v in cache.items() if k.split("|")[0] >= (day - dt.timedelta(days=3)).isoformat()}
    cache[key] = times
    CACHE.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return times
