"""Outgoing email over SMTP. Reports honestly whether anything was sent."""

import logging
from email.message import EmailMessage
from typing import Literal

import aiosmtplib

from .config import get_settings

log = logging.getLogger("punct")
EmailStatus = Literal["sent", "failed", "not_configured"]


async def send(to: str, subject: str, text: str) -> EmailStatus:
    s = get_settings()
    if not s.email_configured:
        return "not_configured"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.email_from, to, " ".join(subject.split())
    msg.set_content(text)
    try:
        await aiosmtplib.send(
            msg,
            hostname=s.smtp_host,
            port=s.smtp_port,
            username=s.smtp_username,
            password=s.smtp_password.get_secret_value() if s.smtp_password else None,
            use_tls=s.smtp_port == 465,
            start_tls=s.smtp_starttls if s.smtp_port != 465 else False,
            timeout=10,
        )
    except (aiosmtplib.SMTPException, OSError):
        log.exception("email delivery failed")
        return "failed"
    return "sent"
