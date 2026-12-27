import os
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from fastapi import HTTPException
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session


@dataclass(frozen=True, repr=False)
class Config:
    database_url: str
    origin: str
    smtp_host: str
    smtp_port: int
    smtp_sender: str
    smtp_user: str
    smtp_password: str
    smtp_mode: str

    @property
    def secure(self) -> bool:
        return self.origin.startswith("https://")

    @property
    def cookie(self) -> str:
        return "__Host-pd_session" if self.secure else "pd_session"


@lru_cache(maxsize=1)
def config() -> Config:
    values = {**dotenv_values(Path(".env"), interpolate=False), **os.environ}
    url = values.get("DATABASE_URL") or ""
    origin = (values.get("APP_ORIGIN") or "http://localhost:4000").rstrip("/")
    parsed = urlsplit(origin)
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.scheme not in {"http", "https"}
        or (
            parsed.scheme == "http"
            and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        )
    ):
        raise ValueError(
            "APP_ORIGIN must be an HTTPS origin or a loopback HTTP origin."
        )
    if not url and parsed.scheme == "http" and parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        url = "sqlite:///workspace.db"
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    return Config(
        url,
        origin,
        values.get("SMTP_HOST") or "",
        int(values.get("SMTP_PORT") or 587),
        values.get("SMTP_FROM") or "",
        values.get("SMTP_USERNAME") or "",
        values.get("SMTP_PASSWORD") or "",
        values.get("SMTP_MODE") or "starttls",
    )


@lru_cache(maxsize=4)
def engine(url: str) -> Engine:
    db_engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
    if db_engine.dialect.name == "sqlite":

        @event.listens_for(db_engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

    return db_engine


def database() -> Iterator[Session]:
    url = config().database_url
    if not url:
        raise HTTPException(503, "The workspace database is not configured.")
    with Session(engine(url), expire_on_commit=False) as db:
        yield db
