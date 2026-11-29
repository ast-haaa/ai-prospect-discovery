from typing import Any

import httpx
from pydantic import SecretStr

from app.services.provider_http import request_json


async def google_results(
    client: httpx.AsyncClient, key: SecretStr, query: str
) -> dict[str, Any]:
    return await request_json(
        client,
        "POST",
        "https://google.serper.dev/search",
        max_bytes=262_144,
        headers={"X-API-KEY": key.get_secret_value()},
        payload={"q": query, "num": 8},
    )
