import logging
import secrets
import smtplib
from typing import Annotated, Self

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import mail
from .database import config, engine
from .models import PasswordReset, User, UserSession, now
from .security import (
    DB,
    RESET_TTL,
    Account,
    digest,
    dummy_hash,
    hasher,
    issue_session,
    matches,
    revoke,
    throttle,
)

router = APIRouter(prefix="/api/workspace", include_in_schema=False)
logger = logging.getLogger(__name__)
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Password = Annotated[SecretStr, Field(min_length=1, max_length=128)]
NewPassword = Annotated[SecretStr, Field(min_length=12, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Address(Input):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        value = value.lower()
        if len(value) > 254:
            raise ValueError("Email is too long.")
        return value


class Login(Address):
    password: Password


class ChoosePassword(Input):
    password: NewPassword
    confirm: Password

    @model_validator(mode="after")
    def confirmed(self) -> Self:
        if self.password != self.confirm:
            raise ValueError("Passwords must match.")
        return self


class Signup(ChoosePassword, Address):
    name: Name


class Reset(ChoosePassword):
    token: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Change(ChoosePassword):
    current: Password


class Profile(Input):
    name: Name


def limit(request: Request, db: DB, operation: str, identity: str | None = None):
    # Use the socket peer. Only Uvicorn's configured trusted proxies may rewrite it.
    peer = request.client.host if request.client else "unknown"
    throttle(db, operation + "/ip", peer, 30)
    if identity:
        throttle(db, operation + "/account", identity, 8)


@router.post("/signup")
def signup(data: Signup, db: DB, request: Request):
    limit(request, db, "signup", data.email)
    encoded = hasher.hash(data.password.get_secret_value())
    db.add(User(email=data.email, name=data.name, password_hash=encoded))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if not db.scalar(select(User.id).where(User.email == data.email)):
            raise
    return {"message": "Continue by signing in with your email and password."}


@router.post("/login")
def login(data: Login, db: DB, request: Request, response: Response):
    limit(request, db, "login", data.email)
    user = db.scalar(select(User).where(User.email == data.email).with_for_update())
    if (
        not matches(
            user.password_hash if user else dummy_hash, data.password.get_secret_value()
        )
        or not user
    ):
        raise HTTPException(401, "The email or password is incorrect.")
    issue_session(db, user, response, request)
    return {"name": user.name}


@router.post("/logout")
def logout(request: Request, db: DB, response: Response):
    settings = config()
    db.execute(
        delete(UserSession).where(
            UserSession.digest == digest(request.cookies.get(settings.cookie, ""))
        )
    )
    db.commit()
    response.delete_cookie(
        settings.cookie, path="/", httponly=True, secure=settings.secure, samesite="lax"
    )
    return {"ok": True}


def deliver_recovery(email: str, client: smtplib.SMTP):
    settings = config()
    token = secrets.token_urlsafe(32)
    try:
        with client, Session(engine(settings.database_url)) as db:
            user = db.scalar(select(User).where(User.email == email).with_for_update())
            if user:
                db.execute(
                    delete(PasswordReset).where(PasswordReset.expires_at <= now())
                )
                db.add(
                    PasswordReset(
                        user_id=user.id,
                        digest=digest(token),
                        expires_at=now() + RESET_TTL,
                    )
                )
                db.flush()
                mail.send_reset(client, settings, email, token)
                db.commit()
    except (OSError, smtplib.SMTPException):
        logger.error("Password recovery email delivery failed.")


@router.post("/forgot-password", status_code=202)
def forgot(data: Address, request: Request, db: DB, tasks: BackgroundTasks):
    limit(request, db, "forgot", data.email)
    settings = config()
    if not mail.available(settings):
        raise HTTPException(503, "Password recovery email delivery is not configured.")
    try:
        client = mail.connect(settings)
    except (OSError, smtplib.SMTPException):
        raise HTTPException(
            503, "Password recovery email is temporarily unavailable."
        ) from None
    tasks.add_task(deliver_recovery, data.email, client)
    return {
        "message": "If your email matches an account, check your inbox for a reset link."
    }


@router.post("/reset-password")
def reset(data: Reset, request: Request, db: DB):
    limit(request, db, "reset")
    key = digest(data.token)
    valid = select(PasswordReset.user_id).where(
        PasswordReset.digest == key, PasswordReset.expires_at > now()
    )
    user = db.scalar(
        select(User).where(User.id == valid.scalar_subquery()).with_for_update()
    )
    # Recheck after taking the user lock so two redemptions cannot both succeed.
    if not user or not db.scalar(valid):
        raise HTTPException(
            400, "This reset link has expired or has already been used."
        )
    user.password_hash = hasher.hash(data.password.get_secret_value())
    revoke(db, user)
    db.commit()
    return {"message": "Password updated. Sign in with your new password."}


@router.patch("/profile")
def profile(data: Profile, user: Account, db: DB):
    user.name = data.name
    db.commit()
    return {"name": user.name}


@router.post("/password")
def change_password(
    data: Change, user: Account, request: Request, response: Response, db: DB
):
    limit(request, db, "password", user.id)
    db.refresh(user, with_for_update=True)
    if not matches(user.password_hash, data.current.get_secret_value()):
        raise HTTPException(400, "Your current password is incorrect.")
    user.password_hash = hasher.hash(data.password.get_secret_value())
    revoke(db, user)
    issue_session(db, user, response, request)
    return {"message": "Password updated. Other sessions have been signed out."}
