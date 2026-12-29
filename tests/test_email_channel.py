import pytest

from fluxdesk_support_agent.channels import email
from fluxdesk_support_agent.channels.email import UnreadableEmail, ticket_from_email
from fluxdesk_support_agent.models import redact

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
    assert ticket.sender == "maya.okafor@brightline.example"
    assert ticket.subject == "Password reset"
    assert ticket.body == "How do I reset my password?"


def test_email_without_message_id_is_rejected() -> None:
    raw = b"From: a@b.example\nSubject: hi\n\nhello\n"
    with pytest.raises(UnreadableEmail):
        ticket_from_email(raw)


def test_a_reply_goes_to_the_customer_with_the_same_id_every_time(monkeypatch) -> None:
    sent = []

    class Server:
        def __init__(self, *args, **kwargs) -> None: ...
        def __enter__(self):
            return self
        def __exit__(self, *args) -> None: ...
        def send_message(self, message) -> None:
            sent.append(message)

    monkeypatch.setattr(email.smtplib, "SMTP", Server)
    ticket = ticket_from_email(MULTIPART)
    for _ in range(2):
        email.send_email(ticket, ticket.sender, "Hello")
    assert sent[0]["To"] == "maya.okafor@brightline.example"
    assert sent[0]["Subject"] == "Re: Password reset"
    assert sent[0]["Message-ID"] == sent[1]["Message-ID"] == f"<{ticket.id}.reply@fluxdesk.example>"


def test_a_line_break_hidden_in_the_subject_does_not_stop_the_reply(monkeypatch) -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\nSubject: =?utf-8?q?Hi=0ABcc:_x=40y.example?=\n\nhello\n"
    assert ticket_from_email(raw).subject == "Hi Bcc: x@y.example"


def test_a_very_long_email_is_cut() -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\n\n" + b"word " * 100_000
    assert email.MAX_BODY - 10 < len(ticket_from_email(raw).body) <= email.MAX_BODY


def test_the_ticket_id_is_the_same_every_time_and_does_not_show_the_message_id() -> None:
    first, again = ticket_from_email(MULTIPART), ticket_from_email(MULTIPART)
    other = ticket_from_email(MULTIPART.replace(b"abc123", b"abc124"))
    assert first.id == again.id != other.id
    assert "abc123" not in first.id and "brightline" not in first.id


def test_no_part_of_an_email_reaches_the_model_uncut() -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\nSubject: " + b"word " * 10_000 + b"\n\nhello\n"
    assert email.MAX_SUBJECT - 10 < len(ticket_from_email(raw).subject) <= email.MAX_SUBJECT
    with pytest.raises(UnreadableEmail):
        ticket_from_email(b"Message-ID: <a@b>\nFrom: " + b"a" * 400 + b"@b.example\n\nhello\n")


@pytest.mark.parametrize("secret", ["4242 4242 4242 4242", "4242-4242-4242-4242", "4242\u00a04242\u20134242\n4242", "4242424242424242", "tom.harris@coastline.example"])
def test_cutting_through_a_card_or_address_never_leaves_a_piece_of_it(secret) -> None:
    text = f"Please help {secret} thanks for looking into this for me"
    for limit in range(12, len(text)):
        left = redact(email.shorten(text, limit))
        assert left.startswith("Please help"[: len(left)])
        assert "42" not in left and "tom" not in left and "coast" not in left
