
import httpx
import pytest
from sqlalchemy.orm import Session

from app.main import app
from app.schemas import Prospect, SocialLink
from app.workspace.imports import parse_import_text
from app.workspace.models import ImportedProspect


def test_import_parser_classifies_email_domain_and_company():
    values = parse_import_text(
        "email,domain,company\n"
        "person@example.com,example.com,Example Labs\n"
        "https://www.acme.org/team,Acme Inc"
    )
    assert ("email", "person@example.com") in values
    assert ("domain", "example.com") in values
    assert ("domain", "acme.org") in values
    assert ("company", "Example Labs") in values
    assert ("company", "Acme Inc") in values


@pytest.mark.asyncio
async def test_exact_email_source_search_records_evidence_not_identity(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path.as_posix()}/email-import.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("APP_ORIGIN", "https://prospect.example")
    from app.workspace.database import config, engine
    config.cache_clear()
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config("alembic.ini"), "head")

    class FixtureSearch:
        async def search(self, query):
            from app.services.search_service import SearchHit
            return (SearchHit(
                url="https://www.example.com/team",
                title="Public professional contact",
                snippet="Public email: person@example.com",
                source="fixture",
            ),)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://prospect.example",
        headers={
            "Origin": "https://prospect.example",
            "X-Workspace-Request": "1",
        },
    ) as client:
        await client.post("/api/workspace/signup", json={
            "name": "Evidence User",
            "email": "evidence@example.org",
            "password": "test-evidence-password",
            "confirm": "test-evidence-password",
        })
        await client.post("/api/workspace/login", json={
            "email": "evidence@example.org",
            "password": "test-evidence-password",
        })
        app.state.search_index = FixtureSearch()
        response = await client.post("/api/workspace/import", json={
            "text": "person@example.com",
        })
    record = response.json()["records"][0]
    assert record["status"] == "public_evidence_found"
    with Session(engine(url)) as db:
        row = db.get(ImportedProspect, record["id"])
        assert row.trace["identity_assumption"] is False
        assert row.trace["evidence"][0]["source_url"].startswith("https://")


@pytest.mark.asyncio
async def test_import_email_never_assumes_identity(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path.as_posix()}/imports.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("APP_ORIGIN", "https://prospect.example")
    from app.workspace.database import config, engine
    config.cache_clear()
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config("alembic.ini"), "head")

    class Fixture:
        async def discover(self, query, trace=None):
            return [Prospect(
                name="Example Person",
                location="London, UK",
                social_link=[SocialLink(
                    platform="LinkedIn",
                    link="https://www.linkedin.com/in/example",
                )],
            )]

    monkeypatch.setitem(app.dependency_overrides, __import__(
        "app.main", fromlist=["get_discovery_service"]
    ).get_discovery_service, lambda: Fixture())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://prospect.example",
        headers={
            "Origin": "https://prospect.example",
            "X-Workspace-Request": "1",
        },
    ) as client:
        signup = await client.post("/api/workspace/signup", json={
            "name": "Import User",
            "email": "import@example.org",
            "password": "test-import-password",
            "confirm": "test-import-password",
        })
        assert signup.status_code == 200
        login = await client.post("/api/workspace/login", json={
            "email": "import@example.org",
            "password": "test-import-password",
        })
        assert login.status_code == 200
        response = await client.post("/api/workspace/import", json={
            "text": "person@example.com",
        })
        assert response.status_code == 200
        record = response.json()["records"][0]
        assert record["source_type"] == "email"
        assert record["status"] in {
            "unverified_email_source",
            "no_public_evidence",
            "public_evidence_found",
            "provider_error",
        }

        with Session(engine(url)) as db:
            row = db.get(ImportedProspect, record["id"])
            assert row is not None
            assert row.trace["identity_assumption"] is False
