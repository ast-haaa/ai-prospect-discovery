import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic
from typing import Any

import httpx
from pydantic import SecretStr

from app.platforms.google import google_results
from app.services.provider_http import ProviderError, request_json


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str
    source: str


class SearchIndex:
    def __init__(
        self,
        client: httpx.AsyncClient,
        provider: str,
        key: SecretStr,
        fallback_provider: str | None = None,
        fallback_key: SecretStr | None = None,
        cache_ttl: float = 120,
    ) -> None:
        self.client = client
        self.provider = provider
        self.key = key
        self.fallback_provider = fallback_provider
        self.fallback_key = fallback_key
        self.cache_ttl = cache_ttl
        self.slots = asyncio.Semaphore(4)
        self.cache: OrderedDict[str, tuple[float, tuple[SearchHit, ...], int]] = (
            OrderedDict()
        )
        self._in_flight: dict[str, asyncio.Task[tuple[SearchHit, ...]]] = {}

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        hits = self.cached_hits(query)
        if hits is not None:
            return hits

        task = self._in_flight.get(query)
        if task is None or task.done():
            task = asyncio.create_task(self._execute_search(query))
            self._in_flight[query] = task
            task.add_done_callback(lambda t: self._on_task_done(query, t))

        return await asyncio.shield(task)

    def _on_task_done(
        self, query: str, task: asyncio.Task[tuple[SearchHit, ...]]
    ) -> None:
        if self._in_flight.get(query) is task:
            self._in_flight.pop(query, None)
        if not task.cancelled():
            task.exception()

    async def _execute_search(self, query: str) -> tuple[SearchHit, ...]:
        async with self.slots:
            hits = self.cached_hits(query)
            if hits is not None:
                return hits
            try:
                hits = await self._execute_provider(
                    self.provider, self.key, query
                )
            except ProviderError:
                if self.fallback_provider and self.fallback_key:
                    hits = await self._execute_provider(
                        self.fallback_provider,
                        self.fallback_key,
                        query,
                    )
                else:
                    raise
            self.cache[query] = (
                monotonic() + self.cache_ttl,
                hits,
                len(hits),
            )
            self.cache.move_to_end(query)
            if len(self.cache) > 256:
                self.cache.popitem(last=False)
            return hits

    async def _execute_provider(
        self,
        provider: str,
        key: SecretStr,
        query: str,
    ) -> tuple[SearchHit, ...]:
        if provider == "serper":
            data = await google_results(self.client, key, query)
            if not isinstance(data, dict):
                raise ProviderError("invalid_search_results")
            if "error" in data or ("message" in data and "organic" not in data):
                raise ProviderError("provider_error")
            results = (
                data.get("organic", [])
                if "searchParameters" in data
                else data.get("organic")
            )
            fields = ("link", "snippet")
        else:
            data = await request_json(
                self.client,
                "GET",
                "https://api.search.brave.com/res/v1/web/search",
                max_bytes=262_144,
                headers={"X-Subscription-Token": key.get_secret_value()},
                params={
                    "q": query,
                    "count": "8",
                    "result_filter": "web",
                    "text_decorations": "false",
                },
            )
            if not isinstance(data, dict):
                raise ProviderError("invalid_search_results")
            if "error" in data or (
                "message" in data
                and "web" not in data
                and "query" not in data
            ):
                raise ProviderError("provider_error")
            web = data.get("web")
            results = web.get("results") if isinstance(web, dict) else None
            if "web" not in data and isinstance(data.get("query"), dict):
                results = []
            fields = ("url", "description")
        return normalize_hits(results, fields, provider)

    def cached_hits(self, query: str) -> tuple[SearchHit, ...] | None:
        cached = self.cache.get(query)
        if cached and cached[0] > monotonic():
            self.cache.move_to_end(query)
            return cached[1]
        return None

    def raw_count(self, query: str) -> int:
        entry = self.cache.get(query)
        return entry[2] if entry else 0


def normalize_hits(
    items: Any, fields: tuple[str, str], source: str
) -> tuple[SearchHit, ...]:
    if not isinstance(items, list):
        raise ProviderError("invalid_search_results")
    hits = []
    for item in items[:8]:
        if not isinstance(item, dict):
            continue
        url, title, snippet = (item.get(key) for key in (fields[0], "title", fields[1]))
        if isinstance(url, str) and isinstance(title, str):
            excerpt = snippet[:1600] if isinstance(snippet, str) else ""
            hits.append(SearchHit(url, title[:300], excerpt, source))
    return tuple(hits)
