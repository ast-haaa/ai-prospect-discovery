import csv
import io
import re
from dataclasses import asdict
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.services.prospect_service import DiscoveryTrace, UnsupportedQuery
from app.services.provider_http import ProviderError

from .models import Bookmark, ImportedProspect
from .security import DB, Account, digest

router = APIRouter(prefix="/api/workspace", include_in_schema=False)


class ImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, Field(min_length=1, max_length=100_000)]


class SaveImportedProspect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: Annotated[int, Field(ge=0, strict=True)]


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DOMAIN = re.compile(
    r"^(?:https?://)?(?:www\.)?[A-Za-z0-9]"
    r"(?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}(?:/.*)?$"
)


def parse_import_text(text: str) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    for line in io.StringIO(text):
        line = line.strip()
        if not line:
            continue
        try:
            cells = next(csv.reader([line]))
        except csv.Error:
            cells = [line]
        for cell in cells:
            value = cell.strip().strip("\"'")
            if not value or value.casefold() in {
                "email", "domain", "company", "name", "website"
            }:
                continue
            if EMAIL.fullmatch(value):
                values.append(("email", value.casefold()))
                continue
            candidate = value
            if "://" in candidate:
                candidate = urlsplit(candidate).hostname or candidate
            if DOMAIN.fullmatch(candidate):
                values.append(("domain", candidate.casefold().removeprefix("www.")))
            else:
                values.append(("company", value[:254]))
    return list(dict.fromkeys(values))[:50]


@router.post("/import")
async def import_data(
    data: ImportInput,
    request: Request,
    user: Account,
    db: DB,
) -> dict:
    service = getattr(request.app.state, "discovery_service", None)
    records: list[dict] = []
    for source_type, source_value in parse_import_text(data.text):
        identity = digest(f"{source_type}:{source_value}")
        existing = db.scalar(
            select(ImportedProspect).where(
                ImportedProspect.user_id == user.id,
                ImportedProspect.identity == identity,
            )
        )
        if existing:
            records.append({
                "id": existing.id,
                "source_type": existing.source_type,
                "source_value": existing.source_value,
                "status": existing.status,
                "prospect": existing.prospect,
            })
            continue

        status = "unverified_email_source"
        prospect = None
        trace = None
        if source_type == "email":
            trace = {
                "source_type": "email",
                "identity_assumption": False,
                "message": "Email submitted as source data only; no identity was inferred.",
                "evidence": [],
            }
            search_index = getattr(request.app.state, "search_index", None)
            if search_index is not None:
                try:
                    hits = await search_index.search(
                        f'"{source_value}" professional profile contact'
                    )
                    evidence = [
                        {
                            "source_url": hit.url,
                            "source_title": hit.title,
                            "supporting_evidence": hit.snippet[:1000],
                            "source_type": "search_result",
                        }
                        for hit in hits[:4]
                        if source_value.casefold()
                        in f"{hit.title}\n{hit.snippet}".casefold()
                    ]
                    trace["evidence"] = evidence
                    status = "public_evidence_found" if evidence else "no_public_evidence"
                except (ProviderError, TimeoutError):
                    status = "provider_error"
                    trace["provider_error"] = "search unavailable"
        elif service is not None:
            trace = DiscoveryTrace()
            trace.original_query = (
                f"public professionals associated with {source_value}"
            )
            try:
                found = await service.discover(trace.original_query, trace)
                prospect = {
                    "success": True,
                    "query": trace.original_query,
                    "total_prospects": len(found),
                    "prospects": [
                        item.model_dump(mode="json") for item in found
                    ],
                }
                status = "evidence_search_completed"
            except (ProviderError, UnsupportedQuery, TimeoutError) as exc:
                status = "provider_error"
                trace.relevance_evaluator_error = type(exc).__name__
        else:
            status = "enrichment_unavailable"
            trace = {
                "message": "Discovery provider is not configured.",
                "identity_assumption": False,
            }

        serialized_trace = None
        if isinstance(trace, DiscoveryTrace):
            serialized_trace = asdict(trace)
            if trace.intent is not None:
                serialized_trace["intent"] = trace.intent.model_dump(mode="json")
            if trace.effective_intent is not None:
                serialized_trace["effective_intent"] = (
                    trace.effective_intent.model_dump(mode="json")
                )
        else:
            serialized_trace = trace

        row = ImportedProspect(
            user_id=user.id,
            identity=identity,
            source_type=source_type,
            source_value=source_value,
            status=status,
            prospect=prospect,
            trace=serialized_trace,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(
                select(ImportedProspect).where(
                    ImportedProspect.user_id == user.id,
                    ImportedProspect.identity == identity,
                )
            )
            if existing is None:
                raise
            row = existing
        records.append({
            "id": row.id,
            "source_type": row.source_type,
            "source_value": row.source_value,
            "status": row.status,
            "prospect": row.prospect,
        })
    return {"count": len(records), "records": records}


@router.get("/imports")
def list_imports(user: Account, db: DB) -> dict:
    rows = db.scalars(
        select(ImportedProspect)
        .where(ImportedProspect.user_id == user.id)
        .order_by(ImportedProspect.created_at.desc(), ImportedProspect.id)
        .limit(100)
    )
    return {
        "records": [
            {
                "id": row.id,
                "source_type": row.source_type,
                "source_value": row.source_value,
                "status": row.status,
                "prospect": row.prospect,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }


@router.post("/imports/{key}/save")
def save_imported(
    key: str,
    data: SaveImportedProspect,
    user: Account,
    db: DB,
):
    row = db.scalar(
        select(ImportedProspect).where(
            ImportedProspect.id == key,
            ImportedProspect.user_id == user.id,
        )
    )
    if row is None:
        raise HTTPException(404, "This import could not be found.")
    if not isinstance(row.prospect, dict):
        raise HTTPException(404, "This import has no enriched prospects.")
    prospects = row.prospect.get("prospects")
    if not isinstance(prospects, list) or data.index >= len(prospects):
        raise HTTPException(404, "This prospect could not be found.")
    prospect = prospects[data.index]
    if not isinstance(prospect, dict):
        raise HTTPException(404, "This prospect could not be found.")
    social = prospect.get("social_link")
    if not isinstance(social, list):
        social = []
    profiles = {
        link["link"]
        for link in social
        if isinstance(link, dict)
        and link.get("platform") not in {"Email", "Phone", "WhatsApp"}
        and isinstance(link.get("link"), str)
    }
    name = prospect.get("name")
    location = prospect.get("location")
    if profiles:
        identity = digest(min(sorted(profiles)))
    elif isinstance(name, str) and isinstance(location, str):
        identity = digest(name.casefold() + "|" + location.casefold())
    else:
        raise HTTPException(422, "This prospect has insufficient evidence to save.")

    existing = db.scalar(
        select(Bookmark).where(
            Bookmark.user_id == user.id,
            Bookmark.identity == identity,
        )
    )
    if existing:
        return {"id": existing.id}
    bookmark = Bookmark(
        user_id=user.id,
        identity=identity,
        prospect=prospect,
    )
    db.add(bookmark)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(Bookmark).where(
                Bookmark.user_id == user.id,
                Bookmark.identity == identity,
            )
        )
        if existing is None:
            raise
        return {"id": existing.id}
    return {"id": bookmark.id}


@router.delete("/imports/{key}")
def delete_import(key: str, user: Account, db: DB):
    row = db.scalar(
        select(ImportedProspect).where(
            ImportedProspect.id == key,
            ImportedProspect.user_id == user.id,
        )
    )
    if row is None:
        raise HTTPException(404, "This import could not be found.")
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.delete("/imports")
def clear_imports(user: Account, db: DB):
    db.execute(
        delete(ImportedProspect).where(ImportedProspect.user_id == user.id)
    )
    db.commit()
    return {"ok": True}
