import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

import httpx
import phonenumbers
from pydantic import BaseModel, ConfigDict, Field

from app.schemas import SocialLink
from app.services.profile_extractor import Evidence, extract_contacts_from_snippet
from app.services.provider_http import ProviderError, request_json
from app.services.search_service import SearchHit, SearchIndex

ContactType = Literal[
    "email",
    "phone",
    "whatsapp",
    "website",
    "contact_page",
]
AttributionStatus = Literal[
    "source_attributed",
    "organization_level",
    "unverified",
]
VerificationStatus = Literal[
    "unverified",
    "source_supported",
    "syntactically_valid",
]


class ContactRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_type: ContactType
    contact_value: str
    source_url: str
    source_type: Literal["search_result", "official_page", "firecrawl"]
    supporting_evidence: str
    attribution_status: AttributionStatus
    verification_status: VerificationStatus
    discovered_at: str


class ExtractedContact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_type: ContactType
    contact_value: str
    source_url: str
    attribution_status: AttributionStatus
    supporting_evidence: str = Field(min_length=1, max_length=1000)


class ContactExtractionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contacts: list[ExtractedContact]


@dataclass
class EnrichmentOutcome:
    candidate_id: str
    contacts: tuple[ContactRecord, ...]
    search_requests: int
    scrape_requests: int
    llm_calls: int
    errors: tuple[str, ...]
    providers: tuple[str, ...] = ()


def provider_error_detail(exc: ProviderError) -> str:
    status = getattr(exc, "status_code", None)
    category = getattr(exc, "category", "provider_error")
    return (
        f"{category}:http_{status}"
        if status is not None
        else f"{category}:{exc}"
    )


class ContactEnrichmentService:
    def __init__(
        self,
        client: httpx.AsyncClient,
        search: SearchIndex,
        gemini,
        serper_key,
        brave_key,
        firecrawl_key,
        max_search_requests: int,
        max_scrape_requests: int,
        max_llm_calls: int,
        cache_ttl: float,
        max_enrichment_candidates: int = 4,
        apollo_key=None,
        apollo_enabled=False,
    ) -> None:
        self.client = client
        self.search = search
        self.gemini = gemini
        self.serper_key = serper_key
        self.brave_key = brave_key
        self.firecrawl_key = firecrawl_key
        self.apollo_key = apollo_key
        self.apollo_enabled = apollo_enabled
        self.max_search_requests = max_search_requests
        self.max_scrape_requests = max_scrape_requests
        self.max_llm_calls = max_llm_calls
        self.cache_ttl = cache_ttl
        self.max_enrichment_candidates = max_enrichment_candidates
        self._cache: dict[str, tuple[float, tuple[ContactRecord, ...]]] = {}

    def cached(self, candidate_id: str) -> tuple[ContactRecord, ...] | None:
        entry = self._cache.get(candidate_id)
        if entry is None:
            return None
        expires, records = entry
        if expires <= asyncio.get_running_loop().time():
            self._cache.pop(candidate_id, None)
            return None
        return records

    def normalized_phone(self, value: str) -> str | None:
        try:
            parsed = phonenumbers.parse(value, None)
        except phonenumbers.NumberParseException:
            return None
        if not phonenumbers.is_possible_number(parsed):
            return None
        return "+" + str(parsed.country_code) + str(parsed.national_number)

    async def brave_search(self, query: str) -> tuple[SearchHit, ...]:
        if self.brave_key is None:
            return ()
        data = await request_json(
            self.client,
            "GET",
            "https://api.search.brave.com/res/v1/web/search",
            max_bytes=262_144,
            headers={"X-Subscription-Token": self.brave_key.get_secret_value()},
            params={
                "q": query,
                "count": "8",
                "result_filter": "web",
                "text_decorations": "false",
            },
        )
        web = data.get("web") if isinstance(data, dict) else None
        results = web.get("results") if isinstance(web, dict) else []
        hits = []
        if isinstance(results, list):
            for item in results[:8]:
                if not isinstance(item, dict):
                    continue
                url = item.get("url")
                title = item.get("title")
                snippet = item.get("description")
                if isinstance(url, str) and isinstance(title, str):
                    hits.append(SearchHit(
                        url=url,
                        title=title[:300],
                        snippet=snippet[:1600] if isinstance(snippet, str) else "",
                        source="brave",
                    ))
        return tuple(hits)

    async def apollo_people_search(
        self, candidate: Evidence
    ) -> tuple[ContactRecord, ...]:
        if not self.apollo_enabled or self.apollo_key is None:
            return ()
        data = await request_json(
            self.client,
            "POST",
            "https://api.apollo.io/api/v1/mixed_people/api_search",
            max_bytes=262_144,
            deadline=12,
            attempts=1,
            headers={
                "x-api-key": self.apollo_key.get_secret_value(),
                "Content-Type": "application/json",
            },
            payload={
                "q_keywords": candidate.name,
                "person_locations": [candidate.location],
                "per_page": 3,
                "page": 1,
            },
        )
        people = data.get("people") if isinstance(data, dict) else None
        records: dict[tuple[str, str], ContactRecord] = {}
        if not isinstance(people, list):
            return ()
        now = datetime.now(UTC).isoformat()
        for person in people[:3]:
            if not isinstance(person, dict):
                continue
            name = person.get("name")
            if not isinstance(name, str) or name.strip().casefold() != candidate.name.casefold():
                continue
            email = person.get("email")
            if isinstance(email, str) and email:
                record = ContactRecord(
                    contact_type="email",
                    contact_value=email.strip().lower(),
                    source_url="https://app.apollo.io/#/people/" + str(person.get("id", "")),
                    source_type="search_result",
                    supporting_evidence="Apollo People Search returned this record for the matched candidate.",
                    attribution_status="source_attributed",
                    verification_status="source_supported",
                    discovered_at=now,
                )
                records[(record.contact_type, record.contact_value)] = record
            phone = person.get("phone_numbers")
            if isinstance(phone, list):
                for item in phone:
                    if not isinstance(item, dict):
                        continue
                    raw = item.get("sanitized_number") or item.get("raw_number")
                    if not isinstance(raw, str):
                        continue
                    normalized = self.normalized_phone(raw)
                    if normalized:
                        record = ContactRecord(
                            contact_type="phone",
                            contact_value=normalized,
                            source_url="https://app.apollo.io/#/people/" + str(person.get("id", "")),
                            source_type="search_result",
                            supporting_evidence="Apollo People Search returned a source phone number.",
                            attribution_status="source_attributed",
                            verification_status="source_supported",
                            discovered_at=now,
                        )
                        records[(record.contact_type, record.contact_value)] = record
        return tuple(records.values())

    async def firecrawl_scrape(
        self, url: str
    ) -> tuple[str, str | None]:
        if self.firecrawl_key is None:
            return "", "firecrawl_not_configured"
        data = await request_json(
            self.client,
            "POST",
            "https://api.firecrawl.dev/v2/scrape",
            max_bytes=1_048_576,
            deadline=12,
            attempts=2,
            headers={
                "Authorization": f"Bearer {self.firecrawl_key.get_secret_value()}",
                "Content-Type": "application/json",
            },
            payload={"url": url, "formats": ["markdown"], "onlyMainContent": True},
        )
        markdown = data.get("data", {}).get("markdown")
        if isinstance(markdown, str):
            return markdown[:120_000], None
        return "", "firecrawl_invalid_response"

    def record_from_social_link(
        self,
        link: SocialLink,
        source_url: str,
        evidence_text: str,
    ) -> ContactRecord | None:
        if link.platform == "Email":
            contact_type = "email"
            value = link.link.removeprefix("mailto:")
        elif link.platform == "Phone":
            contact_type = "phone"
            normalized = self.normalized_phone(link.link.removeprefix("tel:"))
            if normalized is None:
                return None
            value = normalized
        elif link.platform == "WhatsApp":
            contact_type = "whatsapp"
            value = link.link
        else:
            return None
        return ContactRecord(
            contact_type=contact_type,
            contact_value=value,
            source_url=source_url,
            source_type="search_result",
            supporting_evidence=evidence_text[:1000],
            attribution_status="source_attributed",
            verification_status="syntactically_valid",
            discovered_at=datetime.now(UTC).isoformat(),
        )

    async def enrich(self, candidate: Evidence) -> EnrichmentOutcome:
        cached = self.cached(candidate.url)
        if cached is not None:
            return EnrichmentOutcome(
                candidate_id=candidate.url,
                contacts=cached,
                search_requests=0,
                scrape_requests=0,
                llm_calls=0,
                errors=("cache_hit",),
                providers=("cache",),
            )

        records: dict[tuple[str, str], ContactRecord] = {}
        errors: list[str] = []
        providers: list[str] = []
        search_requests = 0
        scrape_requests = 0
        llm_calls = 0

        query = (
            f'"{candidate.name}" "{candidate.location}" '
            "official website contact email phone"
        )
        hits: tuple[SearchHit, ...] = ()
        try:
            hits = await self.search.search(query)
            search_requests += 1
        except (ProviderError, TimeoutError) as exc:
            errors.append(
                f"primary_search:{provider_error_detail(exc)}"
                if isinstance(exc, ProviderError)
                else "primary_search:timeout"
            )

        if len(hits) < 2:
            try:
                fallback = await self.brave_search(query)
                search_requests += 1
                hits = tuple(dict.fromkeys((*hits, *fallback)))
            except (ProviderError, TimeoutError) as exc:
                errors.append(
                    f"brave_search:{provider_error_detail(exc)}"
                    if isinstance(exc, ProviderError)
                    else "brave_search:timeout"
                )

        for hit in hits[: self.max_search_requests]:
            for link in extract_contacts_from_snippet(
                f"{hit.title}. {hit.snippet}"
            ):
                record = self.record_from_social_link(
                    link, hit.url, f"{hit.title}. {hit.snippet}"
                )
                if record is not None:
                    records[(record.contact_type, record.contact_value)] = record

        if self.apollo_enabled and self.apollo_key is not None:
            providers.append("apollo")
            try:
                apollo_records = await self.apollo_people_search(candidate)
                for record in apollo_records:
                    records[(record.contact_type, record.contact_value)] = record
            except (ProviderError, TimeoutError) as exc:
                errors.append(
                    f"apollo:{provider_error_detail(exc)}"
                    if isinstance(exc, ProviderError)
                    else "apollo:timeout"
                )

        official_urls: list[str] = []
        for hit in hits:
            parts = urlsplit(hit.url)
            if parts.scheme == "https" and parts.netloc:
                official_urls.append(f"https://{parts.netloc}/")
        official_urls = list(dict.fromkeys(official_urls))[:2]

        if self.firecrawl_key is not None:
            for url in official_urls[: self.max_scrape_requests]:
                scrape_requests += 1
                try:
                    markdown, error = await self.firecrawl_scrape(url)
                    if error:
                        errors.append(error)
                    elif markdown and self.gemini is not None and llm_calls < self.max_llm_calls:
                        llm_calls += 1
                        batch = await self.gemini.extract_contacts(
                            candidate, url, markdown
                        )
                        for extracted in batch.contacts:
                            record = ContactRecord(
                                contact_type=extracted.contact_type,
                                contact_value=extracted.contact_value,
                                source_url=extracted.source_url or url,
                                source_type="firecrawl",
                                supporting_evidence=extracted.supporting_evidence,
                                attribution_status=extracted.attribution_status,
                                verification_status="source_supported",
                                discovered_at=datetime.now(UTC).isoformat(),
                            )
                            records[(record.contact_type, record.contact_value)] = record
                except (ProviderError, TimeoutError, ValueError) as exc:
                    if isinstance(exc, ProviderError):
                        errors.append(
                            f"firecrawl_or_gemini:{provider_error_detail(exc)}"
                        )
                    elif isinstance(exc, TimeoutError):
                        errors.append("firecrawl_or_gemini:timeout")
                    else:
                        errors.append("firecrawl_or_gemini:invalid_response")

        result = tuple(records.values())
        self._cache[candidate.url] = (
            asyncio.get_running_loop().time() + self.cache_ttl,
            result,
        )
        return EnrichmentOutcome(
            candidate_id=candidate.url,
            contacts=result,
            search_requests=search_requests,
            scrape_requests=scrape_requests,
            llm_calls=llm_calls,
            errors=tuple(errors),
            providers=tuple(providers),
        )
