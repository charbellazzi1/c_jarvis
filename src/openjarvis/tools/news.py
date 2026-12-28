"""News tool — today's headlines from free RSS feeds, no key needed."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus

from openjarvis.connectors.news_rss import (
    _fetch_feed,
    _parse_pub_date,
    _parse_rss_items,
)
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.unread_email import _clean

_WORLD = "https://feeds.bbci.co.uk/news/world/rss.xml"
_TOPIC = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="
_MAX_HEADLINES = 8


@ToolRegistry.register("news")
class NewsTool(BaseTool):
    """Latest headlines, for the world or about one topic."""

    tool_id = "news"
    is_local = False

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="news",
            description=(
                "Get the latest news headlines: world news, or about a topic or"
                " country. Use it, not web_search, for news. These are headlines"
                " only: do not add details they do not give, and name the source"
                " when a claim is disputed."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "E.g. 'Lebanon'. Omit for world news.",
                    }
                },
            },
            category="news",
            timeout_seconds=45.0,  # the topic feed is large for a slow connection
        )

    def execute(self, **params: Any) -> ToolResult:
        topic = str(params.get("topic") or "").strip()
        url = _TOPIC + quote_plus(f"{topic} when:1d") if topic else _WORLD
        try:
            items = _parse_rss_items(_fetch_feed(url), _MAX_HEADLINES)
        except Exception as exc:
            return self._result(f"Error: news unavailable: {exc}", success=False)
        if not items:
            return self._result(f"No news found about {topic!r}.", success=True)
        lines = [f"Headlines about {topic}:" if topic else "World news from the BBC:"]
        for item in items:
            when = _parse_pub_date(item["pubDate"])
            stamp = f"{when.astimezone():%a %H:%M} " if when else ""
            lines.append(f"- {stamp}{_clean(item['title'])}")
        return self._result("\n".join(lines), success=True)

    @staticmethod
    def _result(content: str, *, success: bool) -> ToolResult:
        return ToolResult(tool_name="news", content=content, success=success)


__all__ = ["NewsTool"]
