import asyncio

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY_BYTES = 4096


class DiscoveryBodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        root = scope.get("root_path", "").rstrip("/")
        if root and path.startswith(f"{root}/"):
            path = path[len(root):]
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or path != "/prospect-discovery"
        ):
            await self.app(scope, receive, send)
            return

        media_type = Headers(scope=scope).get("content-type", "").split(";", 1)[0]
        if media_type.strip().lower() != "application/json":
            response = JSONResponse({"detail": "Expected application/json."}, status_code=415)
            await response(scope, receive, send)
            return

        received = 0
        deadline = asyncio.get_running_loop().time() + 5

        async def receive_limited() -> Message:
            nonlocal received
            try:
                async with asyncio.timeout_at(deadline):
                    message = await receive()
            except TimeoutError:
                raise HTTPException(408, "Request body timed out.") from None
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise HTTPException(413, "Request body is too large.")
            return message

        await self.app(scope, receive_limited, send)
