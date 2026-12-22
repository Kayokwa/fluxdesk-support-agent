from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr

from fluxdesk_support_agent.schemas import Ticket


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
