"""Approved SMTP delivery. Ambiguous sends require reconciliation instead of automatic redelivery."""
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.message import EmailMessage
from email.utils import make_msgid
import smtplib
import ssl
from typing import Annotated

from pydantic import Field, field_validator
from .registry import Arguments, ToolHandler


class EmailArgs(Arguments):
    to: Annotated[str, Field(min_length=3, max_length=254)]
    subject: Annotated[str, Field(min_length=1, max_length=200)]
    body: Annotated[str, Field(min_length=1, max_length=5000)]

    @field_validator("to")
    @classmethod
    def recipient(cls, value):
        try:
            address = Address(addr_spec=value)
        except (TypeError, ValueError, HeaderParseError) as exc:
            raise ValueError("Expected one email address") from exc
        if not address.domain or any(c in value for c in "\r\n,;"):
            raise ValueError("Expected one email address")
        return value

    @field_validator("subject")
    @classmethod
    def subject_line(cls, value):
        if "\n" in value or "\r" in value:
            raise ValueError("Expected a single subject line")
        return value


class SmtpDelivery:
    def __init__(self, host, port, sender, user="", password=""):
        self.host, self.port, self.sender = host, port, sender
        self.user, self.password = user, password

    def send(self, args, message_id):
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = self.sender, args.to, args.subject
        message["Message-ID"] = message_id
        message.set_content(args.body)
        with smtplib.SMTP_SSL(self.host, self.port, timeout=12, context=ssl.create_default_context()) as smtp:
            if self.user:
                smtp.login(self.user, self.password)
            smtp.send_message(message)


class EmailTool(ToolHandler[EmailArgs]):
    name = "send_email"
    description = "Send one email after the user explicitly approves the exact recipient, subject and body."
    arguments = EmailArgs
    approval = True

    def __init__(self, db, delivery):
        self.db, self.delivery = db, delivery
        with db.connection() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS mail_delivery(
                sid TEXT, request TEXT, call TEXT, msgid TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY(sid,request,call))""")

    def run(self, owner, args, operation):
        mid = make_msgid(domain="turnrelay.local")
        with self.db.connection() as conn:
            added = conn.execute("INSERT INTO mail_delivery VALUES (?,?,?,?,'pending') ON CONFLICT(sid,request,call) DO NOTHING", (*operation, mid))
            if not added.rowcount:
                row = conn.execute("SELECT status,msgid FROM mail_delivery WHERE sid=? AND request=? AND call=?",
                                   operation).fetchone()
                return ("SMTP accepted " if row[0] == "sent" else "Delivery unconfirmed; check mail logs for ") + row[1]
        try:
            self.delivery.send(args, mid)
        except (OSError, smtplib.SMTPException):
            return "Delivery unconfirmed; check mail logs for " + mid
        with self.db.connection() as conn:
            conn.execute("UPDATE mail_delivery SET status='sent' WHERE sid=? AND request=? AND call=?", operation)
        return "SMTP accepted " + mid
