"""Small, keyless Open-Meteo weather tool with intent-aware routing and strict verification."""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

_TIMEOUT = 5
_STALE_CURRENT_HOURS = 3

_CREATIVE_OR_EDU_EXCLUSION_RE = re.compile(
    r"\b(?:write|compose|draft|create|tell|generate)\b.{0,40}\b(?:poem|haiku|story|song|lyrics|essay|novel|scene|paragraph|script|fiction|metaphor)\b"
    r"|\b(?:wind\s+(?:power|energy|turbine|turbines|farm|farms)|solar\s+(?:power|energy|panel|panels))\b"
    r"|\b(?:difference\s+between|how\s+do(?:es)?\s+.{0,30}\bgenerate\b|explain\s+how\b|history\s+of|science\s+behind)\b",
    re.I,
)

_EXPLICIT_WEATHER_INTENT_RE = re.compile(
    r"\b(?:weather|forecast|meteo)\b"
    r"|\b(?:will\s+it|is\s+it\s+going\s+to|is\s+it|going\s+to|chance\s+of|probability\s+of|expect(?:ed)?\s+to)\b"
    r".{0,24}\b(?:rain|snow|storm|drizzle|hail|thunderstorm|shower|sunny|cloudy|windy|humid)s?\b"
    r"|\b(?:what(?:'s|s|\s+is)|how(?:'s|s|\s+is)|check|get|show|tell\s+me)\b"
    r".{0,28}\b(?:temperature|temp|humidity|wind\s+speed|raining|snowing|rain\s+chance|forecast|weather)\b"
    r"|\b(?:temperature|humidity|wind\s+speed)\s+(?:in|at|for|right\s+now|today|tomorrow)\b",
    re.I,
)


def _get(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "Atlas/1.0"})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def is_weather_query(text: str) -> bool:
    """Return True only for explicit weather/forecast intent, not incidental keywords."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if _CREATIVE_OR_EDU_EXCLUSION_RE.search(cleaned):
        return False
    return bool(_EXPLICIT_WEATHER_INTENT_RE.search(cleaned))


def city_from_question(text: str) -> Optional[str]:
    m = re.search(
        r"\b(?:in|at|for)\s+([A-Za-z][A-Za-z .'-]{1,50}?)(?:\?|$|\s+right\s+now|\s+now|\s+today|\s+tomorrow|\s+tonight|\s+this\s+week)",
        text or "",
        re.I,
    )
    return m.group(1).strip(" .") if m else None


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _locations_match(requested: str, returned: str) -> bool:
    req_norm = re.sub(r"[^a-z0-9]+", " ", (requested or "").lower()).strip()
    ret_norm = re.sub(r"[^a-z0-9]+", " ", (returned or "").lower()).strip()
    if not req_norm or not ret_norm:
        return False
    return req_norm == ret_norm or req_norm in ret_norm or ret_norm in req_norm


def _is_stale_current(timestamp_str: Any, utc_offset_seconds: Any = None) -> bool:
    if not isinstance(timestamp_str, str) or not timestamp_str.strip():
        return False
    raw = timestamp_str.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            offset = int(utc_offset_seconds) if _is_number(utc_offset_seconds) else 0
            dt = dt.replace(tzinfo=timezone(timedelta(seconds=offset)))
        now = datetime.now(timezone.utc)
        return (now - dt.astimezone(timezone.utc)) > timedelta(hours=_STALE_CURRENT_HOURS)
    except Exception:
        return False


def forecast(city: str) -> Dict[str, Any]:
    """Fetch and strictly validate weather data from Open-Meteo."""
    try:
        geo = _get(
            "https://geocoding-api.open-meteo.com/v1/search?"
            + urllib.parse.urlencode({"name": city, "count": 1, "language": "en", "format": "json"})
        )
    except (json.JSONDecodeError, TypeError, ValueError):
        return {"status": "invalid_response", "state": "invalid_response", "city": city}
    except Exception:
        return {"status": "provider_error", "state": "provider_error", "city": city}

    if geo is None:
        return {"status": "no_data", "state": "no_data", "city": city}
    if not isinstance(geo, dict):
        return {"status": "invalid_response", "state": "invalid_response", "city": city}

    results = geo.get("results")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return {"status": "no_data", "state": "no_data", "city": city}

    hit = results[0]
    if not _is_number(hit.get("latitude")) or not _is_number(hit.get("longitude")):
        return {"status": "invalid_response", "state": "invalid_response", "city": city}

    resolved_name = str(hit.get("name") or "").strip()
    if resolved_name and not _locations_match(city, resolved_name):
        return {
            "status": "location_mismatch",
            "state": "location_mismatch",
            "city": city,
            "returnedCity": resolved_name,
        }

    params = {
        "latitude": hit["latitude"],
        "longitude": hit["longitude"],
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 2,
    }
    try:
        data = _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params))
    except (json.JSONDecodeError, TypeError, ValueError):
        return {"status": "invalid_response", "state": "invalid_response", "city": resolved_name or city}
    except Exception:
        return {"status": "provider_error", "state": "provider_error", "city": resolved_name or city}

    if data is None:
        return {"status": "no_data", "state": "no_data", "city": resolved_name or city}
    if not isinstance(data, dict):
        return {"status": "invalid_response", "state": "invalid_response", "city": resolved_name or city}

    current = data.get("current") if isinstance(data.get("current"), dict) else {}
    daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}

    has_current_temp = _is_number(current.get("temperature_2m"))
    max_temps = daily.get("temperature_2m_max") if isinstance(daily.get("temperature_2m_max"), list) else []
    has_daily_temp = any(_is_number(v) for v in max_temps)
    if not has_current_temp and not has_daily_temp:
        return {"status": "no_data", "state": "no_data", "city": resolved_name or city}

    if _is_stale_current(current.get("time"), data.get("utc_offset_seconds")):
        return {
            "status": "stale_data",
            "state": "stale_data",
            "city": resolved_name or city,
            "current": current,
            "daily": daily,
        }

    return {
        "status": "ok",
        "state": "verified",
        "city": resolved_name or city,
        "country": hit.get("country"),
        "timezone": data.get("timezone"),
        "current": current,
        "daily": daily,
        "source": "Open-Meteo",
        "retrievedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def format_answer(result: Dict[str, Any]) -> str:
    state = result.get("state") or ("verified" if result.get("status") == "ok" else result.get("status"))
    city = result.get("city", "that location")
    if state != "verified":
        if state == "provider_error":
            return f"I couldn't retrieve live weather data for {city} because the weather provider returned an error. Please try again shortly."
        if state == "stale_data":
            return f"The weather observation returned for {city} appears stale, so I can't confirm current conditions right now."
        if state == "location_mismatch":
            return f"The weather provider returned a different location than requested for {city}, so I didn't use that data."
        if state == "invalid_response":
            return f"The weather provider returned an invalid response for {city}, so I couldn't verify current conditions."
        return f"Current weather information could not be retrieved for {city}. No usable observations were returned."

    c, d = result.get("current") or {}, result.get("daily") or {}
    lines = [f"**{city} weather**", ""]
    if _is_number(c.get("temperature_2m")):
        feels = f" (feels like {c.get('apparent_temperature')}°C)" if _is_number(c.get("apparent_temperature")) else ""
        lines.append(f"Temperature: {c.get('temperature_2m')}°C{feels}")
    if _is_number(c.get("relative_humidity_2m")) or _is_number(c.get("wind_speed_10m")):
        parts = []
        if _is_number(c.get("relative_humidity_2m")):
            parts.append(f"Humidity: {c.get('relative_humidity_2m')}%")
        if _is_number(c.get("wind_speed_10m")):
            parts.append(f"Wind: {c.get('wind_speed_10m')} km/h")
        lines.append(" · ".join(parts))
    rain_prob = (d.get("precipitation_probability_max") or [None])[0] if isinstance(d.get("precipitation_probability_max"), list) else None
    if _is_number(rain_prob):
        lines.append(f"Rain chance today: {rain_prob}%")
    t_max = (d.get("temperature_2m_max") or [None])[0] if isinstance(d.get("temperature_2m_max"), list) else None
    t_min = (d.get("temperature_2m_min") or [None])[0] if isinstance(d.get("temperature_2m_min"), list) else None
    if _is_number(t_max) and _is_number(t_min):
        lines.append(f"Today's high/low: {t_max}°C / {t_min}°C")
    lines.extend(["", f"Source: Open-Meteo, updated {c.get('time', result.get('retrievedAt', ''))}."])
    return "\n".join(lines)
