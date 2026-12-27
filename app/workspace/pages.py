from collections.abc import Iterator
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from .database import config, database
from .models import Bookmark, History, ImportedProspect, User
from .records import timestamp
from .security import current_user

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")
PLATFORMS = ("LinkedIn", "Instagram", "Facebook", "YouTube", "X", "Threads")
EXAMPLES = (
    "Find SaaS founders in London",
    "CEOs of fintech companies in New York",
    "Engineering leaders in Berlin",
    "Recruiters at enterprise software companies",
    "Business owners in Dubai",
)
templates.env.filters["timestamp"] = timestamp
templates.env.filters["initials"] = lambda name: "".join(
    s[0] for s in name.split()[:2]
).upper()
templates.env.globals.update(platforms=PLATFORMS, examples=EXAMPLES)


def render(request: Request, template: str, **context):
    return templates.TemplateResponse(request, template, context)


@router.get("/")
def landing(request: Request):
    return render(request, "landing.html")


@router.get("/privacy")
def privacy(request: Request):
    return render(request, "privacy.html")


@router.get("/login")
@router.get("/signup")
@router.get("/forgot-password")
@router.get("/reset-password")
def auth_page(request: Request):
    return render(request, "auth.html", mode=request.url.path.rsplit("/", 1)[-1])


def signed_in(request: Request) -> Iterator[tuple[User, Session]]:
    redirect = HTTPException(303, headers={"Location": "/login"})
    if not request.cookies.get(config().cookie):
        raise redirect
    for db in database():
        try:
            user = current_user(request, db)
        except HTTPException as exc:
            if exc.status_code == 401:
                raise redirect from None
            raise
        yield user, db


Workspace = Annotated[tuple[User, Session], Depends(signed_in)]


@router.get("/dashboard")
def discover(request: Request, workspace: Workspace):
    return render(request, "discover.html", user=workspace[0], section="Discover")


@router.get("/dashboard/settings")
def settings_page(request: Request, workspace: Workspace):
    return render(request, "settings.html", user=workspace[0], section="Settings")


@router.get("/dashboard/inspector")
def inspector(
    request: Request,
    workspace: Workspace,
    history_id: str = "",
):
    user, db = workspace
    stmt = select(History).where(History.user_id == user.id)
    if history_id:
        stmt = stmt.where(History.id == history_id)
    else:
        stmt = stmt.order_by(History.created_at.desc(), History.id)
    row = db.scalar(stmt.limit(1))
    return render(
        request,
        "inspector.html",
        user=user,
        section="Discovery Inspector",
        row=row,
        history_id=history_id,
    )


@router.get("/dashboard/import")
def import_page(request: Request, workspace: Workspace):
    user, db = workspace
    rows = db.scalars(
        select(ImportedProspect)
        .where(ImportedProspect.user_id == user.id)
        .order_by(ImportedProspect.created_at.desc(), ImportedProspect.id)
        .limit(100)
    )
    return render(
        request,
        "import.html",
        user=user,
        section="Import & Enrich",
        rows=list(rows),
    )




FilterText = Annotated[str, Query(max_length=300)]
Page = Annotated[int, Query(ge=1, le=1000000)]


def library(request, workspace, statement, section, page, **filters):
    size = 24
    rows = list(
        workspace[1].scalars(statement.offset((page - 1) * size).limit(size + 1))
    )
    return render(
        request,
        "library.html",
        user=workspace[0],
        section=section,
        rows=rows[:size],
        previous="?" + urlencode({**filters, "page": page - 1}) if page > 1 else None,
        following="?" + urlencode({**filters, "page": page + 1})
        if len(rows) > size
        else None,
        **filters,
    )


@router.get("/dashboard/history")
def history(request: Request, workspace: Workspace, q: FilterText = "", page: Page = 1):
    stmt = select(History).where(History.user_id == workspace[0].id)
    if q:
        stmt = stmt.where(History.query.icontains(q, autoescape=True))
    return library(
        request,
        workspace,
        stmt.order_by(History.created_at.desc(), History.id),
        "Search history",
        page,
        q=q,
    )


@router.get("/dashboard/saved")
def saved(
    request: Request,
    workspace: Workspace,
    q: FilterText = "",
    platform: FilterText = "",
    page: Page = 1,
):
    user, db = workspace
    stmt = select(Bookmark).where(Bookmark.user_id == user.id)
    if q:
        stmt = stmt.where(
            or_(
                *(
                    Bookmark.prospect[field].as_string().icontains(q, autoescape=True)
                    for field in ("name", "location")
                )
            )
        )
    if platform:
        if db.get_bind().dialect.name == "postgresql":
            stmt = stmt.where(
                cast(Bookmark.prospect, JSONB).contains(
                    {"social_link": [{"platform": platform}]}
                )
            )
        else:
            links = func.json_each(Bookmark.prospect, "$.social_link").table_valued(
                "value"
            )
            stmt = stmt.where(
                select(1)
                .select_from(links)
                .where(func.json_extract(links.c.value, "$.platform") == platform)
                .exists()
            )
    return library(
        request,
        workspace,
        stmt.order_by(Bookmark.created_at.desc(), Bookmark.id),
        "Saved prospects",
        page,
        q=q,
        platform=platform,
    )
