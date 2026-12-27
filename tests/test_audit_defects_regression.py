import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.main import get_client_id
from app.platforms.profiles import PROFILE_RULES
from app.schemas import DiscoveryResponse, Prospect, SocialLink
from app.services.deduplication_service import consolidate
from app.services.llm_service import GeminiIntent
from app.services.profile_extractor import (
    Evidence,
    extract_contacts_from_snippet,
    extract_profile,
)
from app.services.prospect_service import DiscoveryPipeline, ground_intent
from app.services.provider_http import ProviderError
from app.services.query_service import Intent, Location
from app.services.relevance_service import location_matches, score_evidence
from app.services.search_service import SearchHit, SearchIndex
from app.services.web_evidence import organization_contacts
from app.utils.rate_limit import DiscoveryBudget


def make_evidence(
    name: str = "Test Prospect",
    location: str = "New York, New York, United States",
    headline: str = "Digital Marketing Agency Owner",
    snippet: str = "",
    url: str = "https://www.linkedin.com/in/test-prospect",
    platform: str = "LinkedIn",
) -> Evidence:
    hit = SearchHit(
        url=url,
        title=f"{name} - {headline} | {platform}",
        snippet=snippet or f"{headline} · Location: {location}",
        source="serper",
    )
    return Evidence(
        name=name,
        location=location,
        platform=platform,
        url=url,
        hit=hit,
        topical_text=f"{headline} {snippet}",
        headline=headline,
    )


# ==============================================================================
# 1. Geographic Validation Regressions (D1)
# ==============================================================================


def test_d1_rejects_west_new_jersey_for_new_york_state_query():
    """Exact confirmed defect D1: West New York, NJ must not be accepted for NY State."""
    intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city=None, state="New York", country="USA"),
        target_type="individual",
    )
    nj_profile = make_evidence(
        name="John Doe",
        location="West New York, New Jersey, United States",
        headline="Digital Marketing Agency Owner",
    )
    assert not location_matches(intent, nj_profile)
    reason, score = score_evidence(intent, nj_profile)
    assert reason == "location"
    assert score == 0


def test_d1_rejects_west_new_jersey_for_new_york_city_query():
    """West New York, NJ is a separate town and not New York City."""
    intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="New York City", state="New York", country="USA"),
        target_type="individual",
    )
    nj_profile = make_evidence(
        name="John Doe",
        location="West New York, New Jersey, United States",
        headline="Digital Marketing Agency Owner",
    )
    assert not location_matches(intent, nj_profile)


def test_d1_rejects_ambiguous_state_only_label_for_explicit_nyc_query():
    """Explicit NYC query must reject ambiguous 'New York, United States' state label."""
    intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="New York City", state="New York", country="USA"),
        target_type="individual",
    )
    state_only_profile = make_evidence(
        name="Jane Doe",
        location="New York, United States",
        headline="Digital Marketing Agency Owner",
    )
    assert not location_matches(intent, state_only_profile)


def test_d1_accepts_ambiguous_state_label_for_new_york_state_query():
    """New York State query accepts 'New York, United States'."""
    intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city=None, state="New York", country="USA"),
        target_type="individual",
    )
    state_profile = make_evidence(
        name="Jane Doe",
        location="New York, United States",
        headline="Digital Marketing Agency Owner",
    )
    assert location_matches(intent, state_profile)


def test_d1_cazenovia_accepted_for_ny_state_but_rejected_for_nyc():
    """Cazenovia, NY (like Sue Bookhout) belongs to NY State, but not NYC."""
    ny_state_intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city=None, state="New York", country="USA"),
        target_type="individual",
    )
    nyc_intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="New York City", state="New York", country="USA"),
        target_type="individual",
    )
    cazenovia_profile = make_evidence(
        name="Sue Bookhout",
        location="Cazenovia, New York, United States",
        headline="Owner, Best Day Digital",
    )
    assert location_matches(ny_state_intent, cazenovia_profile)
    assert not location_matches(nyc_intent, cazenovia_profile)


def test_d1_nyc_accepted_for_both_nyc_and_ny_state():
    """New York, NY belongs to both NYC and NY State."""
    ny_state_intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city=None, state="New York", country="USA"),
        target_type="individual",
    )
    nyc_intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="New York City", state="New York", country="USA"),
        target_type="individual",
    )
    nyc_profile = make_evidence(
        name="NYC Owner",
        location="New York, New York, United States",
        headline="Digital Marketing Agency Owner",
    )
    assert location_matches(ny_state_intent, nyc_profile)
    assert location_matches(nyc_intent, nyc_profile)


def test_d1_rejects_metropolitan_sprawl_for_city_query():
    """'Washington DC-Baltimore Area' must be rejected for a Washington DC city query."""
    intent = Intent(
        audience="football lovers",
        interest="football",
        profession=None,
        industry=None,
        location=Location(city="Washington", state="DC", country="USA"),
        target_type="individual",
    )
    sprawl_profile = make_evidence(
        name="DC Fan",
        location="Washington DC-Baltimore Area",
        headline="Football enthusiast",
    )
    assert not location_matches(intent, sprawl_profile)


def test_d1_ground_intent_deterministic_disambiguation():
    """ground_intent provides deterministic resolution for NYC, NY State, and unqualified NY."""
    base_intent = Intent(
        audience="digital marketing agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="New York", state=None, country="USA"),
        target_type="individual",
    )

    # 1. Explicit New York State
    grounded_state = ground_intent("Digital marketing agency owners in New York State USA", base_intent)
    assert grounded_state.location.city is None
    assert grounded_state.location.state == "New York"
    assert grounded_state.location.country == "USA"

    # 2. Explicit New York City
    grounded_city = ground_intent("Digital marketing agency owners in New York City USA", base_intent)
    assert grounded_city.location.city == "New York City"
    assert grounded_city.location.state == "New York"

    # 3. Unqualified New York USA defaults deterministically to New York City
    grounded_default = ground_intent("Digital marketing agency owners in New York USA", base_intent)
    assert grounded_default.location.city == "New York City"
    assert grounded_default.location.state == "New York"


# ==============================================================================
# 2. Entity-Type Validation Regressions (D2)
# ==============================================================================


def test_d2_rejects_organization_headline_for_individual_query():
    """Exact confirmed defect D2: X profile explicitly describing an organization rejected."""
    intent = Intent(
        audience="football lovers",
        interest="football",
        profession=None,
        industry=None,
        location=Location(city="Washington", state="DC", country="USA"),
        target_type="individual",
    )
    org_profile = make_evidence(
        name="DC Football Society",
        location="Washington, District of Columbia, United States",
        headline="The official organization for football enthusiasts in Washington DC",
        platform="X",
        url="https://x.com/dcfootballsociety",
    )
    reason, score = score_evidence(intent, org_profile)
    assert reason == "relevance"
    assert score == 0


def test_d2_rejects_community_and_fans_names_for_individual_query():
    """Profiles whose name indicates an organization/club/community are rejected for individuals."""
    intent = Intent(
        audience="football lovers",
        interest="football",
        profession=None,
        industry=None,
        location=Location(city="Washington", state="DC", country="USA"),
        target_type="individual",
    )
    for bad_name in ["DC Football Club", "Washington Football Fans", "Football Enthusiasts Group"]:
        profile = make_evidence(
            name=bad_name,
            location="Washington, District of Columbia, United States",
            headline="Loving football every weekend",
            platform="X",
            url=f"https://x.com/{bad_name.lower().replace(' ', '')}",
        )
        reason, score = score_evidence(intent, profile)
        assert reason == "relevance", f"Expected {bad_name} to be rejected"
        assert score == 0


def test_d2_accepts_genuine_individual_for_individual_query():
    """An individual with personal name and interest is accepted."""
    intent = Intent(
        audience="football lovers",
        interest="football",
        profession=None,
        industry=None,
        location=Location(city="Washington", state="DC", country="USA"),
        target_type="individual",
    )
    individual_profile = make_evidence(
        name="Marcus Vance",
        location="Washington, District of Columbia, United States",
        headline="Football lover and amateur analyst",
        platform="X",
        url="https://x.com/marcusvance",
    )
    reason, score = score_evidence(intent, individual_profile)
    assert reason == "accepted"
    assert score > 0


def test_d2_rejects_linkedin_in_profile_for_business_query():
    """When target_type is business, personal /in/ profile is rejected."""
    intent = Intent(
        audience="digital marketing agencies",
        interest=None,
        profession=None,
        industry="digital marketing",
        location=Location(city="London", state=None, country="UK"),
        target_type="business",
    )
    personal_profile = make_evidence(
        name="John Marketer",
        location="London, United Kingdom",
        headline="Digital marketing specialist",
        platform="LinkedIn",
        url="https://www.linkedin.com/in/johnmarketer",
    )
    reason, score = score_evidence(intent, personal_profile)
    assert reason == "relevance"
    assert score == 0


# ==============================================================================
# 3. Current Professional Role Validation Regressions (D3)
# ==============================================================================


def test_d3_rejects_former_co_owner_and_temporal_qualifiers():
    """Exact confirmed defect D3: former co-owner headline is rejected for current owner query."""
    intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    for bad_headline in [
        "Former Co-Owner at Elm Studio Digital Marketing Agency",
        "Ex-Owner at Elm Studio Digital Marketing Agency",
        "Previous Owner & Founder at Digital Marketing Agency",
        "Past Founder of Digital Marketing Agency",
        "Prior Owner at Growth Studio Digital Marketing Agency",
    ]:
        former_profile = make_evidence(
            name="Daniel Finch",
            location="London, United Kingdom",
            headline=bad_headline,
            platform="LinkedIn",
        )
        reason, score = score_evidence(intent, former_profile)
        assert reason == "audience", f"Expected '{bad_headline}' to be rejected for role"
        assert score == 0


def test_d3_does_not_reject_valid_current_role_with_prior_experience():
    """A valid current owner who also mentions prior experience in another role must be accepted."""
    intent = Intent(
        audience="agency owners",
        interest=None,
        profession="owner",
        industry="digital marketing",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    valid_profile = make_evidence(
        name="Daniel Finch",
        location="London, United Kingdom",
        headline="Digital Marketing Agency Owner at Elm Studio | Former Marketing Director at BigCorp",
        platform="LinkedIn",
    )
    reason, score = score_evidence(intent, valid_profile)
    assert reason == "accepted"
    assert score > 0


def test_d3_leadership_verification_rejects_former_owner_fixture():
    """In leadership fallback verification, a profile with 'Former Co-Owner' is rejected."""
    intent = {
        "audience": "agency owners",
        "profession": "owner",
        "interest": None,
        "industry": "digital marketing",
        "location": {"city": "London", "state": None, "country": "UK"},
        "target_type": "individual",
    }

    def handler(request):
        body = json.loads(request.content)
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"text": json.dumps(intent)}]},
                        }
                    ]
                },
            )
        q = body["q"]
        if "leadership OR about OR interview" in q:
            return httpx.Response(
                200,
                json={
                    "organic": [
                        {
                            "link": "https://elmstudio.example/about",
                            "title": "About Elm Studio | Digital Marketing Agency",
                            "snippet": "Daniel Finch, owner of Elm Studio. A digital marketing agency in London.",
                        }
                    ]
                },
            )
        if '"daniel finch" "elm studio"' in q:
            return httpx.Response(
                200,
                json={
                    "organic": [
                        {
                            "link": "https://linkedin.com/in/daniel-finch",
                            "title": "Daniel Finch - Former Co-Owner at Elm Studio | LinkedIn",
                            "snippet": "Former Co-Owner at Elm Studio · Location: London, UK",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"organic": []})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            key = SecretStr("fixture")
            pipeline = DiscoveryPipeline(
                GeminiIntent(client, key, "gemini-test"),
                SearchIndex(client, "serper", key),
            )
            async def mock_query_intent(q, t):
                return Intent.model_validate(intent)
            pipeline.query_intent = mock_query_intent
            return await pipeline.discover("Digital marketing agency owners in London UK")

    prospects = asyncio.run(run())
    assert len(prospects) == 0, "Former co-owner must be rejected by leadership verification"


# ==============================================================================
# 4. Security, Quota & Schema Regressions (S1, D4, D8)
# ==============================================================================


def test_d8_response_schema_enforces_count_invariants():
    """DiscoveryResponse rejects negative counts and count/prospects mismatch."""
    prospect = Prospect(
        name="Jane Doe",
        location="London, UK",
        social_link=[SocialLink(platform="LinkedIn", link="https://www.linkedin.com/in/janedoe")],
    )

    # Valid matching count
    res = DiscoveryResponse(
        query="Startup founders in London UK",
        total_prospects=1,
        prospects=[prospect],
    )
    assert res.total_prospects == 1

    # Negative count rejected
    with pytest.raises(ValidationError):
        DiscoveryResponse(
            query="Startup founders in London UK",
            total_prospects=-1,
            prospects=[],
        )

    # Mismatched count rejected
    with pytest.raises(ValidationError, match="total_prospects must equal"):
        DiscoveryResponse(
            query="Startup founders in London UK",
            total_prospects=5,
            prospects=[prospect],
        )


def test_d4_provider_error_envelope_raises_and_not_cached():
    """Serper 200 envelope with 'error' raises ProviderError and is not cached as empty success."""
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "searchParameters": {"q": "test"},
                "error": "Unauthorized or quota exceeded",
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            index = SearchIndex(client, "serper", SecretStr("test-key"))
            with pytest.raises(ProviderError, match="provider_error"):
                await index.search("site:linkedin.com/in/ test")
            # Verify not cached as empty hits
            assert index.cached_hits("site:linkedin.com/in/ test") is None

    asyncio.run(run())
    assert calls == 1


def test_s1_rate_limiting_per_client_isolation():
    """Single client cannot exhaust quota for another client."""
    budget = DiscoveryBudget(
        capacity=8,
        per_minute=12,
        concurrency=4,
        client_capacity=2,
        client_per_minute=0,  # No refill during test
    )

    client_a = "192.168.1.10"
    client_b = "192.168.1.20"

    # Client A consumes its 2 tokens
    assert budget.acquire(client_a)
    budget.release()
    assert budget.acquire(client_a)
    budget.release()

    # Client A is now throttled
    assert not budget.acquire(client_a)

    # Client B still has full quota available
    assert budget.acquire(client_b)
    budget.release()


def test_s1_get_client_id_handles_x_forwarded_for():
    """Render's X-Forwarded-For is properly parsed to isolate client IP."""
    class DummyRequest:
        headers = {"x-forwarded-for": "203.0.113.195, 70.41.3.18, 150.172.238.178"}
        client = None

    client_id = get_client_id(DummyRequest())
    assert client_id == "203.0.113.195"


def test_s1_get_client_id_prefers_cf_connecting_ip_over_spoofed_forwarded():
    """Render/Cloudflare CF-Connecting-IP takes precedence over spoofed X-Forwarded-For."""
    class DummyRequest:
        headers = {
            "cf-connecting-ip": "198.51.100.5",
            "x-forwarded-for": "203.0.113.1, 10.0.0.1",
        }
        client = None

    client_id = get_client_id(DummyRequest())
    assert client_id == "198.51.100.5"


def test_s1_get_client_id_ignores_proxy_headers_on_direct_public_connection():
    """Direct public connection to server ignores untrusted proxy headers."""
    class ClientPeer:
        host = "93.184.216.34"

    class DummyRequest:
        headers = {
            "cf-connecting-ip": "203.0.113.1",
            "x-forwarded-for": "203.0.113.2",
        }
        client = ClientPeer()

    client_id = get_client_id(DummyRequest())
    assert client_id == "93.184.216.34"


def test_s1_get_client_id_skips_malformed_ips():
    """Malformed or invalid IPs in headers are safely ignored."""
    class DummyRequest:
        headers = {
            "x-forwarded-for": "<script>alert(1)</script>, not-an-ip, 192.0.2.1",
        }
        client = None

    client_id = get_client_id(DummyRequest())
    assert client_id == "192.0.2.1"


def test_s1_rate_limit_bounded_storage_under_high_client_volume():
    """Client token storage is strictly bounded at 512 entries even with 1000 unique client IDs."""
    budget = DiscoveryBudget(
        capacity=1000,
        per_minute=1000,
        concurrency=1000,
        client_capacity=4,
        client_per_minute=6,
    )
    for i in range(1000):
        client_ip = f"10.0.{i // 256}.{i % 256}"
        assert budget.acquire(client_ip)
        budget.release()

    assert len(budget.client_tokens) == 512


def test_s1_global_provider_budget_enforced_when_client_quota_remains():
    """Global provider budget blocks acquisition when global tokens exhausted, regardless of client quota."""
    budget = DiscoveryBudget(
        capacity=2,
        per_minute=0,
        concurrency=4,
        client_capacity=10,
        client_per_minute=10,
    )
    # Consume both global tokens with Client A
    assert budget.acquire("client_a")
    budget.release()
    assert budget.acquire("client_a")
    budget.release()

    # Client B has never made a request, but global budget is depleted
    assert not budget.acquire("client_b")


def test_s1_global_concurrency_limit_enforced():
    """Global active concurrency limit blocks acquisition when active requests reach capacity."""
    budget = DiscoveryBudget(
        capacity=10,
        per_minute=10,
        concurrency=2,
        client_capacity=10,
        client_per_minute=10,
    )
    assert budget.acquire("client_a")
    assert budget.acquire("client_b")
    # Concurrency reached (2 active)
    assert not budget.acquire("client_c")

    # Releasing one allows new acquisition
    budget.release()
    assert budget.acquire("client_c")
    budget.release()
    budget.release()


def test_search_index_in_flight_coalescing_and_cancellation():
    """In-flight coalescing shares task, and cancellation of one caller does not cancel the shared task."""
    calls = 0
    entered = asyncio.Event()
    proceed = asyncio.Event()

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "searchParameters": {"q": "test"},
                "organic": [
                    {
                        "link": "https://example.com",
                        "title": "Example Title",
                        "snippet": "example snippet",
                    }
                ],
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            index = SearchIndex(client, "serper", SecretStr("test-key"))
            execute_orig = index._execute_search

            async def slow_execute(query):
                entered.set()
                await proceed.wait()
                return await execute_orig(query)

            index._execute_search = slow_execute

            # Start caller 1 and wait until it registers and enters execution
            task1 = asyncio.create_task(index.search("query-1"))
            await entered.wait()

            # Start caller 2 which joins the in-flight task
            task2 = asyncio.create_task(index.search("query-1"))
            await asyncio.sleep(0)

            # Cancel caller 1
            task1.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task1

            # Allow search to proceed
            proceed.set()

            # Caller 2 should complete successfully with results
            hits = await task2
            assert len(hits) == 1
            assert hits[0].url == "https://example.com"
            assert hits[0].title == "Example Title"

            # In-flight map should be cleaned up
            assert len(index._in_flight) == 0

    asyncio.run(run())
    assert calls == 1


def test_search_index_in_flight_exception_propagation():
    """ProviderError in search is propagated to all coalesced callers and in-flight is cleaned up."""
    calls = 0
    entered = asyncio.Event()
    proceed = asyncio.Event()

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(400, text="Bad Request")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            index = SearchIndex(client, "serper", SecretStr("test-key"))
            execute_orig = index._execute_search

            async def slow_execute(query):
                entered.set()
                await proceed.wait()
                return await execute_orig(query)

            index._execute_search = slow_execute

            task1 = asyncio.create_task(index.search("query-err"))
            await entered.wait()

            task2 = asyncio.create_task(index.search("query-err"))
            await asyncio.sleep(0)

            proceed.set()

            results = await asyncio.gather(task1, task2, return_exceptions=True)
            assert isinstance(results[0], ProviderError)
            assert isinstance(results[1], ProviderError)

            assert len(index._in_flight) == 0

    asyncio.run(run())
    assert calls == 1


# ==============================================================================
# 5. Multi-Platform Discovery & Contact Extraction Regressions
# ==============================================================================


def test_multi_platform_x_profile_extraction():
    """X profiles with 'Name (@handle) / X' title are properly extracted with clean names."""
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/anthonyrose",
        title="Anthony Rose (@anthonyrose) / X",
        snippet="Founder & CEO of SeedLegals. London, UK. seedlegals.com",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Anthony Rose"
    assert profile.platform == "X"
    assert profile.url == "https://x.com/anthonyrose"
    assert profile.location == "London, UK"


def test_multi_platform_threads_net_profile_extraction():
    """Threads profiles on threads.net with 'Name • Tagline (@handle)' are properly extracted."""
    rule = next(r for r in PROFILE_RULES if r.platform == "Threads")
    hit = SearchHit(
        url="https://www.threads.net/@thenashvilleblondie",
        title="Tally Bevis • The Nashville Blondie (@thenashvilleblondie)",
        snippet="Nashville & London startup founder ☆ MSc Entrepreneurship, UCL ☆ owner of Electrofy marketing agency. 917 Followers.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Tally Bevis"
    assert profile.platform == "Threads"
    assert profile.url == "https://www.threads.net/@thenashvilleblondie"
    assert profile.location == "London"


def test_multi_platform_instagram_contact_extraction():
    """Instagram profiles with public contact info in bio extract verified Email SocialLinks."""
    rule = next(r for r in PROFILE_RULES if r.platform == "Instagram")
    hit = SearchHit(
        url="https://www.instagram.com/elensham/",
        title="Elena | London (@elensham) • Instagram photos and videos",
        snippet="210K followers · 361 following · 3551 posts · @elensham: “• London life, travel, lifestyle, food, architecture • Contact: elensham@gmail.com • Co-founder ...",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Elena"
    assert profile.platform == "Instagram"
    assert profile.location == "London"
    assert len(profile.business_contacts) == 1
    assert profile.business_contacts[0].platform == "Email"
    assert profile.business_contacts[0].link == "mailto:elensham@gmail.com"


def test_multi_platform_bio_role_qualification():
    """Non-LinkedIn bio containing current role qualifies candidate under strict relevance rules."""
    intent = Intent(
        audience="startup founders",
        interest=None,
        profession="founder",
        industry="startup",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "Threads")
    hit = SearchHit(
        url="https://www.threads.net/@charlie_beveridge",
        title="Charlie Beveridge (@charlie_beveridge)",
        snippet="147 Followers • 17 Threads • Bali / London 🏙️ Tech startup founder 🏋️‍♀️ ‍♀️Sports lover Thinker",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert reason == "accepted"
    assert score > 0


def test_multi_platform_cross_platform_identity_consolidation():
    """Reciprocal/explicit cross-platform links for same individual consolidate into single multi-link prospect."""
    rule_li = next(r for r in PROFILE_RULES if r.platform == "LinkedIn")
    rule_x = next(r for r in PROFILE_RULES if r.platform == "X")

    hit_li = SearchHit(
        url="https://www.linkedin.com/in/anthonyrose",
        title="Anthony Rose - Founder & CEO at SeedLegals | LinkedIn",
        snippet="Founder & CEO at SeedLegals · Location: London, UK. Twitter: https://x.com/anthonyrose",
        source="serper",
    )
    hit_x = SearchHit(
        url="https://x.com/anthonyrose",
        title="Anthony Rose (@anthonyrose) / X",
        snippet="Founder & CEO of SeedLegals. London, UK. LinkedIn: https://www.linkedin.com/in/anthonyrose",
        source="serper",
    )

    prof_li = extract_profile(rule_li, hit_li)
    prof_x = extract_profile(rule_x, hit_x)

    prospects = consolidate([(10, prof_li), (9, prof_x)])
    assert len(prospects) == 1
    assert prospects[0].name == "Anthony Rose"
    assert prospects[0].location == "London, UK"
    assert len(prospects[0].social_link) == 2
    platforms = {link.platform for link in prospects[0].social_link}
    assert platforms == {"LinkedIn", "X"}


def test_multi_platform_does_not_consolidate_unrelated_individuals():
    """Unrelated individuals with different names or locations are not consolidated."""
    rule_li = next(r for r in PROFILE_RULES if r.platform == "LinkedIn")
    rule_x = next(r for r in PROFILE_RULES if r.platform == "X")

    hit_li = SearchHit(
        url="https://www.linkedin.com/in/alice-smith",
        title="Alice Smith - Founder | LinkedIn",
        snippet="Founder. Location: London, UK.",
        source="serper",
    )
    hit_x = SearchHit(
        url="https://x.com/bob_smith",
        title="Bob Smith (@bobsmith) / X",
        snippet="Founder. Location: London, UK.",
        source="serper",
    )

    prof_li = extract_profile(rule_li, hit_li)
    prof_x = extract_profile(rule_x, hit_x)

    prospects = consolidate([(10, prof_li), (9, prof_x)])
    assert len(prospects) == 2
    assert prospects[0].name == "Alice Smith"
    assert prospects[1].name == "Bob Smith"


def test_d2_rejects_stealth_startup_spy_newsletter():
    """Newsletters, bots, and curation accounts like 'Stealth Startup Spy' must be rejected for individual queries."""
    intent = Intent(
        audience="startup founders",
        interest=None,
        profession="founder",
        industry="startup",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/stealthstartups",
        title="Stealth Startup Spy (@stealthstartups) / X",
        snippet="Tracking stealth startups in London, UK. Weekly newsletter curating stealth startup founders.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert score == 0
    assert reason in {"relevance", "audience"}


def test_d2_rejects_it_solutions_and_question_pitch_rowwebs():
    """Agencies asking 'Are you a Restaurant Owner?' like RowWebs must be rejected for individual owner queries."""
    intent = Intent(
        audience="restaurant owners",
        interest=None,
        profession="owner",
        industry="restaurant",
        location=Location(city="Dubai", state=None, country="UAE"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/rowwebs",
        title="RowWebs - WebsRow IT Solutions",
        snippet="Dubai, United Arab Emirates. Are you a Restaurant Owner? OR Manager. We build websites.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert score == 0
    assert reason in {"relevance", "audience"}


def test_d2_rejects_saas_company_and_case_study_jalebi_io():
    """Software/domain products with customer case studies like 'jalebi.io' must be rejected for individual queries."""
    intent = Intent(
        audience="restaurant owners",
        interest=None,
        profession="owner",
        industry="restaurant",
        location=Location(city="Dubai", state=None, country="UAE"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/getjalebi",
        title="jalebi.io | جليبى (Techstars '22) (@GetJalebi) / X",
        snippet="Dubai, United Arab Emirates. The restaurant operating system. Meet Omar, a pizza lover turned restaurant owner.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert score == 0
    assert reason in {"relevance", "audience"}


def test_d3_rejects_journalist_tweeting_story_david_tusing():
    """Journalists tweeting story headlines about restaurant owners must not be accepted as restaurant owners."""
    intent = Intent(
        audience="restaurant owners",
        interest=None,
        profession="owner",
        industry="restaurant",
        location=Location(city="Dubai", state=None, country="UAE"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/davidtusing",
        title="David Tusing (@DavidTusing) / X",
        snippet="Views expressed are my own. Dubai, United Arab Emirates. thenationalnews.com · Joined July 2020 · #Filipina entrepreneur's journey from poverty to restaurant owner in the #UAE",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert score == 0
    assert reason == "audience"


def test_d2_rejects_fan_page_cricket_lover():
    """Fan pages or community channels named 'Cricket Lover' or 'Cricket Army' must be rejected for individual queries."""
    intent = Intent(
        audience="cricket lovers",
        interest="Cricket",
        profession=None,
        industry=None,
        location=Location(city="Ahmedabad", state=None, country="India"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "Facebook")
    for bad_name in ["Cricket Lover", "Cricket Army", "Indian Cricket Lovers"]:
        hit = SearchHit(
            url="https://www.facebook.com/100085859155726",
            title=f"{bad_name} | Ahmedabad",
            snippet="Cricket lover videos and highlights in Ahmedabad.",
            source="serper",
        )
        profile = extract_profile(rule, hit)
        if profile is not None:
            reason, score = score_evidence(intent, profile)
            assert score == 0
            assert reason in {"relevance", "audience"}


def test_d2_rejects_youtube_shorts_channel_syam_fact_short():
    """YouTube content channels like 'syam fact short' must be rejected for individual queries."""
    intent = Intent(
        audience="cricket lovers",
        interest="Cricket",
        profession=None,
        industry=None,
        location=Location(city="Ahmedabad", state=None, country="India"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "YouTube")
    hit = SearchHit(
        url="https://www.youtube.com/@syam_fact_short",
        title="syam fact short",
        snippet="Ahmedabad, India. Daily cricket facts and shorts videos.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert score == 0
    assert reason in {"relevance", "audience"}


def test_d3_rejects_chef_headline_under_restaurant_owner_query():
    """An executive chef whose resume bullet describes working with a restaurant owner is not an owner."""
    intent = Intent(
        audience="restaurant owners",
        interest=None,
        profession="owner",
        industry="restaurant",
        location=Location(city="Dubai", state=None, country="UAE"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "LinkedIn")
    hit = SearchHit(
        url="https://www.linkedin.com/in/ananthu-raj-01635a419",
        title="Ananthu Raj - Executive Chef",
        snippet="Executive Chef. mumkin restaurant karama. Dubai, United Arab Emirates ... restaurant owner. *Planning and directing food preparation ...",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    reason, score = score_evidence(intent, profile)
    assert score == 0
    assert reason == "audience"


def test_contact_extraction_rejects_platform_domains_and_generic_service_addresses():
    """Snippet contact extractor ignores third-party platform emails and generic help/support inboxes."""
    snippet = "Contact: support@x.com, help@threads.net, info@restaurant.com, personal booking: booking@johndoe.com, call: +12025550199"
    contacts = extract_contacts_from_snippet(snippet)
    links = [c.link for c in contacts]
    assert "mailto:support@x.com" not in links
    assert "mailto:help@threads.net" not in links
    assert "mailto:info@restaurant.com" not in links
    assert "mailto:booking@johndoe.com" in links
    assert "tel:+12025550199" in links


def test_x_title_handle_reconciles_to_human_name_jonathan_adkins():
    """Social profile titles formatted as '<handle> - <Full Name>' extract the full name."""
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/jraindc",
        title="jraindc - Jonathan Adkins",
        snippet="College football lover. Washington, DC.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Jonathan Adkins"


def test_positive_anthony_rose_x_startup_founder():
    """Legitimate individual founder on X is accepted without requiring redundant literal 'startup' word."""
    intent = Intent(
        audience="startup founders",
        interest=None,
        profession="founder",
        industry="startup",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/anthonyrose",
        title="Anthony Rose (@anthonyrose) / X",
        snippet="Founder & CEO of SeedLegals. Location: London, UK. Helping businesses grow.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Anthony Rose"
    reason, score = score_evidence(intent, profile)
    assert reason == "accepted"
    assert score > 0


def test_positive_jonathan_adkins_x_washington_football_lover():
    """Legitimate individual football lover in Washington DC on X is accepted."""
    intent = Intent(
        audience="football lovers",
        interest="Football",
        profession=None,
        industry=None,
        location=Location(city="Washington DC", state=None, country="USA"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "X")
    hit = SearchHit(
        url="https://x.com/jraindc",
        title="jraindc - Jonathan Adkins",
        snippet="Policy, media and college football lover. Husband to Ben, Dog Dad to Chester. Washington, DC.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Jonathan Adkins"
    assert profile.location == "Washington, DC"
    reason, score = score_evidence(intent, profile)
    assert reason == "accepted"
    assert score > 0


def test_positive_tally_bevis_threads_london_startup_founder():
    """Legitimate individual startup founder on Threads is accepted with clean name."""
    intent = Intent(
        audience="startup founders",
        interest=None,
        profession="founder",
        industry="startup",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "Threads")
    hit = SearchHit(
        url="https://www.threads.net/@thenashvilleblondie",
        title="Tally Bevis • The Nashville Blondie (@thenashvilleblondie)",
        snippet="Nashville & London startup founder ☆ MSc Entrepreneurship, UCL ☆ London, UK. 917 Followers.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Tally Bevis"
    reason, score = score_evidence(intent, profile)
    assert reason == "accepted"
    assert score > 0


def test_positive_g_s_banna_threads_ahmedabad_cricket_lover():
    """Legitimate individual cricket enthusiast in Ahmedabad on Threads is accepted."""
    intent = Intent(
        audience="cricket lovers",
        interest="Cricket",
        profession=None,
        industry=None,
        location=Location(city="Ahmedabad", state=None, country="India"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "Threads")
    hit = SearchHit(
        url="https://www.threads.net/@its_g_s_banna",
        title="G S Banna (@its_g_s_banna)",
        snippet="I love cricket music lover. Live in Ahmedabad, India.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "G S Banna"
    reason, score = score_evidence(intent, profile)
    assert reason == "accepted"
    assert score > 0


def test_positive_vansh_naik_youtube_ahmedabad_cricket():
    """Legitimate individual cricket analysis channel creator on YouTube is accepted."""
    intent = Intent(
        audience="cricket lovers",
        interest="Cricket",
        profession=None,
        industry=None,
        location=Location(city="Ahmedabad", state=None, country="India"),
        target_type="individual",
    )
    rule = next(r for r in PROFILE_RULES if r.platform == "YouTube")
    hit = SearchHit(
        url="https://www.youtube.com/@vanshnaik24",
        title="Vansh Naik",
        snippet="Vansh Naik. @vanshnaik24. 36 videos. Know a Lot About Cricket So Talking About Cricket analysis in Ahmedabad.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Vansh Naik"
    reason, score = score_evidence(intent, profile)
    assert reason == "accepted"
    assert score > 0


def test_frontend_app_js_platform_domains_and_icons_contract():
    """Verify app.js includes correct domain rules, icons, and Threads domain variants."""
    app_js = Path("app/static/app.js").read_text(encoding="utf-8")
    # All 9 platform names must be in icons
    for platform in ("LinkedIn", "X", "YouTube", "Instagram", "Facebook", "Threads", "WhatsApp", "Email", "Phone"):
        assert f"{platform}:" in app_js

    # Threads domain validation must support threads.net
    assert "threads.net" in app_js
    assert "www.threads.net" in app_js
    # Must not contain the defective single threads.com restriction
    assert 'Threads: "www.threads.com"' not in app_js

    # safeLink must handle case-insensitivity and domain arrays
    assert "getPlatformKey" in app_js
    assert "profile-links-unavailable" in app_js


def test_entity_rejection_for_flagged_candidates_on_individual_queries():
    """Verify specific organization/media/descriptor accounts are strictly rejected for individual requests."""
    intent_founder = Intent(
        audience="Startup founders",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
        profession="founder",
        interest=None,
        industry="technology",
    )
    intent_trainer = Intent(
        audience="Fitness trainers",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
        profession="fitness trainer",
        interest=None,
        industry=None,
    )
    intent_photo = Intent(
        audience="Photographers",
        location=Location(city="Dubai", state=None, country="UAE"),
        target_type="individual",
        profession="photographer",
        interest=None,
        industry=None,
    )

    fb_rule = next(r for r in PROFILE_RULES if r.platform == "Facebook")
    ig_rule = next(r for r in PROFILE_RULES if r.platform == "Instagram")
    yt_rule = next(r for r in PROFILE_RULES if r.platform == "YouTube")

    # 1. Founder and Lightning (Venture studio / corporate page on Facebook)
    p_fnl = extract_profile(
        fb_rule,
        SearchHit(
            url="https://www.facebook.com/founderandlightning",
            title="Founder and Lightning | London",
            snippet="We work with founders who are looking to build something new and transformative. If you're looking to start your own business",
            source="serper",
        ),
    )
    assert p_fnl is not None
    reason, score = score_evidence(intent_founder, p_fnl)
    assert score == 0, "Founder and Lightning must be rejected as an organization for individual query"

    # 2. Founder Diaries (Media / content brand on Instagram)
    p_diaries = extract_profile(
        ig_rule,
        SearchHit(
            url="https://www.instagram.com/thelondonfounder",
            title="Founder Diaries (@thelondonfounder) • Instagram",
            snippet="Founder Diaries. Entrepreneur. We keep it real here BTS of building @breadandbutterapp. London, UK.",
            source="serper",
        ),
    )
    assert p_diaries is not None
    reason, score = score_evidence(intent_founder, p_diaries)
    assert score == 0, "Founder Diaries must be rejected as a content brand for individual query"

    # 3. Brandon Carter Victory Vlogs (Vlog channel / US-based creator)
    p_brandon = extract_profile(
        yt_rule,
        SearchHit(
            url="https://www.youtube.com/@brandoncartervictoryvlogs264",
            title='Brandon Carter "Victory Vlogs"',
            snippet="Brandon Carter is an entrepreneur and the CEO and founder of BroLaboratories, a successful sports supplement company. London workout.",
            source="serper",
        ),
    )
    assert p_brandon is not None
    reason, score = score_evidence(intent_trainer, p_brandon)
    assert score == 0, "Brandon Carter Victory Vlogs must be rejected as a vlog channel for individual query"

    # 4. Dubai Event Photographer (Pure query/role descriptor without personal name)
    p_dubai_photo = extract_profile(
        yt_rule,
        SearchHit(
            url="https://www.youtube.com/@dubaieventphotographer",
            title="Dubai Event Photographer",
            snippet="Professional event photographer in Dubai offering corporate and event photography services.",
            source="serper",
        ),
    )
    assert p_dubai_photo is not None
    reason, score = score_evidence(intent_photo, p_dubai_photo)
    assert score == 0, "Dubai Event Photographer must be rejected as a pure role/service title for individual query"


def test_contact_discovery_email_phone_whatsapp_independent_verification():
    """Verify independent extraction, normalization, and validation of Email, Phone, and WhatsApp."""
    # 1. Email with emoji prefix
    snippet_email = "Founder & CEO. Based in London. 📧 alex.founder@startupgrowth.com. For bookings only."
    contacts = extract_contacts_from_snippet(snippet_email)
    assert len(contacts) == 1
    assert contacts[0].platform == "Email"
    assert contacts[0].link == "mailto:alex.founder@startupgrowth.com"

    # 2. Rejects generic organizational inboxes on personal profile
    snippet_generic = "London fitness coach. Email: info@fitnesshub.com or support@fitnesshub.com"
    assert extract_contacts_from_snippet(snippet_generic) == ()

    # 3. Rejects platform domains
    snippet_platform = "Follow me! Contact: alex@instagram.com or bookings@threads.net"
    assert extract_contacts_from_snippet(snippet_platform) == ()

    # 4. Phone with direct keyword and E.164 normalization
    snippet_phone = "Personal Trainer London. Personal Tel: +442079460912. Call for consultations."
    contacts_phone = extract_contacts_from_snippet(snippet_phone)
    assert len(contacts_phone) == 1
    assert contacts_phone[0].platform == "Phone"
    assert contacts_phone[0].link == "tel:+442079460912"

    # 5. WhatsApp never inferred from plain phone number
    assert not any(c.platform == "WhatsApp" for c in contacts_phone)

    # 6. WhatsApp explicitly published
    snippet_wa = "Dubai Photographer. WhatsApp: +971501234567 or wa.me/971501234567 for bookings."
    contacts_wa = extract_contacts_from_snippet(snippet_wa)
    assert any(c.platform == "WhatsApp" and c.link == "https://wa.me/971501234567" for c in contacts_wa)

    # 7. WhatsApp with slash delimiter
    snippet_wa_slash = "Wedding photographer in London. Call/Whatsapp+447911123456"
    contacts_wa_slash = extract_contacts_from_snippet(snippet_wa_slash)
    assert any(c.platform == "WhatsApp" and c.link == "https://wa.me/447911123456" for c in contacts_wa_slash)

    # 8. WhatsApp with 00 international exit code
    snippet_wa_exit = "Dubai Photographer WhatsApp: 00971527139080 for bookings"
    contacts_wa_exit = extract_contacts_from_snippet(snippet_wa_exit)
    assert any(c.platform == "WhatsApp" and c.link == "https://wa.me/971527139080" for c in contacts_wa_exit)

    # 9. Formatted US Phone number with dashes/parens
    snippet_phone_formatted = "Best Day Digital. Phone: (315) 333-0360. Email: sue@bestdaydigital.com"
    contacts_formatted = extract_contacts_from_snippet(snippet_phone_formatted)
    assert any(c.platform == "Phone" and c.link == "tel:+13153330360" for c in contacts_formatted)
    assert any(c.platform == "Email" and c.link == "mailto:sue@bestdaydigital.com" for c in contacts_formatted)

    # 10. WhatsApp with preposition 'on' and suffix in parentheses
    snippet_wa_prep = "Get in touch by WhatsApp on +971 55 3512345 or call us at (315) 333-0360"
    contacts_wa_prep = extract_contacts_from_snippet(snippet_wa_prep)
    assert any(c.platform == "WhatsApp" and c.link == "https://wa.me/971553512345" for c in contacts_wa_prep)
    assert any(c.platform == "Phone" and c.link == "tel:+13153330360" for c in contacts_wa_prep)

    snippet_wa_suffix = "Contact: alex@creator.com, +91 98207 46266 (WhatsApp available)"
    contacts_wa_suffix = extract_contacts_from_snippet(snippet_wa_suffix)
    assert any(c.platform == "WhatsApp" and c.link == "https://wa.me/919820746266" for c in contacts_wa_suffix)
    assert any(c.platform == "Email" and c.link == "mailto:alex@creator.com" for c in contacts_wa_suffix)


def test_contact_attribution_isolation_between_organization_and_individual():
    """Verify organization contacts are never attached to individual prospects."""
    # An organization contact hit
    hit = SearchHit(
        url="https://acmedigital.com/contact-us",
        title="Contact Acme Digital Agency",
        snippet="Business email: hello@acmedigital.com · Business phone: +12125550199 · Business whatsapp: https://wa.me/12125550199",
        source="serper",
    )
    contacts = organization_contacts(hit, "Acme Digital Agency", "acmedigital.com")
    assert len(contacts) == 3
    assert {c.platform for c in contacts} == {"Email", "Phone", "WhatsApp"}

    # An organization contact page with common labels and formatted phone
    hit_common = SearchHit(
        url="https://bestdaydigital.com/contact/",
        title="Contact - Best Day Digital Marketing",
        snippet="Phone: 1-315-333-0360 Email: info@bestdaydigital.com WhatsApp: https://wa.me/13153330360",
        source="serper",
    )
    contacts_common = organization_contacts(hit_common, "Best Day Digital Marketing", "bestdaydigital.com")
    assert len(contacts_common) == 3
    assert any(c.platform == "Email" and c.link == "mailto:info@bestdaydigital.com" for c in contacts_common)
    assert any(c.platform == "Phone" and c.link == "tel:+13153330360" for c in contacts_common)
    assert any(c.platform == "WhatsApp" and c.link == "https://wa.me/13153330360" for c in contacts_common)

    # Individual prospect consolidation never inherits organization contacts unless verified
    person_evidence = Evidence(
        name="John Doe",
        location="New York, NY",
        platform="LinkedIn",
        url="https://www.linkedin.com/in/johndoe",
        hit=SearchHit(url="https://www.linkedin.com/in/johndoe", title="John Doe - Owner", snippet="Owner at Acme Digital Agency", source="serper"),
        topical_text="Owner at Acme Digital Agency",
        headline="Owner",
        business_contacts=(),  # Person has no personal contacts in snippet
    )
    prospects = consolidate([(10, person_evidence)])
    assert len(prospects) == 1
    # Verify no contacts attached to the person
    assert [link.platform for link in prospects[0].social_link] == ["LinkedIn"]


def test_facebook_url_canonicalization_and_route_validation():
    """Verify Facebook canonicalization supports p/, people/, profile.php, business subdomains, while rejecting non-profile routes."""
    rule = next(r for r in PROFILE_RULES if r.platform == "Facebook")
    
    # 1. p/ page URL
    url_p = "https://www.facebook.com/p/Sean-McEwan-Professional-Photographer-DUBAI-100063527412483/"
    assert rule.canonical_url(url_p) == "https://www.facebook.com/p/sean-mcewan-professional-photographer-dubai-100063527412483"
    
    # 2. people/ profile URL
    url_people = "https://www.facebook.com/people/Studio-Society/61583369894506/"
    assert rule.canonical_url(url_people) == "https://www.facebook.com/people/studio-society/61583369894506"
    
    # 3. profile.php?id=... URL
    url_php = "https://www.facebook.com/profile.php?id=100063527412483"
    assert rule.canonical_url(url_php) == "https://www.facebook.com/profile.php?id=100063527412483"
    
    # 4. business.facebook.com subdomain
    url_biz = "https://business.facebook.com/celinegrassyphotography/"
    assert rule.canonical_url(url_biz) == "https://www.facebook.com/celinegrassyphotography"
    
    # 5. Profile with about subpath
    url_about = "https://www.facebook.com/celinegrassyphotography/about"
    assert rule.canonical_url(url_about) == "https://www.facebook.com/celinegrassyphotography"
    
    # 6. Rejects non-profile routes
    assert rule.canonical_url("https://www.facebook.com/groups/123456/") is None
    assert rule.canonical_url("https://www.facebook.com/events/123456/") is None
    assert rule.canonical_url("https://www.facebook.com/posts/123456/") is None
    assert rule.canonical_url("https://www.facebook.com/watch/?v=123456") is None
    assert rule.canonical_url("https://www.facebook.com/login/") is None


def test_facebook_individual_qualification_sean_mcewan():
    """Verify authentic Facebook individual photographer is correctly extracted and scored."""
    rule = next(r for r in PROFILE_RULES if r.platform == "Facebook")
    intent = Intent(
        audience="Photographers",
        interest=None,
        profession="photographer",
        industry=None,
        location=Location(city="Dubai", state=None, country="UAE"),
        target_type="individual",
    )
    hit = SearchHit(
        url="https://www.facebook.com/p/Sean-McEwan-Professional-Photographer-DUBAI-100063527412483/",
        title="Sean McEwan - Professional Photographer- DUBAI - Facebook",
        snippet="Sean McEwan - Professional Photographer- DUBAI, Dubai. 2956 followers. Sean McEwan Photography — Caring about your image.",
        source="serper",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    assert profile.name == "Sean McEwan"
    assert profile.location == "DUBAI"
    reason, score = score_evidence(intent, profile)
    assert score > 0
    assert reason == "accepted"


@pytest.mark.asyncio
async def test_candidate_contact_enrichment_subpath_attribution():
    """Verify contact enrichment safely extracts contacts from an account's own subpaths while isolating third parties."""
    from unittest.mock import AsyncMock, MagicMock

    from app.services.prospect_service import DiscoveryPipeline

    # 1. Candidate on X
    x_rule = next(r for r in PROFILE_RULES if r.platform == "X")
    x_hit = SearchHit(
        url="https://x.com/erikar_photos",
        title="Erika R. Photography (@erikar_photos) / X",
        snippet="Dubai photographer. Capturing moments in UAE.",
        source="serper",
    )
    x_candidate = extract_profile(x_rule, x_hit)
    assert x_candidate is not None
    assert len(x_candidate.business_contacts) == 0

    mock_search = MagicMock()
    mock_search.search = AsyncMock(return_value=(
        SearchHit(
            url="https://x.com/erikar_photos/status/1892837492",
            title="Erika R. Photography on X: For bookings",
            snippet="For bookings contact us at booking@erikarphotos.com or WhatsApp: +971 50 123 4567",
            source="serper",
        ),
        SearchHit(
            url="https://x.com/third_party_user/status/99999999",
            title="Third Party on X",
            snippet="Hey check out Erika! My email is spammer@other.com",
            source="serper",
        ),
    ))
    mock_search.raw_count.return_value = 2

    pipeline = DiscoveryPipeline(gemini=None, search=mock_search)  # type: ignore[arg-type]
    enriched = await pipeline.enrich_candidate_contacts(x_candidate, trace=None)
    assert len(enriched.business_contacts) == 2
    platforms = {c.platform for c in enriched.business_contacts}
    assert platforms == {"Email", "WhatsApp"}
    assert any(c.link == "mailto:booking@erikarphotos.com" for c in enriched.business_contacts)
    assert any(c.link == "https://wa.me/971501234567" for c in enriched.business_contacts)
    # Ensure third party contact was NOT attributed
    assert not any("spammer@other.com" in c.link for c in enriched.business_contacts)

    # 2. Candidate on Facebook with /about subpath
    fb_rule = next(r for r in PROFILE_RULES if r.platform == "Facebook")
    fb_hit = SearchHit(
        url="https://www.facebook.com/p/sean-mcewan-professional-photographer-dubai-100063527412483",
        title="Sean McEwan - Professional Photographer- DUBAI - Facebook",
        snippet="Sean McEwan - Professional Photographer- DUBAI, Dubai.",
        source="serper",
    )
    fb_candidate = extract_profile(fb_rule, fb_hit)
    assert fb_candidate is not None

    mock_search.search = AsyncMock(return_value=(
        SearchHit(
            url="https://www.facebook.com/p/sean-mcewan-professional-photographer-dubai-100063527412483/about",
            title="About - Sean McEwan Photography",
            snippet="Inquiries: sean@mcewanphoto.com · Call direct: +971 4 399 1234",
            source="serper",
        ),
    ))
    mock_search.raw_count.return_value = 1
    enriched_fb = await pipeline.enrich_candidate_contacts(fb_candidate, trace=None)
    assert len(enriched_fb.business_contacts) == 2
    assert {c.platform for c in enriched_fb.business_contacts} == {"Email", "Phone"}
    assert any(c.link == "mailto:sean@mcewanphoto.com" for c in enriched_fb.business_contacts)
    assert any(c.link == "tel:+97143991234" for c in enriched_fb.business_contacts)

