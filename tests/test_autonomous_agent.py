import asyncio
import json

import httpx
from pydantic import SecretStr

from app.platforms.profiles import PROFILE_RULES
from app.services.llm_service import GeminiIntent
from app.services.profile_extractor import extract_profile
from app.services.prospect_service import DiscoveryPipeline, DiscoveryTrace
from app.services.query_service import Intent
from app.services.search_service import SearchHit, SearchIndex

INTENT = Intent.model_validate({
    "audience": "SaaS founders",
    "interest": None,
    "profession": "founder",
    "industry": "SaaS",
    "location": {"city": None, "state": None, "country": "India"},
    "target_type": "individual",
    "location_aliases": ["Bengaluru", "Mumbai", "Delhi NCR"],
    "role_synonyms": ["cofounder", "startup founder"],
    "industry_synonyms": ["software as a service", "cloud software"],
    "target_entity": "individual",
    "target_count": 6,
})


def test_gemini_search_plan_is_structured_and_bounded():
    def handler(request):
        body = json.loads(request.content)
        assert "bounded" in body["systemInstruction"]["parts"][0]["text"]
        plan = {
            "strategies": ["person_first", "regional"],
            "platforms": ["LinkedIn", "X"],
            "query_variants": [
                "SaaS founder Bangalore",
                "startup cofounder Mumbai",
            ],
            "geographic_scope": ["Bengaluru", "Mumbai", "India"],
            "provider_order": ["serper", "brave"],
            "reason": "Person-first professional profiles cover this audience.",
            "target_count": 6,
            "max_rounds": 2,
        }
        return httpx.Response(
            200,
            json={
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 40,
                    "thoughtsTokenCount": 10,
                },
                "candidates": [{
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": json.dumps(plan)}]},
                }]
            },
        )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            gemini = GeminiIntent(client, SecretStr("fixture"), "gemini-test")
            return await gemini.plan_search(
                "SaaS founders in India", INTENT
            )

    plan = asyncio.run(run())
    assert plan.target_count == 6
    assert plan.max_rounds == 2
    assert plan.platforms == ["LinkedIn", "X"]
    assert "Bengaluru" in plan.geographic_scope


def test_search_index_falls_back_to_secondary_provider():
    def handler(request):
        if request.url.host == "google.serper.dev":
            return httpx.Response(429)
        if request.url.host == "api.search.brave.com":
            return httpx.Response(
                200,
                json={
                    "web": {
                        "results": [{
                            "url": "https://www.linkedin.com/in/fallback",
                            "title": "Fallback Person",
                            "description": "Founder in India",
                        }]
                    }
                },
            )
        return httpx.Response(500)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            index = SearchIndex(
                client,
                "serper",
                SecretStr("fixture"),
                fallback_provider="brave",
                fallback_key=SecretStr("fixture"),
                cache_ttl=60,
            )
            return await index.search("startup founder India")

    hits = asyncio.run(run())
    assert len(hits) == 1
    assert hits[0].source == "brave"


def test_edtech_fallback_plan_is_semantic_and_bounded():
    from app.services.agent_planner import AgentPlanner
    edtech = Intent.model_validate({
        "audience": "EdTech founders",
        "interest": "education technology",
        "profession": "founder",
        "industry": "education technology",
        "location": {"city": None, "state": None, "country": "India"},
        "target_type": "individual",
        "location_aliases": ["Bengaluru", "Mumbai", "Delhi NCR"],
        "role_synonyms": ["cofounder", "startup founder"],
        "industry_synonyms": ["edtech", "learning technology"],
        "target_count": 20,
    })
    plan = AgentPlanner.deterministic_fallback(
        "EdTech founders in India",
        edtech,
    )
    assert plan.target_count <= 20
    assert plan.max_rounds <= 3
    assert "company_first" in plan.strategies
    assert len(plan.query_variants) >= 3
    assert len(set(plan.query_variants)) == len(plan.query_variants)


class FixturePlanner:
    async def plan(self, query, intent):
        from app.services.agent_planner import SearchPlan
        return SearchPlan(
            strategies=["person_first", "regional"],
            platforms=["LinkedIn"],
            query_variants=["SaaS founder Bengaluru", "startup cofounder Mumbai"],
            geographic_scope=["Bengaluru", "Mumbai", "India"],
            provider_order=["serper", "brave"],
            reason="Person-first regional profiles in India",
            target_count=6,
            max_rounds=2,
        )


class FixtureRelevance:
    max_candidates = 8

    async def evaluate(self, query, intent, candidates):
        from app.services.relevance_evaluator import CandidateEvaluation
        return {
            candidate.url: CandidateEvaluation(
                candidate_id=candidate.url,
                accepted=True,
                entity_type="individual",
                reasons=["Candidate is a public SaaS founder in India."],
                missing_or_uncertain=[],
                match_explanation="Role and location are supported.",
            )
            for _, candidate in candidates
        }


def test_dashboard_pipeline_records_planning_rounds_and_stopping():
    rule = next(rule for rule in PROFILE_RULES if rule.platform == "LinkedIn")
    hit = SearchHit(
        url="https://www.linkedin.com/in/fixture-founder",
        title="Fixture Founder - SaaS founder",
        snippet="SaaS founder · Location: Bengaluru, India",
        source="serper",
    )
    candidate = extract_profile(rule, hit)
    assert candidate is not None

    async def run():
        async with httpx.AsyncClient() as client:
            gemini = GeminiIntent(
                client,
                SecretStr("fixture"),
                "gemini-test",
            )
            search = SearchIndex(
                client,
                "serper",
                SecretStr("fixture"),
            )
            pipeline = DiscoveryPipeline(
                gemini,
                search,
                FixtureRelevance(),
                None,
                FixturePlanner(),
                discovery_timeout=5,
                max_search_requests=6,
            )

            async def mock_query_intent(query, trace):
                return INTENT
            pipeline.query_intent = mock_query_intent

            async def mock_search_platform(
                rule,
                phrases,
                intent,
                professional_phrase,
                trace,
                round_number=1,
            ):
                assert isinstance(phrases, str)
                if round_number == 1:
                    assert "saas founder bengaluru" in phrases.lower()
                else:
                    assert (
                        "bengaluru" in phrases.lower()
                        or "mumbai" in phrases.lower()
                    )
                return [(5, candidate)] if round_number == 1 else []
            pipeline.search_platform = mock_search_platform

            trace = DiscoveryTrace()
            with_str = "SaaS founders in India"
            return await pipeline.discover(with_str, trace), trace

    prospects, trace = asyncio.run(run())
    assert trace.initial_plan is not None
    assert trace.initial_plan["platforms"] == ["LinkedIn"]
    assert len(trace.search_rounds) >= 2
    assert trace.search_rounds[0]["round"] == 1
    assert trace.search_rounds[1]["round"] == 2
    assert trace.final_stopping_reason in {
        "adaptive_round_budget_exhausted",
        "insufficient_new_results",
        "target_count_reached",
    }
