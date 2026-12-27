import asyncio
import os
import secrets
import socket
import ssl
from contextlib import closing
from datetime import timedelta
from email import message_from_bytes
from email.policy import default
from uuid import uuid4

import httpx
import pytest
import trustme
from aiosmtpd.controller import Controller
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app.main import app, get_discovery_service
from app.schemas import Prospect, SocialLink
from app.workspace.database import config, engine
from app.workspace.models import (
    Bookmark,
    History,
    PasswordReset,
    User,
    UserSession,
    now,
)
from app.workspace.security import digest

ORIGIN = "https://prospect.example"
API = "/api/workspace/"
HEADERS = {"Origin": ORIGIN, "X-Workspace-Request": "1"}
pytestmark = pytest.mark.asyncio


@pytest.fixture
def db_url(tmp_path, monkeypatch):
    # An optional PostgreSQL run creates and drops only its own random schema.
    admin = None
    if url := os.getenv("TEST_POSTGRES_URL"):
        admin = create_engine(url)
        schema = "workspace_test_" + uuid4().hex
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))
        url = make_url(url).update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(hide_password=False)
    else:
        url = f"sqlite:///{tmp_path.as_posix()}/account.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("APP_ORIGIN", ORIGIN)
    monkeypatch.setenv("SMTP_HOST", "")
    config.cache_clear()
    try:
        command.upgrade(Config("alembic.ini"), "head")
        yield url
    finally:
        engine(url).dispose()
        config.cache_clear()
        if admin:
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            admin.dispose()


def browser():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers=HEADERS)


async def register(client, email="reader@example.org"):
    password = secrets.token_urlsafe(22)
    credentials = {"email": email, "password": password}
    r = await client.post(API + "signup", json={**credentials, "name": "Robin West", "confirm": password})
    assert r.status_code == 200, r.text
    r = await client.post(API + "login", json=credentials)
    assert r.status_code == 200, r.text
    return credentials


async def test_pages_and_session_lifecycle(db_url):
    async with browser() as c:
        for path in ("", "login", "signup", "forgot-password", "reset-password", "privacy", "docs"):
            assert (await c.get("/" + path)).status_code == 200
        assert 'id="search-form"' not in (await c.get("/")).text
        for page in ("", "/history", "/saved", "/import", "/inspector", "/settings"):
            r = await c.get("/dashboard" + page)
            assert r.status_code == 303 and r.headers["location"] == "/login"
        credentials = await register(c)
        r = await c.post(API + "login", json=credentials)
        cookie = r.headers["set-cookie"]
        assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age="))
        token = c.cookies.get(config().cookie)
        with Session(engine(db_url)) as db:
            assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
            assert db.get(UserSession, digest(token))
            assert not db.get(UserSession, token)
        for page in ("", "/history", "/saved", "/import", "/inspector", "/settings"):
            r = await c.get("/dashboard" + page)
            assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
        assert (await c.patch(API+"profile", json={"name": "Updated Reader"})).status_code == 200
        assert "Updated Reader" in (await c.get("/dashboard/settings")).text
        assert (await c.post(API+"logout",json={})).status_code == 200
        c.cookies.set(config().cookie, token)
        assert (await c.get("/dashboard")).status_code == 303
        assert (await c.get(API+"history/missing")).status_code == 401


async def test_validation_csrf_limits_and_enumeration(db_url):
    async with browser() as c:
        credentials = await register(c)
        same = {**credentials, "confirm":credentials["password"], "name":"Different Name"}
        registered = await c.post(API+"signup", json=same)
        unknown = await c.post(API+"signup", json={**same, "email":"another@example.org"})
        assert registered.json() == unknown.json() and registered.status_code == unknown.status_code
        for changes in ({"confirm":"mismatch"}, {"email":"invalid"}, {"name":"   "}, {"password":"123","confirm":"123"}):
            assert (await c.post(API+"signup",json={**same, **changes})).status_code == 422
        assert (await c.patch(API+"profile", headers={"Origin":"https://foreign.example"},json={"name":"Blocked"})).status_code == 403
        assert (await c.post(API+"logout",headers={"X-Workspace-Request":""},json={})).status_code == 403
        assert (await c.post(API+"login",content="x",headers={"Content-Type":"text/plain"})).status_code == 415
        assert (await c.post(API+"login",json={"large":"z"*5000})).status_code == 413
        for email in ("reader@example.org","nobody@example.org"):
            r=await c.post(API+"login",json={"email":email,"password":secrets.token_hex(12)})
            assert r.status_code == 401 and r.json()["detail"] == "The email or password is incorrect."
        for _ in range(8):
            last = await c.post(API+"login",json={"email":"nobody@example.org","password":secrets.token_hex(12)})
        assert last.status_code == 429
        for _ in range(9):
            last = await c.post(API+"forgot-password",json={"email":"nobody@example.org"})
        assert last.status_code == 429


async def test_password_rotation_and_expiration(db_url):
    async with browser() as c, browser() as other:
        credentials = await register(c)
        assert (await other.post(API+"login",json=credentials)).is_success
        replacement = secrets.token_urlsafe(20)
        body = {"current":"incorrect","password":replacement,"confirm":replacement}
        assert (await c.post(API+"password",json=body)).status_code == 400
        assert (await c.post(API+"password",json={**body,"current":credentials["password"]})).is_success
        assert (await other.get("/dashboard")).status_code == 303
        assert (await c.get("/dashboard")).is_success
        with Session(engine(db_url)) as db:
            session = db.get(UserSession, digest(c.cookies.get(config().cookie)))
            session.expires_at = now() - timedelta(seconds=1)
            db.commit()
        assert (await c.get("/dashboard")).status_code == 303


async def test_recovery_over_starttls(db_url, tmp_path, monkeypatch):
    delivered = []

    class Inbox:
        async def handle_DATA(self, server, session, envelope):
            assert session.ssl
            delivered.append(message_from_bytes(envelope.original_content, policy=default))
            return "250 accepted"

    ca = trustme.CA()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("localhost").configure_cert(tls)
    pem = tmp_path/"test-ca.pem"
    ca.cert_pem.write_to_path(pem)
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    controller = Controller(Inbox(),hostname="127.0.0.1",port=port,tls_context=tls,require_starttls=True)
    controller.start()
    try:
        async with browser() as c:
            creds = await register(c)
            address = {"email":creds["email"]}
            assert (await c.post(API+"forgot-password", json=address)).status_code == 503
            for key, value in {"SMTP_HOST":"localhost", "SMTP_PORT":str(port), "SMTP_FROM":"workspace@example.org",
                               "SMTP_MODE":"starttls","SMTP_USERNAME":"","SMTP_PASSWORD":"","SSL_CERT_FILE":str(pem)}.items():
                monkeypatch.setenv(key,value)
            config.cache_clear()
            known = await c.post(API+"forgot-password",json=address)
            unknown = await c.post(API+"forgot-password",json={"email":"unknown@example.org"})
            assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
            assert len(delivered) == 1 and delivered[0]["To"] == address["email"]
            body = delivered[0].get_content()
            token = body.split(ORIGIN+"/reset-password#token=")[1].split()[0]
            with Session(engine(db_url)) as db:
                assert db.get(PasswordReset,digest(token)) and not db.get(PasswordReset,token)
                db.get(PasswordReset,digest(token)).expires_at = now()-timedelta(seconds=1)
                db.commit()
            new = secrets.token_urlsafe(24)
            reset = {"token":token,"password":new,"confirm":new}
            assert (await c.post(API+"reset-password",json=reset)).status_code == 400
            assert (await c.post(API+"forgot-password",json=address)).is_success
            reset["token"] = delivered[-1].get_content().split("#token=")[1].split()[0]
            assert (await c.post(API+"reset-password",json=reset)).is_success
            assert (await c.post(API+"reset-password",json=reset)).status_code == 400
            assert (await c.get("/dashboard")).status_code == 303
            assert (await c.post(API+"login",json=creds)).status_code == 401
            assert (await c.post(API+"login",json={**creds,"password":new})).is_success
    finally:
        controller.stop()


async def test_authenticated_search_ownership_and_persistence(db_url,monkeypatch):
    class Fixture:
        async def discover(self, query):
            return [Prospect(name="Fixture Person",location="London, UK",
                             social_link=[SocialLink(platform="LinkedIn",link="https://www.linkedin.com/in/fixture")])]

    monkeypatch.setitem(app.dependency_overrides,get_discovery_service,lambda:Fixture())
    async with browser() as a, browser() as b:
        query = {"query":"Startup founders in London UK"}
        public = await a.post("/prospect-discovery",json=query)
        assert public.is_success
        assert (await a.post(API+"discover",json=query)).status_code == 401
        await register(a)
        await register(b,"second@example.org")
        r = await a.post(API+"discover",json=query)
        assert r.status_code == 200, r.text
        entry = r.json()
        assert entry["result"] == public.json() and entry["duration_ms"] >= 0
        history = "history/"+entry["id"]
        ref = {"history_id":entry["id"], "index":0}
        assert (await a.get(API+history)).json() == entry
        assert (await a.get(API+"v1/discovery/"+entry["id"])).is_success
        assert (await b.get(API+history)).status_code == 404
        assert (await b.delete(API+history,headers={"Content-Type":"application/json"})).status_code == 404
        assert (await b.post(API+"saved",json=ref)).status_code == 404
        assert (await a.post(API+"saved",json={**ref,"index":1})).status_code == 404
        assert (await a.post(API+"saved",json={**ref,"prospect":{"name":"Other"}})).status_code == 422
        saves = await asyncio.gather(*(a.post(API+"saved",json=ref) for _ in range(2)))
        assert saves[0].json() == saves[1].json() and all(s.is_success for s in saves)
        bookmark = "saved/"+saves[0].json()["id"]
        assert "Fixture Person" in (await a.get("/dashboard/saved?q=london&platform=LinkedIn")).text
        assert "Fixture Person" not in (await a.get("/dashboard/saved?platform=X")).text
        assert "Fixture Person" not in (await b.get("/dashboard/saved")).text
        assert query["query"] in (await a.get("/dashboard/history?q=london")).text
        assert query["query"] not in (await b.get("/dashboard/history")).text
        assert (await b.delete(API+bookmark,headers={"Content-Type":"application/json"})).status_code == 404
        assert (await b.request("DELETE",API+"history",json={})).is_success
        assert (await a.get(API+history)).is_success
        assert (await a.request("DELETE",API+history,json={})).is_success
        with Session(engine(db_url)) as db:
            assert db.scalar(select(func.count()).select_from(History)) == 0
            assert db.scalar(select(func.count()).select_from(Bookmark)) == 1
        assert (await a.request("DELETE",API+bookmark,json={})).is_success
        assert "No saved prospects yet." in (await a.get("/dashboard/saved")).text
