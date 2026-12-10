"""Transactional email delivery service for invitation links (console/test & SMTP)."""

import asyncio
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from urllib.parse import urlencode
from uuid import UUID

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SentInvitationEmail:
    """In-memory capture record used by the console/test email backend."""

    to_email: str
    organization_id: UUID
    organization_name: str
    invitation_id: UUID
    invite_token: str
    accept_url: str


_SENT_INVITATION_EMAILS: list[SentInvitationEmail] = []


def get_sent_invitation_emails() -> list[SentInvitationEmail]:
    """Return captured console/test invitation emails (for automated test verification)."""
    return list(_SENT_INVITATION_EMAILS)


def clear_sent_invitation_emails() -> None:
    """Clear captured console/test invitation emails."""
    _SENT_INVITATION_EMAILS.clear()


def _send_via_smtp(
    *,
    host: str,
    port: int,
    username: str | None,
    password: str | None,
    use_tls: bool,
    message: EmailMessage,
) -> None:
    with smtplib.SMTP(host, port, timeout=10) as client:
        if use_tls:
            client.starttls()
        if username and password:
            client.login(username, password)
        client.send_message(message)


async def send_invitation_email(
    *,
    to_email: str,
    organization_name: str,
    organization_id: UUID,
    invitation_id: UUID,
    invite_token: str,
) -> None:
    """Deliver an invitation email via configured provider without ever logging raw tokens."""
    settings = get_settings()
    query = urlencode({"invite_token": invite_token})
    accept_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/settings/users?{query}"

    if settings.EMAIL_BACKEND == "console":
        _SENT_INVITATION_EMAILS.append(
            SentInvitationEmail(
                to_email=to_email,
                organization_id=organization_id,
                organization_name=organization_name,
                invitation_id=invitation_id,
                invite_token=invite_token,
                accept_url=accept_url,
            )
        )
        logger.info(
            "Invitation email dispatched (console backend)",
            extra={
                "extra_fields": {
                    "recipient": to_email,
                    "organization_id": str(organization_id),
                    "invitation_id": str(invitation_id),
                    "backend": "console",
                }
            },
        )
        return

    if not settings.SMTP_HOST:
        raise RuntimeError("SMTP_HOST must be configured when EMAIL_BACKEND is 'smtp'.")

    msg = EmailMessage()
    msg["Subject"] = f"You have been invited to join {organization_name} on {settings.APP_NAME}"
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg.set_content(
        f"You have been invited to join {organization_name}.\n\n"
        f"Accept your invitation at:\n{accept_url}\n\n"
        f"This invitation expires in {settings.INVITATION_EXPIRE_HOURS} hours.\n"
    )

    smtp_password = (
        settings.SMTP_PASSWORD.get_secret_value() if settings.SMTP_PASSWORD is not None else None
    )
    await asyncio.to_thread(
        _send_via_smtp,
        host=settings.SMTP_HOST,
        port=settings.SMTP_PORT,
        username=settings.SMTP_USERNAME,
        password=smtp_password,
        use_tls=settings.SMTP_USE_TLS,
        message=msg,
    )
    logger.info(
        "Invitation email dispatched via SMTP",
        extra={
            "extra_fields": {
                "recipient": to_email,
                "organization_id": str(organization_id),
                "invitation_id": str(invitation_id),
                "backend": "smtp",
            }
        },
    )
