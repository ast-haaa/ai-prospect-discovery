import hashlib
import secrets
from datetime import timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .database import config, database
from .models import Attempt, PasswordReset, User, UserSession, now

DB = Annotated[Session, Depends(database)]
hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
SESSION_TTL = timedelta(days=7)
RESET_TTL = timedelta(minutes=30)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def throttle(db: Session, scope: str, value: str, maximum: int) -> None:
    moment = now()
    db.execute(delete(Attempt).where(Attempt.expires_at <= moment))
    insert = (
        sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
    )
    statement = insert(Attempt).values(
        key=digest(scope + "/" + value),
        count=1,
        expires_at=moment + timedelta(minutes=15),
    )
    statement = statement.on_conflict_do_update(
        index_elements=[Attempt.key],
        set_={"count": Attempt.count + 1},
        where=Attempt.count < maximum,
    ).returning(Attempt.count)
    count = db.scalar(statement)
    db.commit()
    if count is None:
        raise HTTPException(
            429,
            "Too many attempts. Try again in 15 minutes.",
            headers={"Retry-After": "900"},
        )


def matches(encoded: str, password: str) -> bool:
    try:
        return hasher.verify(encoded, password)
    except VerifyMismatchError:
        return False


def revoke(db: Session, user: User) -> None:
    for model in (UserSession, PasswordReset):
        db.execute(delete(model).where(model.user_id == user.id))


def issue_session(
    db: Session, user: User, response: Response, request: Request
) -> None:
    settings = config()
    old = request.cookies.get(settings.cookie)
    if old:
        db.execute(delete(UserSession).where(UserSession.digest == digest(old)))
    db.execute(delete(UserSession).where(UserSession.expires_at <= now()))
    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            digest=digest(token), user_id=user.id, expires_at=now() + SESSION_TTL
        )
    )
    db.commit()
    response.set_cookie(
        settings.cookie,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        secure=settings.secure,
        samesite="lax",
        path="/",
    )


def current_user(request: Request, db: DB) -> User:
    token = request.cookies.get(config().cookie)
    if token and len(token) <= 128:
        user = db.scalar(
            select(User)
            .join(UserSession)
            .where(UserSession.digest == digest(token), UserSession.expires_at > now())
        )
        if user:
            return user
    raise HTTPException(401, "Your session has expired. Please sign in.")


Account = Annotated[User, Depends(current_user)]
