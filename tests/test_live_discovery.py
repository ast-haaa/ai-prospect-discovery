import asyncio
import json
import logging
import os
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

import httpx
import pytest

from app.config import Settings
from app.main import app
from app.schemas import DiscoveryResponse
from app.services.prospect_service import DiscoveryPipeline, DiscoveryTrace

pytestmark = pytest.mark.live


@pytest.mark.parametrize(
    "query",
    [
        "Startup founders in London UK",
        "Digital marketing agency owners in New York USA",
        "Restaurant owners in Dubai UAE",
        "Football lovers in Washington DC in USA",
        "Cricket lovers in Ahmedabad India",
    ],
)
def test_live_discovery(query: str, caplog: pytest.LogCaptureFixture) -> None:
    if os.environ.get("RUN_LIVE_DISCOVERY") != "1":
        pytest.skip("Set RUN_LIVE_DISCOVERY=1 to spend authorized API quota.")
    settings = Settings.load()
    if not settings.gemini_key or not settings.search_key:
        pytest.fail("GEMINI_API_KEY and the selected search provider key are required.")
    caplog.set_level(logging.WARNING, logger="httpx")

    async def run() -> None:
        trace = DiscoveryTrace()
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            if os.environ.get("RUN_LIVE_DISCOVERY_TRACE") == "1":
                pipeline = app.state.discovery_service
                assert isinstance(pipeline, DiscoveryPipeline)

                class TracedPipeline:
                    async def discover(self, query):
                        return await pipeline.discover(query, trace)

                app.state.discovery_service = TracedPipeline()
            started = perf_counter()
            response = await client.post("/prospect-discovery", json={"query": query})
            elapsed = perf_counter() - started
        print(f"{query}: HTTP {response.status_code} in {elapsed:.2f}s")
        if os.environ.get("RUN_LIVE_DISCOVERY_TRACE") == "1":
            report = {
                "query": query,
                "http": response.status_code,
                "seconds": round(elapsed, 2),
                **asdict(trace),
            }
            report["intent"] = (
                trace.intent.model_dump(mode="json") if trace.intent else None
            )
            report["effective_intent"] = (
                trace.effective_intent.model_dump(mode="json")
                if trace.effective_intent
                else None
            )
            with Path(".venv/discovery-after.jsonl").open(
                "a", encoding="utf-8"
            ) as stream:
                stream.write(json.dumps(report) + "\n")
        assert response.status_code == 200
        payload = DiscoveryResponse.model_validate_json(response.content)
        assert response.json() == payload.model_dump()
        assert payload.query == query
        assert payload.total_prospects == len(payload.prospects)
        platforms = sorted(
            {item.platform for p in payload.prospects for item in p.social_link}
        )
        print(
            f"{payload.total_prospects} prospects, indexed platforms: {', '.join(platforms)}"
        )
        if os.environ.get("RUN_LIVE_DISCOVERY_EVIDENCE") == "1":
            for prospect in payload.prospects:
                urls = [
                    item.link
                    for item in prospect.social_link
                    if item.platform not in {"Email", "Phone", "WhatsApp"}
                ]
                print(ascii((prospect.location, urls)))

    # The live suite creates and closes an event loop for each query.
    # Use a selector loop on Windows for bounded socket cancellation.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(run())
