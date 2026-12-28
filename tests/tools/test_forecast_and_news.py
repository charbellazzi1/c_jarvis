"""Tests for the keyless weather and news tools."""

from __future__ import annotations

import pytest

from openjarvis.tools import forecast, news
from openjarvis.tools.forecast import ForecastTool
from openjarvis.tools.news import NewsTool

_PLACES = [
    {"name": "Ghadir", "country": "Yemen", "latitude": 1, "longitude": 1},
    {"name": "Ghadir", "country": "Lebanon", "latitude": 34, "longitude": 35.6},
]
_WEATHER = {
    "current": {
        "temperature_2m": 16.2,
        "apparent_temperature": 15.4,
        "weather_code": 2,
        "wind_speed_10m": 9.7,
    },
    "daily": {
        "time": ["2026-12-28"],
        "weather_code": [61],
        "temperature_2m_max": [17.6],
        "temperature_2m_min": [10.1],
        "precipitation_probability_max": [None],
    },
}


@pytest.fixture
def asked(monkeypatch):
    requests = []

    def get(url, **params):
        requests.append(params)
        return {"results": _PLACES} if "name" in params else _WEATHER

    forecast._find_place.cache_clear()
    monkeypatch.setattr(forecast, "_get", get)
    yield requests
    forecast._find_place.cache_clear()


def test_weather_is_for_the_place_in_the_right_country(asked):
    result = ForecastTool().execute(location="Ghadir, Lebanon")
    assert result.success and asked[1]["latitude"] == 34
    assert result.content.splitlines() == [
        "Ghadir, Lebanon. Now: 16°C, feels like 15°C, partly cloudy, wind 10 km/h.",
        "Monday 28 December: light rain, 10 to 18°C, chance of rain 0%.",
    ]


def test_unknown_place_is_an_error_not_another_country(asked):
    result = ForecastTool().execute(location="Ghadir, France")
    assert not result.success and "Ghadir, France" in result.content


def test_news_by_topic_and_failure(monkeypatch):
    urls = []

    def fetch(url):
        urls.append(url)
        return "<rss><channel><item><title>A &amp; B</title></item></channel></rss>"

    monkeypatch.setattr(news, "_fetch_feed", fetch)
    assert NewsTool().execute(topic="Lebanon & Syria").content.endswith("- A & B")
    assert urls[0].endswith("q=Lebanon+%26+Syria+when%3A1d")
    assert "BBC" in NewsTool().execute().content and "bbci" in urls[1]

    monkeypatch.setattr(news, "_fetch_feed", lambda url: "not xml")
    assert not NewsTool().execute().success
