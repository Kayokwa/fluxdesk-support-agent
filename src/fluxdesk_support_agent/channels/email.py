import os
import re
import smtplib
from contextlib import closing, suppress
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from hashlib import sha256

from fluxdesk_support_agent.schemas import Ticket


SMTP_SERVER = (os.environ.get("SMTP_HOST", "127.0.0.1"), 1025)  # Mailpit
SUPPORT_ADDRESS = "support@fluxdesk.example"
# Ours, never the customer's: anyone can write a subject and put someone else in From.
REPLY_SUBJECT = "Your message to Fluxdesk support"
MAX_BODY = 20_000
MAX_SUBJECT = 300
MAX_ADDRESS = 320
MAX_HEADER = 10_000
# Text nobody can see but a model can read. Joiners and emoji styles stay: Persian and emoji need them.
HIDDEN = (
    "\x01-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b\u200e\u200f"
    "\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0d\ufeff\uffa0\ufff0-\ufff8"
    "\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff"
)
DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015"  # the ones a card number may use


class UnreadableEmail(ValueError):
    pass


class ShortHeaders(policy.EmailPolicy):
    def header_fetch_parse(self, name: str, value: str) -> str:
        # Reading one huge header can take Python minutes.
        if len(value) > MAX_HEADER:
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


def ticket_from_email(raw: bytes) -> Ticket:
    message = message_from_bytes(raw, policy=ShortHeaders())
    assert isinstance(message, EmailMessage)

    message_id = message.get("Message-ID")
    _, sender = parseaddr(message.get("From", ""))
    body_part = message.get_body(preferencelist=("plain",))
    if not message_id or "@" not in sender or body_part is None:
        raise UnreadableEmail("email needs a Message-ID, a From address and a plain-text body")
    if len(sender) > MAX_ADDRESS:
        raise UnreadableEmail("the From address is too long")

    return Ticket(
        # Hashed: a Message-ID can hold an address, and ours ends up in public issue titles and logs.
        id=sha256(message_id.strip("<>").encode()).hexdigest()[:16],
        channel="email",
        sender=sender,
        # One line: an encoded subject can hide a line break.
        subject=shorten(" ".join(visible(message.get("Subject", "")).split()), MAX_SUBJECT),
        # shortcut: anything past this is cut, so one email can't run up a large bill. Raise it for long emails.
        body=shorten(visible(body_part.get_content()).strip(), MAX_BODY),
    )


def send_email(ticket: Ticket, to: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = SUPPORT_ADDRESS
    message["To"] = to
    message["Subject"] = REPLY_SUBJECT
    # The same ID every time, so a repeated send looks like a copy.
    name = ticket.id.replace("@", ".")
    message["Message-ID"] = f"<{name}.reply@fluxdesk.example>"
    message.set_content(body)
    with closing(smtplib.SMTP(*SMTP_SERVER, timeout=10)) as server:
        server.send_message(message)
        # It's sent. An error now would make us send it again.
        with suppress(OSError):
            server.quit()
