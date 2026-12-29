# src/skills/news.py

"""
NovaLIS News Skill — Phase 3 Canonical
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.base_skill import BaseSkill, SkillResult
from src.governor.disclosure_policy import (
    DataCategory,
    InitiationClass,
    ProviderClass,
    TransportClass,
)
from src.governor.disclosure_transport import HttpDisclosureContext
from src.governor.exceptions import DisclosureDeniedError
from src.governor.network_mediator import NetworkMediator
from src.tools.rss_fetch import fetch_rss_headlines

# ---------------------------------------------------------------------------
# Short-lived result cache.
#
# A single news call fans out to ~26 governed network requests (cap 56). The
# dashboard re-requests the brief roughly every 70s, so without caching the
# repeated fetches exhaust the mediator's per-minute rate limit and every later
# fetch returns empty — which the UI then mislabels as "not configured". A short
# TTL keeps the brief fresh while collapsing repeated refreshes onto one fetch.
# Only successful fetches are cached, so a transient failure retries next time.
# ---------------------------------------------------------------------------
NEWS_CACHE_TTL_SECONDS = 180.0
_result_cache: dict[str, tuple[float, str, dict]] = {}
_result_cache_lock = threading.Lock()


def reset_news_result_cache() -> None:
    """Clear the cache. Used by test isolation; safe at runtime."""
    with _result_cache_lock:
        _result_cache.clear()


def _provider_key(domain: object) -> str:
    value = str(domain or "").strip().lower().removeprefix("www.")
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def _catalogued_feed_provider(feed_url: str) -> str:
    """Return the stable provider key only for an exact built-in feed URL."""

    return _CANONICAL_FEED_PROVIDERS.get(str(feed_url or "").strip(), "")


def _news_rss_disclosure_classifier(
    expected_url: str,
    *,
    provider: str,
    initiation: InitiationClass,
):
    """Classify only an exact, built-in, credential-free News RSS request."""

    catalogued_provider = _catalogued_feed_provider(expected_url)

    def classify(facts):
        if (
            not catalogued_provider
            or provider != catalogued_provider
            or facts.transport is not TransportClass.HTTP
            or facts.method != "GET"
            or facts.destination != expected_url
            or facts.capability_id != 56
            or not facts.shape_supported
            or facts.query_fields
            or facts.parameter_fields
            or facts.cookie_fields
            or facts.json_fields
            or facts.form_fields
            or facts.header_fields != ("accept", "user-agent")
            or facts.credential_categories
        ):
            return None
        return HttpDisclosureContext(
            caller="news_skill.capability_56",
            purpose="news_rss_retrieval",
            provider=provider,
            provider_class=ProviderClass.NEWS_SOURCE,
            data_categories=frozenset({DataCategory.SOURCE_URL}),
            initiation=initiation,
        )

    return classify


class NewsSkill(BaseSkill):
    name = "news"
    description = "Current news headlines"
    SUMMARY_CHAR_LIMIT = 210
    MAX_CONCURRENT_FEEDS = 4
    SUMMARY_MAX_LENGTH = 360

    THEME_KEYWORDS = {
        "global security": {"war", "conflict", "ceasefire", "strike", "missile", "military", "gaza", "ukraine", "iran", "israel"},
        "policy and government": {"election", "congress", "senate", "policy", "regulation", "law", "court", "bill"},
        "economy and markets": {"inflation", "economy", "market", "stocks", "bond", "rates", "jobs", "gdp"},
        "technology": {"ai", "chip", "semiconductor", "software", "platform", "cyber", "tech"},
        "energy and climate": {"oil", "gas", "energy", "climate", "carbon", "emissions"},
    }
    THEME_STOPWORDS = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "after",
        "over",
        "under",
        "amid",
        "into",
        "latest",
        "update",
        "news",
        "today",
    }

    SOURCES = [
        {
            "name": "Reuters",
            "feeds": [
                "https://www.reuters.com/rssFeed/topNews",
                "https://www.reuters.com/world/rss",
            ],
            "domain": "reuters.com",
        },
        {
            "name": "Associated Press",
            "feeds": [
                "https://apnews.com/rss",
                "https://feeds.apnews.com/apnews/topnews",
            ],
            "domain": "apnews.com",
        },
        {"name": "NPR", "feeds": ["https://feeds.npr.org/1001/rss.xml"], "domain": "npr.org"},
        {"name": "BBC News", "feeds": ["https://feeds.bbci.co.uk/news/rss.xml"], "domain": "bbc.com"},
        {"name": "PBS NewsHour", "feeds": ["https://www.pbs.org/newshour/feeds/rss/headlines"], "domain": "pbs.org"},
        {"name": "ABC News", "feeds": ["https://abcnews.go.com/abcnews/topstories"], "domain": "abcnews.go.com"},
        {"name": "FOX News", "feeds": ["https://feeds.foxnews.com/foxnews/latest"], "domain": "foxnews.com"},
        {"name": "CNN", "feeds": ["https://rss.cnn.com/rss/cnn_topstories.rss"], "domain": "cnn.com"},
    ]

    CATEGORY_GROUPS = [
        {
            "key": "global",
            "title": "Global News",
            "sources": [
                {"name": "Reuters World", "feeds": ["https://www.reuters.com/world/rss"], "domain": "reuters.com"},
                {"name": "BBC World", "feeds": ["https://feeds.bbci.co.uk/news/world/rss.xml"], "domain": "bbc.com"},
                {"name": "Al Jazeera", "feeds": ["https://www.aljazeera.com/xml/rss/all.xml"], "domain": "aljazeera.com"},
            ],
        },
        {
            "key": "politics",
            "title": "Politics News",
            "sources": [
                {"name": "NPR Politics", "feeds": ["https://feeds.npr.org/1014/rss.xml"], "domain": "npr.org"},
                {"name": "BBC Politics", "feeds": ["https://feeds.bbci.co.uk/news/politics/rss.xml"], "domain": "bbc.com"},
                {"name": "POLITICO", "feeds": ["https://www.politico.com/rss/politicopicks.xml"], "domain": "politico.com"},
                {"name": "FOX Politics", "feeds": ["https://moxie.foxnews.com/google-publisher/politics.xml"], "domain": "foxnews.com"},
            ],
        },
        {
            "key": "local",
            "title": "Local News",
            "sources": [
                {"name": "Associated Press", "feeds": ["https://apnews.com/rss"], "domain": "apnews.com"},
                {"name": "NPR", "feeds": ["https://feeds.npr.org/1001/rss.xml"], "domain": "npr.org"},
                {"name": "ABC News", "feeds": ["https://abcnews.go.com/abcnews/topstories"], "domain": "abcnews.go.com"},
            ],
        },
        {
            "key": "tech",
            "title": "Tech News",
            "sources": [
                {"name": "The Verge", "feeds": ["https://www.theverge.com/rss/index.xml"], "domain": "theverge.com"},
                {"name": "Ars Technica", "feeds": ["https://feeds.arstechnica.com/arstechnica/index"], "domain": "arstechnica.com"},
                {"name": "TechCrunch", "feeds": ["https://techcrunch.com/feed/"], "domain": "techcrunch.com"},
            ],
        },
        {
            "key": "crypto",
            "title": "Crypto News",
            "sources": [
                {"name": "CoinDesk", "feeds": ["https://www.coindesk.com/arc/outboundfeeds/rss/"], "domain": "coindesk.com"},
                {"name": "CNBC Markets", "feeds": ["https://www.cnbc.com/id/100003114/device/rss/rss.html"], "domain": "cnbc.com"},
                {"name": "MarketWatch", "feeds": ["https://feeds.content.dowjones.io/public/rss/mw_topstories"], "domain": "marketwatch.com"},
            ],
        },
    ]

    def __init__(
        self,
        network: NetworkMediator | None = None,
        initiation: InitiationClass = InitiationClass.USER_INITIATED,
    ):
        if not isinstance(initiation, InitiationClass):
            raise ValueError("News initiation must use the governed taxonomy.")
        self.network = network
        self.initiation = initiation

    def can_handle(self, query: str) -> bool:
        q = (query or "").lower()
        return any(term in q for term in ("news", "headlines", "latest news", "current news"))

    async def _fetch_many(
        self,
        sources: list[dict[str, Any]],
        *,
        semaphore: asyncio.Semaphore,
    ) -> list[dict[str, str]]:
        async def _fetch_bounded(source: dict[str, Any]) -> Optional[dict[str, str]]:
            async with semaphore:
                return await self._fetch_one(source)

        fetched = await asyncio.gather(
            *(_fetch_bounded(source) for source in sources),
            return_exceptions=True,
        )
        return [item if isinstance(item, dict) else {"feed_status": "unavailable"} for item in fetched]

    async def _fetch_category_groups(
        self,
        *,
        semaphore: asyncio.Semaphore,
    ) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
        categories: dict[str, dict[str, Any]] = {}
        category_results: list[dict[str, str]] = []
        for group in self.CATEGORY_GROUPS:
            key = str(group.get("key") or "").strip().lower()
            title = str(group.get("title") or "").strip() or key.title()
            sources = list(group.get("sources") or [])
            if not key or not sources:
                continue
            results = await self._fetch_many(sources, semaphore=semaphore)
            category_results.extend(results)
            items = [item for item in results if item.get("source_retrieved")]
            categories[key] = {
                "title": title,
                "items": items[:3],
                "summary": self._summarize_headlines(items[:3]),
            }
        return categories, category_results

    async def handle(self, query: str) -> SkillResult:
        cached = self._cached_result()
        if cached is not None:
            return cached

        semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_FEEDS)
        results = await self._fetch_many(self.SOURCES, semaphore=semaphore)
        items = [item for item in results if item.get("source_retrieved")]
        categories, category_results = await self._fetch_category_groups(semaphore=semaphore)
        results.extend(category_results)
        category_items = [item for bucket in categories.values() for item in bucket["items"]]
        category_only = not items and bool(category_items)
        if category_only:
            # The displayed headline list is also the ordinal follow-up surface.
            items = self._unique_headline_items(category_items)
        source_count = self._publisher_count(results)
        category_count = sum(
            1
            for bucket in categories.values()
            if isinstance(bucket, dict) and list(bucket.get("items") or [])
        )
        if items:
            summary = self._summarize_headlines(items, source_count=source_count)
            if category_only:
                summary = f"Top headlines were not retrieved. Showing available category headlines. {summary}"
            message = summary
            status = "partial" if category_only else "ok"
        else:
            outcomes = {item["feed_status"] for item in results if "feed_status" in item}
            if outcomes == {"denied"}:
                status, summary = "denied", "News access was not authorized."
            elif outcomes == {"empty"}:
                status, summary = "empty", "The news sources returned no headlines."
            else:
                status, summary = "unavailable", "News could not be retrieved."
            message = summary
            if status == "unavailable" and not any(item.get("feed_denied") for item in results):
                stale = self._cached_result(allow_stale=True)
                if stale is not None:
                    return stale

        widget = {
            "type": "news",
            "items": items,
            "summary": summary,
            "categories": categories,
            "status": status,
            "source_count": source_count,
            "category_count": category_count,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "cache_ttl_seconds": NEWS_CACHE_TTL_SECONDS,
        }

        # Cache only real fetches (never a transient failure), so repeated brief
        # refreshes within the window reuse this instead of re-spending cap 56.
        if items:
            with _result_cache_lock:
                _result_cache[self._CACHE_KEY] = (
                    time.time() + NEWS_CACHE_TTL_SECONDS,
                    message,
                    dict(widget),
                )

        return SkillResult(
            success=bool(items),
            message=message,
            data={},
            widget_data=widget,
            skill=self.name,
        )

    # A single key is valid only because handle() ignores `query` and always
    # fetches the same SOURCES + CATEGORY_GROUPS. If news ever becomes query- or
    # category-specific, this key MUST include that dimension, or callers will be
    # served results for the wrong query.
    _CACHE_KEY = "news"

    def _cached_result(self, *, allow_stale: bool = False) -> Optional[SkillResult]:
        with _result_cache_lock:
            entry = _result_cache.get(self._CACHE_KEY)
        if not entry:
            return None
        expiry, message, widget = entry
        now = time.time()
        expired = expiry <= now
        if expired and (not allow_stale or now - expiry > NEWS_CACHE_TTL_SECONDS):
            return None
        cached_widget = dict(widget)
        cached_widget["served_from_cache"] = True
        if expired:
            cached_widget["status"] = "stale"
            message = f"News refresh failed. Showing cached headlines that may be out of date. {message}"
            cached_widget["summary"] = message
        return SkillResult(
            success=True,
            message=message,
            data={},
            widget_data=cached_widget,
            skill=self.name,
        )

    @staticmethod
    def _publisher_count(items: list[dict[str, str]]) -> int:
        return len({
            provider
            for item in items
            if item.get("source_retrieved") is not False
            and (provider := str(item.get("source_provider") or "").strip().lower())
        })

    def _summarize_headlines(
        self, items: List[Dict[str, str]], *, source_count: int | None = None
    ) -> str:
        """Create a deterministic 1-2 sentence summary from fetched headlines."""
        if not items:
            return "No headlines are available to summarize right now."

        unique_items = self._unique_headline_items(items)
        top_titles = [item.get("title", "").strip() for item in unique_items[:3] if item.get("title")]
        if not top_titles:
            return "I pulled headlines, but there was not enough detail to summarize them."

        if source_count is None:
            source_count = self._publisher_count(items)
        noun = "source" if source_count == 1 else "sources"
        source_line = f"Loaded {source_count} {noun}." if source_count else "Loaded headlines."
        theme_clause = self._theme_clause(unique_items)

        if len(top_titles) == 1:
            summary = f"{source_line} {theme_clause} Top story: {top_titles[0]}."
            return self._truncate_summary(summary)

        if len(top_titles) == 2:
            summary = (
                f"{source_line} {theme_clause} "
                f"Top focus: {top_titles[0]}; alongside {top_titles[1]}."
            )
            return self._truncate_summary(summary)

        summary = (
            f"{source_line} {theme_clause} "
            f"Top focus: {top_titles[0]}; {top_titles[1]}; and {top_titles[2]}."
        )
        return self._truncate_summary(summary)

    def _theme_clause(self, items: List[Dict[str, str]]) -> str:
        if not items:
            return "Theme mix is broad."
        text = " ".join(
            f"{str(item.get('title') or '').lower()} {str(item.get('summary') or '').lower()}"
            for item in items[:6]
        )
        tokens = [
            token
            for token in re.findall(r"[a-zA-Z]{3,}", text)
            if token not in self.THEME_STOPWORDS
        ]
        counts = Counter(tokens)

        scored: list[tuple[int, str]] = []
        for theme, keywords in self.THEME_KEYWORDS.items():
            score = sum(int(counts.get(keyword, 0)) for keyword in keywords)
            if score > 0:
                scored.append((score, theme))
        if not scored:
            return "Theme mix is broad."
        scored.sort(key=lambda item: item[0], reverse=True)
        top_labels = [label for _, label in scored[:2]]
        if len(top_labels) == 1:
            return f"Theme: {top_labels[0]}."
        return f"Themes: {top_labels[0]} and {top_labels[1]}."

    def _unique_headline_items(self, items: List[Dict[str, str]]) -> List[Dict[str, str]]:
        unique: List[Dict[str, str]] = []
        seen: set[str] = set()
        for item in items:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            key = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
            if not key or key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique

    def _truncate_summary(self, summary: str) -> str:
        text = " ".join(str(summary or "").split()).strip()
        if len(text) <= self.SUMMARY_MAX_LENGTH:
            return text
        trimmed = text[: self.SUMMARY_MAX_LENGTH - 3].rstrip()
        return trimmed + "..."

    def _build_item_summary(self, title: str, raw_summary: str) -> str:
        clean_title = (title or "").strip()
        summary = " ".join((raw_summary or "").split()).strip()
        if summary:
            lowered_title = clean_title.lower()
            lowered_summary = summary.lower()
            if lowered_title and lowered_summary.startswith(lowered_title):
                summary = summary[len(clean_title):].lstrip(" .:-")
            if summary:
                if len(summary) > self.SUMMARY_CHAR_LIMIT:
                    summary = summary[: self.SUMMARY_CHAR_LIMIT - 3].rstrip() + "..."
                return summary
        if not clean_title:
            return "Headline detail unavailable."
        fallback = f"Headline indicates: {clean_title}."
        if len(fallback) > self.SUMMARY_CHAR_LIMIT:
            fallback = fallback[: self.SUMMARY_CHAR_LIMIT - 3].rstrip() + "..."
        return fallback

    @staticmethod
    def _source_feed_urls(source: dict) -> list[str]:
        urls: list[str] = []
        feeds = source.get("feeds")
        if isinstance(feeds, list):
            urls.extend(str(url).strip() for url in feeds if str(url).strip())
        fallback_feed = str(source.get("feed") or "").strip()
        if fallback_feed:
            urls.append(fallback_feed)

        ordered: list[str] = []
        for url in urls:
            if url not in ordered:
                ordered.append(url)
        return ordered

    async def _fetch_one(self, source: dict) -> Optional[dict]:
        name = source.get("name")
        outcomes: set[str] = set()

        for feed_url in self._source_feed_urls(source):
            try:
                provider = _catalogued_feed_provider(feed_url)
                items = await fetch_rss_headlines(
                    feed_url,
                    network=self.network,
                    preserve_failure=True,
                    disclosure_classifier=_news_rss_disclosure_classifier(
                        feed_url,
                        provider=provider,
                        initiation=self.initiation,
                    ),
                )
                if not items:
                    outcomes.add("empty")
                    continue
                first = items[0]
                title = first.get("title")
                url = first.get("url")
                if title and url:
                    summary = self._build_item_summary(title, str(first.get("summary") or ""))
                    return {
                        "title": title,
                        "url": url,
                        "source": name,
                        "source_provider": provider,
                        "source_retrieved": True,
                        "summary": summary,
                        "published": str(first.get("published") or "").strip(),
                        "video_url": str(first.get("video_url") or "").strip(),
                    }
                outcomes.add("unavailable")
            except DisclosureDeniedError:
                outcomes.add("denied")
            except Exception:
                outcomes.add("unavailable")

        status = next(iter(outcomes)) if len(outcomes) == 1 else "unavailable"
        result = {"feed_status": status}
        if "denied" in outcomes:
            result["feed_denied"] = "true"
        return result



def _freeze_canonical_feed_providers() -> dict[str, str]:
    providers: dict[str, str] = {}
    sources = [
        *NewsSkill.SOURCES,
        *[
            item
            for group in NewsSkill.CATEGORY_GROUPS
            for item in list(group.get("sources") or [])
        ],
    ]
    for source in sources:
        feeds = list(source.get("feeds") or [])
        fallback = str(source.get("feed") or "").strip()
        if fallback:
            feeds.append(fallback)
        provider = _provider_key(source.get("domain"))
        for feed_url in feeds:
            normalized = str(feed_url or "").strip()
            if normalized and provider:
                providers.setdefault(normalized, provider)
    return providers


_CANONICAL_FEED_PROVIDERS = _freeze_canonical_feed_providers()
