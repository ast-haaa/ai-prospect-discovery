import inspect
import ipaddress
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.config import Settings
from app.schemas import DiscoveryRequest, DiscoveryResponse
from app.services.agent_planner import AgentPlanner
from app.services.contact_enrichment import ContactEnrichmentService
from app.services.llm_service import GeminiIntent
from app.services.prospect_service import (
    DiscoveryPipeline,
    ProspectService,
    UnsupportedQuery,
)
from app.services.provider_http import ProviderError
from app.services.relevance_evaluator import GeminiRelevanceEvaluator
from app.services.search_service import SearchIndex
from app.utils.rate_limit import DiscoveryBudget
from app.utils.request_limits import DiscoveryBodyLimit
from app.workspace import accounts, imports, pages, records
from app.workspace.discovery import dashboard_discovery
from app.workspace.guards import WorkspaceGuard

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = Settings.load()
    application.state.discovery_budget = DiscoveryBudget()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(6, connect=2),
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        follow_redirects=False,
        trust_env=False,
    ) as client:
        if settings.gemini_key and settings.search_key:
            gemini = GeminiIntent(
                client, settings.gemini_key, settings.gemini_model
            )
            search = SearchIndex(
                client,
                settings.search_provider,
                settings.search_key,
                (
                    "brave"
                    if settings.search_provider == "serper"
                    else "serper"
                ),
                (
                    settings.brave_key
                    if settings.search_provider == "serper"
                    else settings.serper_key
                ),
                settings.enrichment_cache_ttl,
            )
            application.state.search_index = search
            contact_enrichment = (
                ContactEnrichmentService(
                    client=client,
                    search=search,
                    gemini=gemini,
                    serper_key=settings.serper_key,
                    brave_key=settings.brave_key,
                    firecrawl_key=settings.firecrawl_key,
                    apollo_key=settings.apollo_key,
                    apollo_enabled=settings.apollo_enabled,
                    max_search_requests=settings.max_search_requests,
                    max_scrape_requests=settings.max_scrape_requests,
                    max_llm_calls=settings.max_llm_calls,
                    cache_ttl=settings.enrichment_cache_ttl,
                    max_enrichment_candidates=settings.max_enrichment_candidates,
                )
                if settings.contact_enrichment_enabled
                else None
            )
            application.state.discovery_service = DiscoveryPipeline(
                gemini,
                search,
                GeminiRelevanceEvaluator(gemini)
                if settings.ai_relevance_enabled
                else None,
                contact_enrichment,
                AgentPlanner(gemini),
                settings.discovery_timeout_seconds,
                settings.max_search_requests,
            )
        try:
            yield
        finally:
            application.state.discovery_service = None


app = FastAPI(
    title="Prospect Discovery", debug=False, redoc_url=None, lifespan=lifespan
)
app.add_middleware(DiscoveryBodyLimit)
app.add_middleware(WorkspaceGuard)
static = Path(__file__).with_name("static")
app.mount("/static", StaticFiles(directory=static), name="static")


app.include_router(pages.router)
app.include_router(accounts.router)
app.include_router(records.router)
app.include_router(imports.router)


@app.exception_handler(OperationalError)
@app.exception_handler(ProgrammingError)
async def workspace_database_error(_request: Request, _exc: Exception) -> JSONResponse:
    logger.error("Workspace database unavailable. Check DATABASE_URL and migrations.")
    return JSONResponse({"detail": "The workspace database is unavailable."}, status_code=503)


@app.exception_handler(RequestValidationError)
async def invalid_request(
    _request: Request, _exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse({"detail": "Invalid request body."}, status_code=422)


def _parse_ip(
    candidate: str | None,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not candidate:
        return None
    try:
        return ipaddress.ip_address(candidate.strip())
    except ValueError:
        return None


def get_client_id(request: Request) -> str:
    host_ip = _parse_ip(request.client.host) if request.client else None
    is_proxied = host_ip is None or host_ip.is_private or host_ip.is_loopback

    if is_proxied:
        # Render operates behind Cloudflare; cf-connecting-ip is stripped and overwritten by Cloudflare
        cf_ip = _parse_ip(request.headers.get("cf-connecting-ip"))
        if cf_ip:
            return str(cf_ip)

        true_ip = _parse_ip(request.headers.get("true-client-ip"))
        if true_ip:
            return str(true_ip)

        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            for part in forwarded.split(","):
                parsed = _parse_ip(part)
                if parsed:
                    return str(parsed)

    if host_ip:
        return str(host_ip)
    return "127.0.0.1"


def get_discovery_service(request: Request) -> ProspectService | None:
    return getattr(request.app.state, "discovery_service", None)


@app.post(
    "/prospect-discovery",
    response_model=DiscoveryResponse,
    responses={
        413: {"description": "Request body exceeds 4096 bytes"},
        408: {"description": "Request body deadline exceeded"},
        415: {"description": "Expected application/json"},
        422: {"description": "Invalid request body", "model": None},
        429: {"description": "Discovery capacity is exhausted"},
        502: {"description": "Discovery provider failed"},
        503: {"description": "Discovery provider is unavailable"},
        504: {"description": "Discovery deadline exceeded"},
    },
)
async def discover_prospects(
    request: Request,
    payload: DiscoveryRequest,
    service: Annotated[ProspectService | None, Depends(get_discovery_service)],
) -> DiscoveryResponse:
    if service is None:
        raise HTTPException(503, "Discovery providers are not configured.")
    budget: DiscoveryBudget | None = getattr(
        request.app.state, "discovery_budget", None
    )
    client_id = get_client_id(request)
    if budget is not None and not budget.acquire(client_id):
        raise HTTPException(
            429, "Discovery is busy. Try again shortly.", headers={"Retry-After": "5"}
        )
    try:
        trace = getattr(request.state, "discovery_trace", None)
        parameters = inspect.signature(service.discover).parameters
        if trace is not None and len(parameters) >= 2:
            prospects = await service.discover(payload.query.strip(), trace)
        else:
            prospects = await service.discover(payload.query.strip())
    except UnsupportedQuery:
        raise HTTPException(
            422, "Enter a query describing a prospect audience."
        ) from None
    except ProviderError as exc:
        logger.warning("discovery_failed reason=%s", exc)
        if str(exc) == "timeout":
            raise HTTPException(504, "Discovery timed out.") from None
        raise HTTPException(502, "Discovery provider failed.") from None
    except TimeoutError:
        raise HTTPException(504, "Discovery timed out.") from None
    finally:
        if budget is not None:
            budget.release()
    return DiscoveryResponse(
        query=payload.query,
        total_prospects=len(prospects),
        prospects=prospects,
    )


@app.get("/health", tags=["operations"])
async def health() -> dict[str, str]:
    """Report process liveness without calling or checking external services."""
    return {"status": "ok"}


app.include_router(dashboard_discovery(get_discovery_service, discover_prospects))
