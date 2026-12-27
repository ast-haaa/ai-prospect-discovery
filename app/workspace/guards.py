import asyncio

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.utils.request_limits import MAX_BODY_BYTES

from .database import config


class WorkspaceGuard:
    """Only same-origin JSON clients can mutate the browser workspace."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        if not path.startswith(("/api/workspace/", "/dashboard")) and path not in {
            "/",
            "/login",
            "/signup",
            "/forgot-password",
            "/reset-password",
            "/privacy",
        }:
            return await self.app(scope, receive, send)

        async def safe_send(message: Message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Content-Security-Policy"] = (
                    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
                )
            await send(message)

        if scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            return await self.app(scope, receive, safe_send)
        headers = Headers(scope=scope)

        async def reject(code: int, message: str):
            await JSONResponse({"detail": message}, status_code=code)(
                scope, receive, safe_send
            )

        if (
            headers.get("origin") != config().origin
            or headers.get("x-workspace-request") != "1"
        ):
            return await reject(
                403, "Reload this page at the configured application address."
            )
        if (
            headers.get("content-type", "").split(";")[0].strip().lower()
            != "application/json"
        ):
            return await reject(415, "Expected application/json.")
        body = bytearray()
        import_limit = 100_000 if path == "/api/workspace/import" else MAX_BODY_BYTES
        try:
            async with asyncio.timeout(5):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > import_limit:
                        return await reject(413, "Request body is too large.")
                    body.extend(chunk)
                    if not message.get("more_body"):
                        break
        except TimeoutError:
            return await reject(408, "Request body timed out.")

        async def buffered() -> Message:
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, buffered, safe_send)
