import smtplib
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr

from fluxdesk_support_agent.schemas import Ticket


SMTP_SERVER = ("127.0.0.1", 1025)  # Mailpit
SUPPORT_ADDRESS = "support@fluxdesk.example"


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
        subject=message.get("Subject", ""),
        body=body_part.get_content().strip(),
    )


def send_email(ticket: Ticket, to: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = SUPPORT_ADDRESS
    message["To"] = to
    message["Subject"] = f"Re: {ticket.subject}"
    # The same ID every time, so a second send after a crash can be recognised as a copy.
    message["Message-ID"] = f"<{ticket.id.replace('@', '.')}.reply@fluxdesk.example>"
    message.set_content(body)
    with smtplib.SMTP(*SMTP_SERVER, timeout=10) as server:
        server.send_message(message)
