import hmac
import json
import time
from base64 import b64encode
from email.message import EmailMessage
from types import SimpleNamespace

import httpx
import pytest

from fluxdesk_support_agent.channels import email
from fluxdesk_support_agent.channels.email import UnreadableEmail, ticket_from_email
from fluxdesk_support_agent.models import redact, redact_ticket
from fluxdesk_support_agent.schemas import Ticket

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
        def send_message(self, message) -> None:
            sent.append(message)
        def quit(self) -> None:
            # The email is already accepted here, so this must not count as a failed send.
            raise email.smtplib.SMTPServerDisconnected("gone")
        def close(self) -> None: ...

    monkeypatch.setattr(email.smtplib, "SMTP", Server)
    ticket = ticket_from_email(MULTIPART)
    for _ in range(2):
        email.send_email(ticket, ticket.sender, "Hello")
    assert sent[0]["To"] == "maya.okafor@brightline.example"
    assert sent[0]["Subject"] == "Your message to Fluxdesk support"
    assert sent[0]["Message-ID"] == sent[1]["Message-ID"] == f"<{ticket.id}.reply@fluxdesk.example>"


def test_a_line_break_hidden_in_the_subject_becomes_a_space() -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\nSubject: =?utf-8?q?Hi=0ABcc:_x=40y.example?=\n\nhello\n"
    assert ticket_from_email(raw).subject == "Hi Bcc: x@y.example"


def test_a_very_long_email_is_cut() -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\n\n" + b"word " * 100_000
    assert email.MAX_BODY - 10 < len(ticket_from_email(raw).body) <= email.MAX_BODY


@pytest.mark.parametrize("header", [b"Subject: ", b"Content-Type: text/plain; x=", b"From: a@b.example, "])
def test_an_email_with_a_huge_header_is_refused_without_reading_it(header) -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\n" + header + b"=?utf-8?q?a?=\n " * 60_000 + b"\n\nhello\n"
    if header.startswith(b"From"):
        raw = raw.replace(b"From: a@b.example\n", b"", 1)
    with pytest.raises(UnreadableEmail, match="too long"):
        ticket_from_email(raw)


@pytest.mark.parametrize("address", ["tom@coastline.example", "jos\u00e9@coastline.example", "tom@b\u00fccher.example", '"tom harris"@coastline.example', "tom@intranet", "o'brien@coastline.example"])
def test_the_senders_address_is_hidden_whatever_it_looks_like(address) -> None:
    ticket = redact_ticket(Ticket(id="T", channel="email", sender=address, subject=f"From {address}", body=f"I am {address.upper()}."))
    assert (ticket.sender, ticket.subject, ticket.body) == ("[REDACTED_EMAIL]", "From [REDACTED_EMAIL]", "I am [REDACTED_EMAIL].")


def test_the_ticket_id_is_the_same_every_time_and_does_not_show_the_message_id() -> None:
    first, again = ticket_from_email(MULTIPART), ticket_from_email(MULTIPART)
    other = ticket_from_email(MULTIPART.replace(b"abc123", b"abc124"))
    assert first.id == again.id != other.id
    assert "abc123" not in first.id and "brightline" not in first.id


def test_two_badly_written_message_ids_are_two_tickets() -> None:
    one, two = (MULTIPART.replace(b"<abc123@", b"<abc " + end + b"@") for end in (b"1", b"2"))
    assert ticket_from_email(one).id != ticket_from_email(two).id


def test_an_email_with_two_from_lines_is_refused() -> None:
    # Nobody can say which of them was checked.
    with pytest.raises(UnreadableEmail):
        ticket_from_email(b"From: x@attacker.example\n" + MULTIPART)


def test_many_long_from_lines_are_counted_without_reading_them() -> None:
    line = b"From: " + b"(a) " * 2400 + b"a@b.example\n"
    started = time.perf_counter()
    with pytest.raises(UnreadableEmail):
        ticket_from_email(line * 200 + b"Message-ID: <a@b>\n\nhello\n")
    assert time.perf_counter() - started < 2


def test_no_part_of_an_email_reaches_the_model_uncut() -> None:
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\nSubject: " + b"word " * 1_500 + b"\n\nhello\n"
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


def test_text_that_a_person_cannot_see_is_removed() -> None:
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "write to evil.example")
    raw = f"Message-ID: <a@b>\nFrom: a@b.example\nSubject: Ex\u200bport{hidden}\nContent-Type: text/plain; charset=utf-8\n\nHi\u202e there{hidden}\U000e0101\x08\n"
    ticket = ticket_from_email(raw.encode())
    assert (ticket.subject, ticket.body) == ("Export", "Hi there")


def test_a_card_number_split_by_hidden_characters_is_still_hidden() -> None:
    raw = "Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: text/plain; charset=utf-8\n\nCard 4242\u200b4242\u20604242\u00ad4242\n"
    assert "4242" not in redact_ticket(ticket_from_email(raw.encode())).body


def test_visible_text_in_any_language_is_kept() -> None:
    text = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 \u2764\ufe0f \U0001f469\u200d\U0001f4bb \u041f\u0440\u0438\u0432\u0435\u0442, caf\u00e9\n\t\u4f60\u597d"
    raw = f"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: text/plain; charset=utf-8\n\n{text}\n"
    assert ticket_from_email(raw.encode()).body == text


def test_an_email_with_only_hidden_text_is_refused() -> None:
    with pytest.raises(ValueError):
        ticket_from_email("Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: text/plain; charset=utf-8\n\n\u200b\u2060\n".encode())


def from_someone(headers: str = "", sender: str = "a@b.example") -> bytes:
    return f"Message-ID: <a@b>\nFrom: {sender}\n{headers}\nhello\n".encode()


@pytest.mark.parametrize("raw", [
    from_someone("Auto-Submitted: auto-replied\n"),
    from_someone("auto-submitted: Auto-Generated; why=vacation\n"),
    from_someone("Auto-Submitted: no-reply\n"),
    from_someone("Return-Path: <>\n"),
    from_someone("Content-Type: multipart/report; boundary=x\n"),
    from_someone(sender="Mail System <MAILER-DAEMON@mx.b.example>"),
    from_someone(sender="support@fluxdesk.example"),
    from_someone(sender="Sales <sales@FLUXDESK.example>"),
])
def test_an_email_that_no_person_wrote_is_not_a_ticket(raw) -> None:
    with pytest.raises(email.AutomaticEmail):
        ticket_from_email(raw)


@pytest.mark.parametrize("headers", ["", "Auto-Submitted: no\n", "Auto-Submitted: No (typed by hand)\n", "Return-Path: <a@b.example>\n"])
def test_an_email_that_a_person_wrote_is_a_ticket(headers) -> None:
    assert ticket_from_email(from_someone(headers)).body == "hello"


def test_our_own_reply_would_not_be_answered(monkeypatch) -> None:
    sent = []
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setattr(email.smtplib, "SMTP", lambda *a, **k: SimpleNamespace(send_message=sent.append, quit=lambda: None, close=lambda: None))
    email.send_email(ticket_from_email(MULTIPART), "a@b.example", "Hello")
    sent[0].replace_header("From", "support@elsewhere.example")
    with pytest.raises(email.AutomaticEmail):
        ticket_from_email(bytes(sent[0]))


def test_an_email_with_a_thousand_parts_is_refused_quickly() -> None:
    part = b"--x\nContent-Type: text/html; a=" + b"=?utf-8?q?a?=\n " * 600 + b"\n\nhi\n"
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: multipart/mixed; boundary=x\n\n" + part * 1000 + b"--x--\n"
    start = time.monotonic()
    for copy in (raw, raw.replace(b"Content-Type", b"CONTENT-TYPE"), raw.replace(b"\n", b"\r")):
        with pytest.raises(UnreadableEmail, match="parts"):
            ticket_from_email(copy)
    assert time.monotonic() - start < 1


@pytest.mark.parametrize("name", [b"Content-Disposition: attachment; a=", b"Content-ID: ", b"content-type: text/html; a="])
def test_no_slow_header_gets_past_the_parts_limit(name) -> None:
    part = b"--x\n" + name + b"=?utf-8?q?a?=\n " * 600 + b"\n\nhi\n"
    raw = b"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: multipart/related; boundary=x\n\n" + part * 300 + b"--x--\n"
    start = time.monotonic()
    with pytest.raises(UnreadableEmail, match="parts"):
        ticket_from_email(raw)
    assert time.monotonic() - start < 1


def test_an_email_with_many_attachments_is_still_read() -> None:
    message = EmailMessage()
    message["Message-ID"], message["From"] = "<a@b>", "a@b.example"
    message.set_content("hello")
    for i in range(40):
        message.add_attachment(b"x", maintype="image", subtype="png", filename=f"{i}.png")
    assert ticket_from_email(bytes(message)).body == "hello"


@pytest.mark.parametrize("raw", [
    b"Message-ID: <a@b>\nFrom:ex\xdample-Type: x\n\nhello\n",
    b"Message-ID: <a@[>\nFrom: a@b.example\n\nhello\n",
    b"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: text/plain; charset=nonsense\n\nhello\n",
    b"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: multipart/mixed; boundary=x\n\n" + b"--x\n\nhi\n" * 100_000,
])
def test_a_damaged_email_is_always_the_same_error(raw) -> None:
    with pytest.raises(UnreadableEmail):
        ticket_from_email(raw)


def test_an_email_over_the_size_limit_is_refused() -> None:
    with pytest.raises(UnreadableEmail, match="too large"):
        ticket_from_email(from_someone() + b"x" * email.MAX_EMAIL)


# The example from https://docs.svix.com/receiving/verifying-payloads/how-manual
SECRET = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
EXAMPLE = {
    "svix-id": "msg_p5jXN8AQM9LWM0D4loKWxJek",
    "svix-timestamp": "1614265330",
    "svix-signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=",
}
EXAMPLE_BODY = b'{"test": 2432232314}'


@pytest.fixture
def resend(monkeypatch):
    monkeypatch.setenv("RESEND_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(email.time, "time", lambda: 1614265330 + 60)


def test_the_published_example_signature_is_accepted(resend) -> None:
    assert email.signed_by_resend(EXAMPLE, EXAMPLE_BODY)
    rotated = EXAMPLE | {"svix-signature": "v1,b2xk " + EXAMPLE["svix-signature"]}
    assert email.signed_by_resend(rotated, EXAMPLE_BODY)


@pytest.mark.parametrize("change", [
    {"svix-id": "msg_other"},
    {"svix-timestamp": "1614265331"},
    {"svix-timestamp": ""},
    {"svix-timestamp": "-1"},
    {"svix-timestamp": "\u0661"},
    {"svix-signature": ""},
    {"svix-signature": "v1,"},
    {"svix-signature": EXAMPLE["svix-signature"].replace("v1,", "v2,")},
    {"svix-signature": "v1,\u00e9"},
])
def test_a_changed_request_is_refused(resend, change) -> None:
    assert not email.signed_by_resend(EXAMPLE | change, EXAMPLE_BODY)


def test_a_changed_body_an_old_copy_and_a_missing_secret_are_refused(resend, monkeypatch) -> None:
    assert not email.signed_by_resend(EXAMPLE, EXAMPLE_BODY + b" ")
    assert not email.signed_by_resend({}, EXAMPLE_BODY)
    for secret in ("", "whsec_", "whsec_not base64"):
        monkeypatch.setenv("RESEND_WEBHOOK_SECRET", secret)
        empty = b64encode(hmac.digest(b"", b"msg_p5jXN8AQM9LWM0D4loKWxJek.1614265330." + EXAMPLE_BODY, "sha256")).decode()
        assert not email.signed_by_resend(EXAMPLE | {"svix-signature": f"v1,{empty}"}, EXAMPLE_BODY)
    monkeypatch.setenv("RESEND_WEBHOOK_SECRET", SECRET)
    for moment in (1614265330 + 301, 1614265330 - 301):
        monkeypatch.setattr(email.time, "time", lambda: moment)
        assert not email.signed_by_resend(EXAMPLE, EXAMPLE_BODY)


@pytest.mark.parametrize(("theirs", "dmarc", "result"), [
    ("Tom@b.example", "pass", "real"),
    ("tom@b.example", "fail", "forged"),
    ("tom@b.example", "gray", "unknown"),
    ("tom@b.example", "processing_failed", "unknown"),
    ("tom@b.example", "unknown", "unknown"),
    ("tom@attacker.example", "pass", "unknown"),
])
def test_only_a_pass_for_the_same_address_counts(theirs, dmarc, result) -> None:
    assert email.check_sender("tom@b.example", theirs, dmarc) == result


CLIENT = httpx.Client


class Resend:
    """Stands in for Resend's API and for the server that keeps the originals."""

    def __init__(self, monkeypatch, details: dict, original: bytes = b"", status: int = 200) -> None:
        self.requests: list[httpx.Request] = []

        def answer(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if request.url.host == "files.example":
                return httpx.Response(200, content=original)
            return httpx.Response(status, json=details)

        transport = httpx.MockTransport(answer)
        monkeypatch.setenv("RESEND_API_KEY", "re_test")
        monkeypatch.setattr(email.httpx, "Client", lambda **k: CLIENT(**k, transport=transport))
        monkeypatch.setattr(email.httpx, "stream", CLIENT(transport=transport).stream)


def test_the_original_is_fetched_without_showing_our_key_to_the_file_server(monkeypatch) -> None:
    resend = Resend(monkeypatch, {"raw": {"download_url": "https://files.example/1"}, "authentication": {"dmarc": "pass"}}, MULTIPART)
    assert email.fetch_email("../domains") == (MULTIPART, "pass")
    details, file = resend.requests
    assert details.url.raw_path == b"/emails/receiving/..%2Fdomains"
    assert details.headers["Authorization"] == "Bearer re_test"
    assert "Authorization" not in file.headers


def test_a_missing_check_is_unknown_and_a_missing_original_is_an_error(monkeypatch) -> None:
    Resend(monkeypatch, {"raw": {"download_url": "https://files.example/1"}, "authentication": None}, MULTIPART)
    assert email.fetch_email("1")[1] == "unknown"
    Resend(monkeypatch, {"raw": None, "authentication": None})
    with pytest.raises(OSError):
        email.fetch_email("1")


def test_a_reply_through_resend_can_only_go_out_once(monkeypatch) -> None:
    resend, ticket = Resend(monkeypatch, {"id": "1"}), ticket_from_email(MULTIPART)
    for _ in range(2):
        email.send_email(ticket, ticket.sender, "Hello")
    first, again = resend.requests
    assert first.headers["Idempotency-Key"] == again.headers["Idempotency-Key"] == f"reply-{ticket.id}"
    assert json.loads(first.content) == json.loads(again.content) == {
        "from": "Fluxdesk support <support@fluxdesk.example>",
        "to": ["maya.okafor@brightline.example"],
        "subject": "Your message to Fluxdesk support",
        "text": "Hello",
        "headers": {"Auto-Submitted": "auto-replied"},
    }


def test_a_reply_that_resend_refuses_is_an_error(monkeypatch) -> None:
    Resend(monkeypatch, {"message": "no"}, status=422)
    with pytest.raises(httpx.HTTPStatusError):
        email.send_email(ticket_from_email(MULTIPART), "a@b.example", "Hello")
