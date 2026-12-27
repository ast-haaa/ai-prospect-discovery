from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


def identifier() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Owner:
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class Token(Owner):
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class UserSession(Token, Base):
    __tablename__ = "user_sessions"


class PasswordReset(Token, Base):
    __tablename__ = "password_resets"


class History(Owner, Base):
    __tablename__ = "search_history"
    __table_args__ = (Index("ix_history_user_created", "user_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    query: Mapped[str] = mapped_column(String(300))
    count: Mapped[int]
    duration_ms: Mapped[int]
    result: Mapped[dict] = mapped_column(JSON)
    trace: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Bookmark(Owner, Base):
    __tablename__ = "saved_prospects"
    __table_args__ = (
        UniqueConstraint("user_id", "identity", name="uq_saved_owner_identity"),
        Index("ix_saved_user_created", "user_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    identity: Mapped[str] = mapped_column(String(64))
    prospect: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ImportedProspect(Owner, Base):
    __tablename__ = "imported_prospects"
    __table_args__ = (
        UniqueConstraint("user_id", "identity", name="uq_import_owner_identity"),
        Index("ix_import_user_created", "user_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    identity: Mapped[str] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(32))
    source_value: Mapped[str] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(String(32))
    prospect: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    trace: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Attempt(Base):
    """Shared, fixed-window authentication limits across processes."""

    __tablename__ = "auth_attempts"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
