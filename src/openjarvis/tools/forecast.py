"""Weather tool backed by Open-Meteo, which needs no key or account.

Its free service is for non-commercial use: a product needs a paid plan, or the
existing ``get_weather`` tool with an OpenWeatherMap key.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import Any

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_PLACES = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST = "https://api.open-meteo.com/v1/forecast"
_TIMEOUT = 15
_MAX_DAYS = 7

# WMO weather codes, as documented by Open-Meteo.
_SKY = {
    0: "clear sky",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light showers",
    81: "showers",
    82: "violent showers",
    85: "snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with hail",
    99: "thunderstorm with heavy hail",
}


def _get(url: str, **params: Any) -> dict[str, Any]:
    response = httpx.get(url, params=params, timeout=_TIMEOUT)
    response.raise_for_status()
    return response.json()


@lru_cache(maxsize=64)
def _find_place(location: str) -> dict[str, Any]:
    """Return the place for "City" or "City, Country"; raise ValueError if none."""
    name, _, region = (part.strip() for part in location.partition(","))
    places = _get(_PLACES, name=name, count=20, language="en").get("results", [])
    if region:
        fields = ("country", "country_code", "admin1", "admin2")
        wanted = {part.strip().lower() for part in region.split(",")}
        places = [
            p for p in places if wanted & {str(p.get(f, "")).lower() for f in fields}
        ]
    if not places:
        raise ValueError(f"no place called {location!r} was found")
    return places[0]


@ToolRegistry.register("forecast")
class ForecastTool(BaseTool):
    """Current weather and daily forecast for a place."""

    tool_id = "forecast"
    is_local = False

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="forecast",
            description=(
                "Get the weather now and the forecast for up to 7 days. Use it, not"
                " web_search, for every weather question. Say only what was asked."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "'City, Country', e.g. 'Paris, France'.",
                    },
                    "days": {
                        "type": "integer",
                        "description": (
                            f"Days including today (1-{_MAX_DAYS}). Default 2."
                        ),
                    },
                },
                "required": ["location"],
            },
            category="weather",
        )

    def execute(self, **params: Any) -> ToolResult:
        try:
            location = str(params.get("location") or "").strip()
            days = min(max(int(params.get("days") or 2), 1), _MAX_DAYS)
            place = _find_place(location)
            data = _get(
                _FORECAST,
                latitude=place["latitude"],
                longitude=place["longitude"],
                current="temperature_2m,apparent_temperature,weather_code,"
                "wind_speed_10m",
                daily="weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max",
                forecast_days=days,
                timezone="auto",
            )
            now, daily = data["current"], data["daily"]
            lines = [
                f"{place['name']}, {place.get('country', '')}. Now:"
                f" {now['temperature_2m']:.0f}°C, feels like"
                f" {now['apparent_temperature']:.0f}°C,"
                f" {_SKY.get(now['weather_code'], 'unknown sky')},"
                f" wind {now['wind_speed_10m']:.0f} km/h."
            ]
            for day, code, high, low, rain in zip(
                daily["time"],
                daily["weather_code"],
                daily["temperature_2m_max"],
                daily["temperature_2m_min"],
                daily["precipitation_probability_max"],
                strict=True,
            ):
                lines.append(
                    f"{date.fromisoformat(day):%A %d %B}:"
                    f" {_SKY.get(code, 'unknown sky')}, {low:.0f} to {high:.0f}°C,"
                    f" chance of rain {rain or 0}%."
                )
        except Exception as exc:
            return ToolResult(
                tool_name="forecast",
                content=f"Error: weather unavailable: {exc}",
                success=False,
            )
        return ToolResult(tool_name="forecast", content="\n".join(lines), success=True)


__all__ = ["ForecastTool"]
