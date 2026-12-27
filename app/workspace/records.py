from dataclasses import asdict, is_dataclass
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
    db_url: str,
    owner: str,
    result: DiscoveryResponse,
    duration_ms: int,
    trace=None,
) -> dict:
    from sqlalchemy.orm import Session

    if is_dataclass(trace):
        serialized = asdict(trace)
        if getattr(trace, "intent", None) is not None:
            serialized["intent"] = trace.intent.model_dump(mode="json")
        if getattr(trace, "effective_intent", None) is not None:
            serialized["effective_intent"] = (
                trace.effective_intent.model_dump(mode="json")
            )
        trace = serialized

    with Session(engine(db_url), expire_on_commit=False) as db:
        record = History(
            user_id=owner,
            query=result.query,
            count=result.total_prospects,
            duration_ms=duration_ms,
            result=result.model_dump(mode="json"),
            trace=asdict(trace) if is_dataclass(trace) else (trace or {}),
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
        "trace": row.trace or {},
    }


def owned(db, model, owner: str, key: str):
    row = db.scalar(select(model).where(model.id == key, model.user_id == owner))
    if row is None:
        raise HTTPException(404, "This item could not be found.")
    return row


@router.get("/history/{key}")
def read_history(key: str, user: Account, db: DB):
    return history_detail(owned(db, History, user.id, key))


@router.get("/v1/discovery/{key}")
def read_intelligence(key: str, user: Account, db: DB):
    row = owned(db, History, user.id, key)
    detail = history_detail(row)
    trace = detail["trace"]
    decisions = trace.get("candidate_evaluations", [])
    enrichments = trace.get("contact_enrichment", [])
    prospects = []
    for prospect in detail["result"]["prospects"]:
        links = {
            link["link"]: link["platform"]
            for link in prospect["social_link"]
        }
        evidence = next(
            (
                decision
                for decision in decisions
                if any(url in links for url in decision.get("source_urls", []))
            ),
            None,
        )
        contact_records = [
            contact
            for enrichment in enrichments
            for contact in enrichment.get("contacts", [])
            if contact.get("contact_value") in links
        ]
        prospects.append({
            "prospect": prospect,
            "evidence": {
                "role": evidence.get("role_evidence") if evidence else None,
                "location": evidence.get("location_evidence") if evidence else None,
                "industry": evidence.get("industry_evidence") if evidence else None,
                "source_urls": evidence.get("source_urls", []) if evidence else [],
                "match_explanation":
                    evidence.get("match_explanation") if evidence else "",
                "missing_or_uncertain":
                    evidence.get("missing_or_uncertain", []) if evidence else [],
                "contacts": contact_records,
            },
        })
    return {
        "history_id": detail["id"],
        "query": detail["result"]["query"],
        "created_at": detail["created_at"],
        "duration_ms": detail["duration_ms"],
        "prospects": prospects,
        "trace_summary": {
            "provider_request_usage":
                trace.get("provider_request_usage", 0),
            "estimated_cost_status":
                trace.get("estimated_cost_status", "not_measured"),
            "searches": trace.get("searches", []),
            "rejection_reasons": [
                {
                    "candidate_id": decision.get("candidate_id"),
                    "reasons": decision.get("reasons", []),
                }
                for decision in decisions
                if decision.get("decision") == "rejected"
            ],
        },
    }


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
