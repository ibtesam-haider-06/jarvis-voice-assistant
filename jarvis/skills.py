"""Extra skills: weather, YouTube, typing, clipboard, notes."""
import datetime as dt
import webbrowser

import requests

from .store import DATA

WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 80: "rain showers", 81: "rain showers",
       82: "violent rain showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail"}


def weather(city: str) -> str:
    """Free weather from Open-Meteo (no key)."""
    try:
        g = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": city, "count": 1}, timeout=10).json()
        if not g.get("results"):
            return f"Couldn't find {city}."
        loc = g["results"][0]
        w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
            "latitude": loc["latitude"], "longitude": loc["longitude"], "timezone": "auto",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
            "forecast_days": 2}).json()
        c, d = w["current"], w["daily"]
        return (f"{loc['name']} now: {c['temperature_2m']}°C (feels {c['apparent_temperature']}°C), "
                f"{WMO.get(c['weather_code'], 'unknown')}, humidity {c['relative_humidity_2m']}%, "
                f"wind {c['wind_speed_10m']} km/h. Today {d['temperature_2m_min'][0]}–{d['temperature_2m_max'][0]}°C, "
                f"rain chance {d['precipitation_probability_max'][0]}%. Tomorrow "
                f"{d['temperature_2m_min'][1]}–{d['temperature_2m_max'][1]}°C, {WMO.get(d['weather_code'][1], '')}.")
    except Exception as e:
        return f"Weather unavailable: {e}"


def play_youtube(query: str) -> str:
    """Open the top YouTube video for a search, so it starts playing."""
    try:
        from ddgs import DDGS
        with DDGS() as d:
            for v in d.videos(f"{query} youtube", max_results=8):
                url = v.get("content") or v.get("embed_url") or ""
                if "youtube.com/watch" in url or "youtu.be/" in url:
                    webbrowser.open(url)
                    return f"Playing on YouTube: {v.get('title', query)}"
    except Exception as e:
        print(f"[youtube] {e}")
    webbrowser.open("https://www.youtube.com/results?search_query=" + requests.utils.quote(query))
    return f"Opened YouTube results for {query}."


def type_text(text: str) -> str:
    import keyboard
    keyboard.write(text, delay=0.01)
    return "Typed it."


def read_clipboard() -> str:
    import pyperclip
    text = pyperclip.paste() or ""
    return text[:6000] if text.strip() else "Clipboard is empty."


def take_note(text: str) -> str:
    path = DATA / "notes.md"
    with path.open("a", encoding="utf-8") as f:
        f.write(f"- [{dt.datetime.now():%Y-%m-%d %H:%M}] {text}\n")
    return f"Noted. (saved in {path})"


def read_notes(last: int = 15) -> str:
    path = DATA / "notes.md"
    if not path.exists():
        return "No notes yet."
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return "\n".join(lines[-last:])
