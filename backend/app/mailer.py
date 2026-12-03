"""Send email via SMTP when configured; otherwise capture it in the dev outbox."""
import os
import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from .models import DevOutbox

SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
MAIL_FROM = os.getenv("MAIL_FROM", "no-reply@ledger.local")


def send_email(db: Session, to: str, subject: str, body: str) -> None:
    if not SMTP_HOST:
        db.add(DevOutbox(to_address=to, subject=subject, body=body))
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = MAIL_FROM, to, subject
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.starttls()
        if SMTP_USER:
            smtp.login(SMTP_USER, SMTP_PASSWORD or "")
        smtp.send_message(msg)
