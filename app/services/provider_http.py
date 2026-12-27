import asyncio
import json
import logging
from secrets import randbelow
from typing import Any

import httpx

RETRYABLE = {429, 500, 502, 503, 504}
logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """The message is a fixed internal reason code."""
    def __init__(
        self,
        reason: str,
        *,
        status_code: int | None = None,
        category: str = "provider_error",
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code
        self.category = category


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    max_bytes: int,
    headers: dict[str, str],
    deadline: float = 10,
    attempts: int = 2,
    payload: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    try:
        async with asyncio.timeout(deadline):
            for attempt in range(attempts):
                last_attempt = attempt == attempts - 1
                delay = 0.25 * (2**attempt) + randbelow(150) / 1000
                try:
                    async with client.stream(
                        method,
                        url,
                        headers={**headers, "Accept-Encoding": "identity"},
                        json=payload,
                        params=params,
                        follow_redirects=False,
                    ) as response:
                        status = response.status_code
                        if status == 200:
                            if (
                                response.headers.get("Content-Encoding", "identity")
                                != "identity"
                            ):
                                raise ProviderError("unexpected_content_encoding")
                            body = bytearray()
                            async for chunk in response.aiter_bytes():
                                if len(body) + len(chunk) > max_bytes:
                                    raise ProviderError("response_too_large")
                                body.extend(chunk)
                            return decode_object(body)
                        logger.warning(
                            "provider_http_status host=%s status=%d",
                            response.url.host,
                            status,
                        )
                        if status not in RETRYABLE or last_attempt:
                            if status == 429:
                                raise ProviderError(
                                    "rate_limited",
                                    status_code=status,
                                    category="rate_limit",
                                )
                            if status in {401, 403}:
                                raise ProviderError(
                                    "authentication_failed",
                                    status_code=status,
                                    category="authentication",
                                )
                            if status == 422:
                                raise ProviderError(
                                    "invalid_request",
                                    status_code=status,
                                    category="invalid_request",
                                )
                            if status == 404:
                                raise ProviderError(
                                    "missing_resource",
                                    status_code=status,
                                    category="missing",
                                )
                            raise ProviderError(
                                "http_failure",
                                status_code=status,
                                category="provider_http",
                            )
                        retry_after = response.headers.get("Retry-After")
                        if retry_after is not None:
                            if not retry_after.isascii() or not retry_after.isdecimal():
                                raise ProviderError("retry_deferred")
                            if len(retry_after) > 2 or int(retry_after) > 2:
                                raise ProviderError("retry_deferred")
                            delay = max(delay, int(retry_after))
                except httpx.TimeoutException:
                    if last_attempt:
                        raise ProviderError("timeout") from None
                except httpx.RequestError:
                    raise ProviderError("transport_failure") from None
                await asyncio.sleep(delay)
    except TimeoutError:
        raise ProviderError("timeout") from None
    raise ProviderError("http_failure")


def decode_object(body: bytes | bytearray) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise ProviderError("invalid_json") from None
    if not isinstance(data, dict):
        raise ProviderError("invalid_json")
    return data
