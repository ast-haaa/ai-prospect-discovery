from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.schemas import DiscoveryRequest
from app.services.prospect_service import ProspectService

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
        result = await discover(request, payload, service)
        duration = round((perf_counter() - started) * 1000)
        return await run_in_threadpool(
            store_result, config().database_url, owner, result, duration
        )

    return router
