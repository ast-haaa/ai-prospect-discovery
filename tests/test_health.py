import asyncio

import httpx

from app.main import app


async def check_health() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


async def check_openapi() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/openapi.json")
        assert response.status_code == 200
        assert "/health" in response.json()["paths"]


def test_health() -> None:
    asyncio.run(check_health())


def test_openapi_is_available() -> None:
    asyncio.run(check_openapi())
