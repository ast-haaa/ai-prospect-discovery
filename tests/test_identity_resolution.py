from dataclasses import replace

from app.platforms.profiles import PROFILE_RULES
from app.services.deduplication_service import consolidate
from app.services.profile_extractor import extract_profile
from app.services.search_service import SearchHit


def candidate(platform, name, location, headline, url, snippet_extra="", corroboration=()):
    rule = next(rule for rule in PROFILE_RULES if rule.platform == platform)
    hit = SearchHit(
        url=url,
        title=f"{name} - {headline}",
        snippet=f"{headline} · Location: {location}{snippet_extra}",
        source="fixture",
    )
    profile = extract_profile(rule, hit)
    assert profile is not None
    return replace(profile, corroboration=corroboration)


class Trace:
    def __init__(self):
        self.identity_decisions = []


def test_cross_platform_identity_requires_corrobation() -> None:
    linkedin = candidate(
        "LinkedIn", "Alex Morgan", "London, UK", "Startup founder",
        "https://linkedin.com/in/alex-morgan",
        " · My X: https://x.com/alex_morgan",
    )
    x_profile = candidate(
        "X", "Alex Morgan", "London, UK", "Startup founder",
        "https://x.com/alex_morgan",
        " · My LinkedIn: https://linkedin.com/in/alex-morgan",
    )
    trace = Trace()
    prospects = consolidate([(5, linkedin), (4, x_profile)], trace)
    assert len(prospects) == 1
    assert trace.identity_decisions
    assert trace.identity_decisions[0]["decision"] == "merged"


def test_ambiguous_names_remain_separate() -> None:
    a = candidate("LinkedIn", "Alex Morgan", "London, UK", "Founder",
                  "https://linkedin.com/in/alex-morgan-a")
    b = candidate("X", "Alex Morgan", "Paris, France", "Founder",
                  "https://x.com/alex_morgan")
    trace = Trace()
    prospects = consolidate([(5, a), (4, b)], trace)
    assert len(prospects) == 2
    assert all(item["decision"] == "separate" for item in trace.identity_decisions)


def test_conflicting_locations_and_roles_remain_separate() -> None:
    a = candidate("LinkedIn", "Sam Lee", "London, UK", "Founder",
                  "https://linkedin.com/in/samlee",
                  " · My X: https://x.com/samlee")
    b = candidate("X", "Sam Lee", "London, UK", "Former founder",
                  "https://x.com/samlee",
                  " · My LinkedIn: https://linkedin.com/in/samlee")
    trace = Trace()
    prospects = consolidate([(5, a), (4, b)], trace)
    assert len(prospects) == 2
    assert trace.identity_decisions


def test_inconsistent_city_country_is_rejected():
    from app.services.profile_extractor import extract_profile
    from app.services.query_service import Intent, Location
    from app.services.relevance_service import location_matches
    from app.services.search_service import SearchHit

    intent = Intent(
        audience="SaaS founders",
        interest=None,
        profession="founder",
        industry="SaaS",
        location=Location(city=None, state=None, country="India"),
        target_type="individual",
        location_aliases=["Bengaluru", "Mumbai", "Delhi NCR"],
    )
    rule = next(rule for rule in PROFILE_RULES if rule.platform == "LinkedIn")
    profile = extract_profile(
        rule,
        SearchHit(
            url="https://www.linkedin.com/in/ambiguous",
            title="Ambiguous Person - Founder",
            snippet="Founder · Location: Dubai, India",
            source="fixture",
        ),
    )
    assert profile is not None
    assert location_matches(intent, profile) is False
