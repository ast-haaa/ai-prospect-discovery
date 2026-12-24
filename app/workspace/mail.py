import smtplib
import ssl
from email.message import EmailMessage

from .database import Config


def available(settings: Config) -> bool:
    return bool(
        settings.smtp_host
        and settings.smtp_sender
        and settings.smtp_mode in {"starttls", "ssl"}
        and bool(settings.smtp_user) == bool(settings.smtp_password)
    )


def send_reset(
    client: smtplib.SMTP, settings: Config, recipient: str, token: str
) -> None:
    message = EmailMessage()
    message["Subject"] = "Reset your Prospect Discovery password"
    message["From"] = settings.smtp_sender
    message["To"] = recipient
    message.set_content(
        "Use this single-use link within 30 minutes to choose a new password.\n\n"
        f"{settings.origin}/reset-password#token={token}\n\n"
        "If you did not request this, you can ignore this email."
    )
    client.send_message(message)


def connect(settings: Config) -> smtplib.SMTP:
    context = ssl.create_default_context()
    if settings.smtp_mode == "ssl":
        client = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=8, context=context
        )
    else:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=8)
    try:
        if settings.smtp_mode == "starttls":
            client.starttls(context=context)
        if settings.smtp_user:
            client.login(settings.smtp_user, settings.smtp_password)
        return client
    except BaseException:
        client.close()
        raise
