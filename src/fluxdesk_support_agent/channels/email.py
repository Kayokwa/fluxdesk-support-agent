import hmac
import os
import re
import smtplib
import time
from base64 import b64decode, b64encode
from binascii import Error as NotBase64
from collections.abc import Mapping
from contextlib import closing, suppress
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from hashlib import sha256
from typing import Literal
from urllib.parse import quote

import httpx

from fluxdesk_support_agent.schemas import Ticket


SMTP_SERVER = (os.environ.get("SMTP_HOST", "127.0.0.1"), 1025)  # Mailpit
SUPPORT_ADDRESS = os.environ.get("SUPPORT_ADDRESS") or "support@fluxdesk.example"
# Ours, never the customer's: anyone can write a subject and put someone else in From.
REPLY_SUBJECT = "Your message to Fluxdesk support"
# So that other machines don't answer our replies (RFC 3834).
AUTOMATIC = {"Auto-Submitted": "auto-replied"}
MAX_BODY = 20_000
MAX_SUBJECT = 300
MAX_ADDRESS = 320
MAX_HEADER = 10_000
MAX_PART_HEADER = 2_000
MAX_EMAIL = 10_000_000
MAX_PARTS = 50
MAX_AGE = 300  # seconds
# Type, Transfer-Encoding, Disposition and ID: a part has up to
# four, and reading a long one is slow.
PART_HEADER = re.compile(rb"(?:^|[\r\n])content-[tdi]", re.IGNORECASE)
PART_BORDER = re.compile(rb"[\r\n]--")
# Text nobody can see but a model can read. Joiners and emoji styles stay: Persian and emoji need them.
HIDDEN = (
    "\x01-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b\u200e\u200f"
    "\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0d\ufeff\uffa0\ufff0-\ufff8"
    "\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff"
)
DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015"  # the ones a card number may use


class UnreadableEmail(ValueError):
    pass


class AutomaticEmail(Exception):
    """No person wrote it, so nobody is waiting for an answer."""


class ShortHeaders(policy.EmailPolicy):
    def header_fetch_parse(self, name: str, value: str) -> str:
        # Reading one huge header can take Python minutes.
        part = name.lower().startswith("content-")
        if len(value) > (MAX_PART_HEADER if part else MAX_HEADER):
            raise UnreadableEmail(f"the {name} header is too long")
        return super().header_fetch_parse(name, value)


def visible(text: str) -> str:
    return re.sub(f"[{HIDDEN}]", "", text)


def shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    # Half an address or card number isn't recognised, so it would never be redacted: drop
    # the last word, then any digit groups before it.
    kept = text[:limit].rstrip()
    end = len(kept) - len(kept.split()[-1])
    while end and (kept[end - 1].isdigit() or kept[end - 1].isspace() or kept[end - 1] in DASHES):
        end -= 1
    return kept[:end]


def is_automatic(message: EmailMessage, sender: str) -> bool:
    mark = message.get("Auto-Submitted", "no").strip().lower()
    bounce = (
        message.get_content_type() == "multipart/report"
        or message.get("Return-Path", "").strip() == "<>"
        or sender.lower().startswith("mailer-daemon@")
    )
    ours = SUPPORT_ADDRESS.rpartition("@")[2].lower()
    from_us = sender.rpartition("@")[2].lower() == ours
    # "no" can be followed by a comment or options.
    return re.match(r"no\b(?!-)", mark) is None or bounce or from_us


def ticket_from_email(raw: bytes) -> Ticket:
    try:
        return read_email(raw)
    except (UnreadableEmail, AutomaticEmail):
        raise
    except Exception as error:
        # Python's parser fails in many ways on a damaged email.
        raise UnreadableEmail("the email is damaged") from error


def read_email(raw: bytes) -> Ticket:
    if len(raw) > MAX_EMAIL:
        raise UnreadableEmail("the email is too large")
    # Python reads them while it splits the email, so count first.
    if (
        len(PART_HEADER.findall(raw)) > 4 * MAX_PARTS
        or len(PART_BORDER.findall(raw)) > 100 * MAX_PARTS
    ):
        raise UnreadableEmail("the email has too many parts")
    message = message_from_bytes(raw, policy=ShortHeaders())
    assert isinstance(message, EmailMessage)

    # As they were sent: reading each header takes Python time.
    sent = [(name.lower(), value) for name, value in message.raw_items()]
    # With two, we could read one and Resend check the other.
    if [name for name, _ in sent].count("from") != 1:
        raise UnreadableEmail("the email needs one From line")
    _, sender = parseaddr(message["From"])
    if is_automatic(message, sender):
        raise AutomaticEmail
    message_id = message.get("Message-ID")
    # Python cuts a badly written one short.
    exact_id = dict(sent).get("message-id", "")
    body_part = message.get_body(preferencelist=("plain",))
    if not message_id or "@" not in sender or body_part is None:
        raise UnreadableEmail("email needs a Message-ID, a From address and a plain-text body")
    if len(sender) > MAX_ADDRESS:
        raise UnreadableEmail("the From address is too long")

    return Ticket(
        # Hashed: a Message-ID can hold an address, and ours ends up in public issue titles and logs.
        id=sha256(exact_id.strip().strip("<>").encode("utf-8", "replace")).hexdigest()[:16],
        channel="email",
        sender=sender,
        # One line: an encoded subject can hide a line break.
        subject=shorten(" ".join(visible(message.get("Subject", "")).split()), MAX_SUBJECT),
        # shortcut: anything past this is cut, so one email can't run up a large bill. Raise it for long emails.
        body=shorten(visible(body_part.get_content()).strip(), MAX_BODY),
    )


def signed_by_resend(
    headers: Mapping[str, str], body: bytes
) -> bool:
    secret = os.environ.get("RESEND_WEBHOOK_SECRET", "")
    sent_at = headers.get("svix-timestamp", "")
    if not re.fullmatch("[0-9]{1,12}", sent_at):
        return False
    # An old request could be a copy that somebody kept.
    if abs(time.time() - int(sent_at)) > MAX_AGE:
        return False
    name = headers.get("svix-id", "")
    signed = f"{name}.{sent_at}.".encode() + body
    try:
        key = b64decode(secret.removeprefix("whsec_"), validate=True)
    except NotBase64:
        return False
    if not key:  # anyone could sign with an empty one
        return False
    right = b64encode(hmac.digest(key, signed, "sha256"))
    # There are several while a secret is being replaced.
    return any(
        hmac.compare_digest(b"v1," + right, given.encode())
        for given in headers.get("svix-signature", "").split()
    )


def resend_client() -> httpx.Client:
    key = os.environ.get("RESEND_API_KEY")
    if not key:
        raise EnvironmentError("set RESEND_API_KEY in .env for real email")
    return httpx.Client(
        base_url="https://api.resend.com",
        headers={"Authorization": f"Bearer {key}"},
        timeout=10,
    )


def fetch_email(email_id: str) -> tuple[bytes, str]:
    """The original email, and Resend's DMARC result for it."""
    with resend_client() as resend:
        path = f"/emails/receiving/{quote(email_id, safe='')}"
        email = resend.get(path).raise_for_status().json()
    if not email["raw"]:
        raise OSError("Resend has no original for this email")
    raw = b""
    # Another server, so it doesn't get our key.
    with httpx.stream("GET", email["raw"]["download_url"], timeout=10) as file:
        for piece in file.raise_for_status().iter_bytes():
            raw += piece
            if len(raw) > MAX_EMAIL:
                break  # ticket_from_email refuses it
    return raw, (email["authentication"] or {}).get("dmarc", "unknown")


def check_sender(
    ours: str, theirs: str, dmarc: str
) -> Literal["real", "forged", "unknown"]:
    if dmarc == "fail":
        return "forged"
    # Resend checked the address it read, so it must be ours too.
    same = ours.lower() == theirs.lower()
    return "real" if dmarc == "pass" and same else "unknown"


def send_email(ticket: Ticket, to: str, body: str) -> None:
    if os.environ.get("RESEND_API_KEY"):
        send_with_resend(ticket, to, body)
    else:
        send_to_test_mailbox(ticket, to, body)


def send_with_resend(ticket: Ticket, to: str, body: str) -> None:
    with resend_client() as resend:
        resend.post(
            "/emails",
            # Sent twice within 24 hours, it goes out once.
            headers={"Idempotency-Key": f"reply-{ticket.id}"},
            json={
                "from": f"Fluxdesk support <{SUPPORT_ADDRESS}>",
                "to": [to],
                "subject": REPLY_SUBJECT,
                "text": body,
                "headers": AUTOMATIC,
            },
        ).raise_for_status()


def send_to_test_mailbox(ticket: Ticket, to: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = SUPPORT_ADDRESS
    message["To"] = to
    message["Subject"] = REPLY_SUBJECT
    for name, value in AUTOMATIC.items():
        message[name] = value
    # The same ID every time, so a repeated send looks like a copy.
    name = ticket.id.replace("@", ".")
    message["Message-ID"] = f"<{name}.reply@fluxdesk.example>"
    message.set_content(body)
    with closing(smtplib.SMTP(*SMTP_SERVER, timeout=10)) as server:
        server.send_message(message)
        # It's sent. An error now would make us send it again.
        with suppress(OSError):
            server.quit()
