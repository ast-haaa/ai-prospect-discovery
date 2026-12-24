from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.schemas import DiscoveryResponse

from .accounts import Input
from .database import engine
from .models import Bookmark, History, User
from .security import DB, Account, digest

router = APIRouter(prefix="/api/workspace", include_in_schema=False)


def timestamp(value):
    return (
        value.replace(tzinfo=UTC).isoformat()
        if value.tzinfo is None
        else value.isoformat()
    )


def store_result(
    db_url: str, owner: str, result: DiscoveryResponse, duration_ms: int
) -> dict:
    from sqlalchemy.orm import Session

    with Session(engine(db_url), expire_on_commit=False) as db:
        record = History(
            user_id=owner,
            query=result.query,
            count=result.total_prospects,
            duration_ms=duration_ms,
            result=result.model_dump(mode="json"),
        )
        db.add(record)
        db.commit()
        return history_detail(record)


def history_detail(row: History):
    return {
        "id": row.id,
        "created_at": timestamp(row.created_at),
        "duration_ms": row.duration_ms,
        "result": row.result,
    }


def owned(db, model, owner: str, key: str):
    row = db.scalar(select(model).where(model.id == key, model.user_id == owner))
    if row is None:
        raise HTTPException(404, "This item could not be found.")
    return row


@router.get("/history/{key}")
def read_history(key: str, user: Account, db: DB):
    return history_detail(owned(db, History, user.id, key))


@router.delete("/history/{key}")
def delete_history(key: str, user: Account, db: DB):
    db.delete(owned(db, History, user.id, key))
    db.commit()
    return {"ok": True}


@router.delete("/history")
def clear_history(user: Account, db: DB):
    db.execute(delete(History).where(History.user_id == user.id))
    db.commit()
    return {"ok": True}


class Save(Input):
    history_id: Annotated[str, Field(min_length=36, max_length=36)]
    index: Annotated[int, Field(ge=0, strict=True)]


def identities(prospect: dict) -> set[str]:
    profiles = {
        link["link"]
        for link in prospect["social_link"]
        if link["platform"] not in {"Email", "Phone", "WhatsApp"}
    }
    if profiles:
        return profiles
    return {prospect["name"].casefold() + "|" + prospect["location"].casefold()}


@router.post("/saved")
def save(data: Save, user: Account, db: DB):
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    history = owned(db, History, user.id, data.history_id)
    prospects = history.result["prospects"]
    if data.index >= len(prospects):
        raise HTTPException(404, "This prospect could not be found.")
    prospect = prospects[data.index]
    keys = identities(prospect)
    for existing in db.scalars(select(Bookmark).where(Bookmark.user_id == user.id)):
        if keys & identities(existing.prospect):
            return {"id": existing.id}
    identity = digest(min(keys))
    bookmark = Bookmark(user_id=user.id, identity=identity, prospect=prospect)
    db.add(bookmark)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(Bookmark).where(
                Bookmark.user_id == user.id, Bookmark.identity == identity
            )
        )
        if existing is None:
            raise
        return {"id": existing.id}
    return {"id": bookmark.id}


@router.delete("/saved/{key}")
def unsave(key: str, user: Account, db: DB):
    db.delete(owned(db, Bookmark, user.id, key))
    db.commit()
    return {"ok": True}
