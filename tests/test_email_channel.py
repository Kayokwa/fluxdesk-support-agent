import pytest

from fluxdesk_support_agent.channels.email import UnreadableEmail, ticket_from_email

MULTIPART = b"""\
Message-ID: <abc123@brightline.example>
From: Maya Okafor <maya.okafor@brightline.example>
To: support@fluxdesk.example
Subject: Password reset
MIME-Version: 1.0
Content-Type: multipart/alternative; boundary="b"

--b
Content-Type: text/plain; charset=utf-8

How do I reset my password?

--b
Content-Type: text/html; charset=utf-8

<p>How do I reset my password?</p>
--b--
"""


def test_multipart_email_becomes_ticket_from_plain_text_part() -> None:
    ticket = ticket_from_email(MULTIPART)
    assert ticket.id == "abc123@brightline.example"
    assert ticket.sender == "maya.okafor@brightline.example"
    assert ticket.subject == "Password reset"
    assert ticket.body == "How do I reset my password?"


def test_email_without_message_id_is_rejected() -> None:
    raw = b"From: a@b.example\nSubject: hi\n\nhello\n"
    with pytest.raises(UnreadableEmail):
        ticket_from_email(raw)
