from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.schemas import DiscoveryRequest, DiscoveryResponse
from app.services.prospect_service import (
    DiscoveryTrace,
    ProspectService,
    UnsupportedQuery,
)
from app.services.provider_http import ProviderError

from .database import config
from .records import store_result
from .security import DB, Account


def dashboard_discovery(service_dependency, discover) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.post("/api/workspace/discover")
    async def search(
        request: Request,
        payload: DiscoveryRequest,
        user: Account,
        db: DB,
        service: Annotated[ProspectService | None, Depends(service_dependency)],
    ):
        owner = user.id
        db.close()  # Release the account lookup connection during provider I/O.
        started = perf_counter()
        trace = DiscoveryTrace()
        request.state.discovery_trace = trace
        try:
            result = await discover(request, payload, service)
        except (HTTPException, ProviderError, UnsupportedQuery, TimeoutError) as exc:
            duration = round((perf_counter() - started) * 1000)
            trace.duration_ms = duration
            if isinstance(exc, TimeoutError) or (
                isinstance(exc, HTTPException) and exc.status_code == 504
            ):
                trace.final_stopping_reason = "discovery_deadline_exhausted"
            elif isinstance(exc, ProviderError):
                trace.final_stopping_reason = "provider_failure"
            elif isinstance(exc, UnsupportedQuery):
                trace.final_stopping_reason = "unsupported_query"
            else:
                trace.final_stopping_reason = "request_failed"
            result = DiscoveryResponse(
                query=payload.query,
                total_prospects=0,
                prospects=[],
            )
            await run_in_threadpool(
                store_result,
                config().database_url,
                owner,
                result,
                duration,
                trace,
            )
            raise
        duration = round((perf_counter() - started) * 1000)
        return await run_in_threadpool(
            store_result, config().database_url, owner, result, duration, trace
        )

    return router
