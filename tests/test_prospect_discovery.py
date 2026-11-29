import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.main import app, get_discovery_service
from app.schemas import Prospect, SocialLink


@pytest.mark.parametrize(
    ("platform", "link"),
    [
        ("Email", "mailto:person@example.com?bcc=other@example.com"),
        ("Email", "mailto:person%0a@example.com"),
        ("Phone", "tel:123"),
        ("WhatsApp", "https://wa.me.example.com/12125550101"),
        ("LinkedIn", "javascript:alert(1)"),
        ("LinkedIn", "https://linkedin.com@127.0.0.1/in/example"),
    ],
)
def test_response_rejects_unsafe_links(platform, link) -> None:
    with pytest.raises(ValidationError, match="canonical link"):
        SocialLink(platform=platform, link=link)


def post(*, root_path: str = "", **kwargs: object) -> httpx.Response:
    async def request() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, root_path=root_path), base_url="http://test"
        ) as client:
            return await client.post(f"{root_path}/prospect-discovery", **kwargs)

    return asyncio.run(request())


@pytest.mark.parametrize(
    "payload",
    [{}, [], {"query": ""}, {"query": " "}, {"query": 123}, {"query": None},
     {"query": " " * 301}, {"query": "x" * 301}, {"query": "foo\x00bar"},
     {"query": "foo", "extra": True}, {"query": "\ud800"}],
)
def test_invalid_input(payload: object) -> None:
    response = post(content=json.dumps(payload), headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request body."}


def test_malformed_json() -> None:
    response = post(content='{"query":"SECRET"', headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "SECRET" not in response.text


def test_requires_json() -> None:
    assert post(content="query=founders").status_code == 415


@pytest.mark.parametrize("root_path", ["", "/api"])
def test_streaming_body_limit(root_path: str) -> None:
    async def body() -> AsyncIterator[bytes]:
        yield b" " * 2048
        yield b" " * 2048
        yield b" "

    response = post(
        root_path=root_path, content=body(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413


def test_unconfigured_service() -> None:
    assert post(json={"query": "Startup founders in London UK"}).status_code == 503


@pytest.mark.parametrize("has_results", [False, True])
def test_response_contract(has_results: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    record = Prospect(
        name="Fixture Person",
        location="London, UK",
        social_link=[SocialLink(platform="Email", link="mailto:fixture@example.com")],
    )
    service = AsyncMock()
    service.discover.return_value = [record] if has_results else []
    monkeypatch.setitem(app.dependency_overrides, get_discovery_service, lambda: service)

    response = post(json={"query": " Startup founders in London UK "})

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "query": " Startup founders in London UK ",
        "total_prospects": int(has_results),
        "prospects": [
            {
                "name": "Fixture Person",
                "location": "London, UK",
                "social_link": [{"platform": "Email", "link": "mailto:fixture@example.com"}],
            }
        ] if has_results else [],
    }
    service.discover.assert_awaited_once_with("Startup founders in London UK")
