import asyncio
from unittest.mock import AsyncMock

import httpx

from app.platforms.profiles import PROFILE_RULES
from app.services.contact_enrichment import ContactEnrichmentService
from app.services.profile_extractor import extract_profile
from app.services.search_service import SearchHit


def candidate():
    rule = next(rule for rule in PROFILE_RULES if rule.platform == "LinkedIn")
    hit = SearchHit(
        url="https://linkedin.com/in/fixture",
        title="Fixture Person - Founder",
        snippet="Startup founder · Location: London, UK",
        source="fixture",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    return profile


def test_contact_enrichment_extracts_and_deduplicates_source_contacts() -> None:
    async def run():
        search = AsyncMock()
        search.search.return_value = (
            SearchHit(
                url="https://fixture.example/contact",
                title="Fixture Person | Contact",
                snippet="Public business email: jane@fixture.example. Call direct: +44 20 7946 0958",
                source="fixture",
            ),
        )
        async with httpx.AsyncClient() as client:
            service = ContactEnrichmentService(
                client=client,
                search=search,
                gemini=None,
                serper_key=None,
                brave_key=None,
                firecrawl_key=None,
                max_search_requests=8,
                max_scrape_requests=0,
                max_llm_calls=0,
                cache_ttl=3600,
            )
            first = await service.enrich(candidate())
            second = await service.enrich(candidate())
        return first, second

    first, second = asyncio.run(run())
    values = {(record.contact_type, record.contact_value) for record in first.contacts}
    assert ("email", "jane@fixture.example") in values
    assert ("phone", "+442079460958") in values
    assert all(record.attribution_status == "source_attributed" for record in first.contacts)
    assert all(record.verification_status == "syntactically_valid" for record in first.contacts)
    assert second.search_requests == 0
    assert ("cache_hit",) == second.errors
