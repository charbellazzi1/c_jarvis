# Weather, news and briefing

[← Everything we added](../../FORK.md)

Upstream's `web_search` works without a key up to a limit. After that, weather and news questions became
slow or failed. These two tools use free sources that need no key or account.

## `forecast`: weather

"Will it rain tomorrow?" Arguments: `location` ("City, Country") and `days` (1 to 7, default 2).

- [Open-Meteo](https://open-meteo.com) finds the place, then gives the current weather and daily forecast.
- If a country or region is given, the place must match it. Otherwise it returns an error rather than the
  weather of a town with the same name elsewhere.
- `_SKY` turns weather codes into words.

Upstream's `get_weather` still exists. It needs an OpenWeatherMap key.

## `news`: headlines

"What's in the news about Lebanon?" With a `topic`, it reads the last day from Google News; without one, BBC
World. It returns up to 8 headlines.

It reuses the feed reader from upstream's `news_rss` connector, which refuses private network addresses.

## Morning briefing

There is no code for this. It is an instruction in `~/.openjarvis/SOUL.md`, and the model calls the tools:

```text
When I say "good morning" or ask for my briefing, use all of these at once: calendar for today,
unread_email for the last day, forecast for where I live, news about Lebanon, and world news. Then tell
me, in at most seven short sentences and in this order: the weather, my events, the emails that matter,
and two or three news headlines. Skip newsletters. If something could not be checked, say so instead of
guessing.
```

`USER.md` must say where you live.

## Where

| Code | File |
|---|---|
| `ForecastTool` | [`tools/forecast.py`](../../src/openjarvis/tools/forecast.py) |
| `NewsTool` | [`tools/news.py`](../../src/openjarvis/tools/news.py) |
| Tests | [`tests/tools/test_forecast_and_news.py`](../../tests/tools/test_forecast_and_news.py) |

## Limits

- Open-Meteo's free service is for **non-commercial** use.
- Headlines only, not articles. The model can state a disputed headline as fact.
- The Google News feed is large (about 130 KB), so it is slow on a poor connection.
