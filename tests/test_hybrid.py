import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.services.llm_service import GeminiIntent
from app.services.prospect_service import DiscoveryPipeline, DiscoveryTrace
from app.services.search_service import SearchIndex
from app.services.web_evidence import organization_contacts, website_reference


def run_hybrid(query, intent, search):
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
        assert request.url.host == "google.serper.dev"
        return httpx.Response(200, json={"organic": search(body["q"])})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            key = SecretStr("fixture")
            pipeline = DiscoveryPipeline(
                GeminiIntent(client, key, "gemini-test"),
                SearchIndex(client, "serper", key),
            )
            trace = DiscoveryTrace()
            return await pipeline.discover(query, trace), trace

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("source_role", "headline_organization", "profile_place", "duplicate", "expected"),
    [
        ("owner", "Elm Studio", "London, UK", False, 1),
        ("founder", "Elm Studio", "London, UK", False, 0),
        ("owner", "Other Studio", "London, UK", False, 0),
        ("owner", "Elm Studio", "", False, 0),
        ("owner", "Elm Studio", "London, Ontario, Canada", False, 0),
        ("owner", "Elm Studio", "London, UK", True, 0),
    ],
)
def test_leadership_and_profile_evidence_must_refer_to_the_same_person(
    source_role, headline_organization, profile_place, duplicate, expected
):
    intent = {
        "audience": "agency owners",
        "profession": "owner",
        "interest": None,
        "industry": "digital marketing",
        "location": {"city": "London", "state": None, "country": "UK"},
        "target_type": "individual",
    }

    def search(q):
        if "leadership OR about OR interview" in q:
            return [
                {
                    "link": "https://elmstudio.example/about",
                    "title": "About Elm Studio | Digital Marketing Agency",
                    "snippet": f"Daniel Finch, {source_role} of Elm Studio. A digital marketing agency in London.",
                }
            ]
        if '"daniel finch" "elm studio"' in q:
            return [
                {
                    "link": f"https://linkedin.com/in/daniel-finch-{suffix}",
                    "title": f"Daniel Finch - Director at {headline_organization}",
                    "snippet": f"Location: {profile_place}"
                    if profile_place
                    else "Director at the agency",
                }
                for suffix in range(2 if duplicate else 1)
            ]
        return []

    prospects, trace = run_hybrid(
        "Digital marketing agency owners in London UK", intent, search
    )
    assert len(prospects) == expected
    assert trace.final == expected
    if prospects:
        assert [link.platform for link in prospects[0].social_link] == ["LinkedIn"]


def test_published_contacts_are_only_added_to_the_verified_organization():
    intent = {
        "audience": "florists",
        "profession": None,
        "interest": None,
        "industry": "florists",
        "location": {"city": "London", "state": None, "country": "UK"},
        "target_type": "business",
    }

    def search(q):
        if "official website about" in q:
            return [
                {
                    "link": "https://elmstudio.example/about",
                    "title": "About Elm Studio | Florists",
                    "snippet": "Independent florists in London.",
                }
            ]
        if q.startswith("site:linkedin.com/company/") and '"elmstudio.example"' in q:
            return [
                {
                    "link": "https://linkedin.com/company/elm-studio",
                    "title": "Elm Studio | LinkedIn",
                    "snippet": "Website: https://elmstudio.example/ · Location: London, UK",
                }
            ]
        if q.startswith("site:elmstudio.example contact"):
            return [
                {
                    "link": "https://elmstudio.example/contact",
                    "title": "Contact Elm Studio",
                    "snippet": (
                        "Business email: info@elmstudio.example · Business phone: +442079460123 · "
                        "Business WhatsApp: https://wa.me/442079460124 · Personal phone: +442079460125"
                    ),
                }
            ]
        return []

    prospects, _ = run_hybrid("Florists in London UK", intent, search)
    assert len(prospects) == 1
    assert [(x.platform, x.link) for x in prospects[0].social_link] == [
        ("LinkedIn", "https://www.linkedin.com/company/elm-studio"),
        ("Email", "mailto:info@elmstudio.example"),
        ("Phone", "tel:+442079460123"),
        ("WhatsApp", "https://wa.me/442079460124"),
    ]


@pytest.mark.parametrize(
    "url",
    [
        "https://elmstudio.example.evil.test",
        "https://elmstudio.example@evil.test",
        "http://elmstudio.example",
        "https://elmstudio.example:8443",
    ],
)
def test_website_reference_requires_exact_https_host(url):
    assert not website_reference(f"Website: {url}", "elmstudio.example")


def test_person_named_mailbox_is_not_an_organization_contact():
    from app.services.search_service import SearchHit

    hit = SearchHit(
        "https://elmstudio.example/contact",
        "Contact Elm Studio",
        "Business email: daniel@elmstudio.example",
        "serper",
    )
    assert organization_contacts(hit, "Elm Studio", "elmstudio.example") == ()


def test_community_fallback_does_not_return_a_club_for_an_individual_query():
    intent = {
        "audience": "cricket fans",
        "profession": None,
        "interest": "cricket",
        "industry": None,
        "location": {"city": "London", "state": None, "country": "UK"},
        "target_type": "individual",
    }

    def search(q):
        if "club OR community OR creator" in q:
            return [
                {
                    "link": "https://linkedin.com/in/london-cricket-club",
                    "title": "London Cricket Club | LinkedIn",
                    "snippet": "Cricket fans · Location: London, UK",
                }
            ]
        return []

    prospects, trace = run_hybrid("Cricket fans in London UK", intent, search)
    assert not prospects
    assert (
        next(
            row for row in trace.searches if row.platform == "Community evidence"
        ).relevance
        == 1
    )


def test_single_directory_cannot_attach_an_owner_label():
    intent = {
        "audience": "owners",
        "profession": "owner",
        "interest": None,
        "industry": "restaurant",
        "location": {"city": "London", "state": None, "country": "UK"},
        "target_type": "individual",
    }

    def search(q):
        if "leadership OR about OR interview" in q:
            return [
                {
                    "link": f"https://{host}.directory.example/restaurant",
                    "title": "Public directory",
                    "snippet": "Daniel Finch, owner of Elm Studio. A restaurant in London.",
                }
                for host in ("east", "west")
            ]
        if '"daniel finch"' in q:
            pytest.fail(
                "The same directory's subdomains do not corroborate an ownership claim."
            )
        return []

    prospects, _ = run_hybrid("Restaurant owners in London UK", intent, search)
    assert not prospects
