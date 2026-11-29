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
        self, client: httpx.AsyncClient, provider: str, key: SecretStr
    ) -> None:
        self.client = client
        self.provider = provider
        self.key = key
        self.slots = asyncio.Semaphore(4)
        self.cache: OrderedDict[str, tuple[float, tuple[SearchHit, ...], int]] = (
            OrderedDict()
        )

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        hits = self.cached_hits(query)
        if hits is not None:
            return hits
        async with self.slots:
            hits = self.cached_hits(query)
            if hits is not None:
                return hits
            if self.provider == "serper":
                data = await google_results(self.client, self.key, query)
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
                    headers={"X-Subscription-Token": self.key.get_secret_value()},
                    params={
                        "q": query,
                        "count": "8",
                        "result_filter": "web",
                        "text_decorations": "false",
                    },
                )
                web = data.get("web")
                results = web.get("results") if isinstance(web, dict) else None
                if "web" not in data and isinstance(data.get("query"), dict):
                    results = []
                fields = ("url", "description")
            hits = normalize_hits(results, fields, self.provider)
            self.cache[query] = (monotonic() + 120, hits, len(results))
            self.cache.move_to_end(query)
            if len(self.cache) > 256:
                self.cache.popitem(last=False)
            return hits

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
