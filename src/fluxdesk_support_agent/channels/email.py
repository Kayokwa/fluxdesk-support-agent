import os
import smtplib
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr

from fluxdesk_support_agent.schemas import Ticket


SMTP_SERVER = (os.environ.get("SMTP_HOST", "127.0.0.1"), 1025)  # Mailpit
SUPPORT_ADDRESS = "support@fluxdesk.example"
MAX_BODY = 20_000


class UnreadableEmail(ValueError):
    pass


def ticket_from_email(raw: bytes) -> Ticket:
    message = message_from_bytes(raw, policy=policy.default)
    assert isinstance(message, EmailMessage)

    message_id = message.get("Message-ID")
    _, sender = parseaddr(message.get("From", ""))
    body_part = message.get_body(preferencelist=("plain",))
    if not message_id or not sender or body_part is None:
        raise UnreadableEmail("email needs a Message-ID, a From address and a plain-text body")

    return Ticket(
        id=message_id.strip("<>"),
        channel="email",
        sender=sender,
        # One line: an encoded subject can hide a line break, and a reply with one can't be sent.
        subject=" ".join(message.get("Subject", "").split()),
        # shortcut: anything past this is cut, so one email can't run up a large bill. Raise it for long emails.
        body=body_part.get_content().strip()[:MAX_BODY],
    )


def send_email(ticket: Ticket, to: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = SUPPORT_ADDRESS
    message["To"] = to
    message["Subject"] = f"Re: {ticket.subject}"
    # The same ID every time, so a repeated send looks like a copy.
    name = ticket.id.replace("@", ".")
    message["Message-ID"] = f"<{name}.reply@fluxdesk.example>"
    message.set_content(body)
    with smtplib.SMTP(*SMTP_SERVER, timeout=10) as server:
        server.send_message(message)
