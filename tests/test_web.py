import os
import smtplib
import threading
import time
from email.message import EmailMessage

import psycopg
import pytest
from fastapi.testclient import TestClient

from fluxdesk_support_agent import graph as g
from fluxdesk_support_agent import web
from fluxdesk_support_agent.channels.email import ticket_from_email
from fluxdesk_support_agent.cli import CHECKPOINT_DB
from fluxdesk_support_agent.schemas import Classification

PASSWORD = "a-long-test-password"
LOGIN = ("reviewer", PASSWORD)
ADDRESS = "tom.harris@coastline.example"
CARD = "4242 4242 4242 4242"
CITED = "Reset it from the sign-in page [billing-and-refunds#Billing & refunds policy > Charged twice]."
TEST_DB = CHECKPOINT_DB.rsplit("/", 1)[0] + "/fluxdesk_test"


def email(message_id: str = "<m1@coastline.example>", body: str = f"Card {CARD}, {ADDRESS}", subject: str = "Charged twice") -> bytes:
    message = EmailMessage()
    message["Message-ID"], message["From"], message["Subject"] = message_id, f"Tom <{ADDRESS}>", subject
    message.set_content(body)
    return bytes(message)


TICKET_ID = ticket_from_email(email()).id


class Office:
    """The real app, graph and Postgres, with stand-ins for the model and the mail server."""

    def __init__(self, monkeypatch) -> None:
        self.category, self.drafts, self.sent = "billing", 0, []
        self.drafting, self.may_finish = threading.Event(), threading.Event()
        self.may_finish.set()
        self.draft_errors: list[BaseException] = []
        self.send_errors: list[Exception] = []
        monkeypatch.setattr(g, "classify", lambda t: Classification(category=self.category, urgency="low", suspicious=False))
        monkeypatch.setattr(g, "draft_reply", self.draft)
        monkeypatch.setattr(g, "send_email", self.send)
        self.filed: list[str] = []
        self.file_errors: list[Exception] = []
        monkeypatch.setattr(g, "file_issue", self.file)

    def draft(self, ticket, is_bug, on_token) -> str:
        self.drafts += 1
        self.drafting.set()
        assert self.may_finish.wait(10)
        if self.draft_errors:
            raise self.draft_errors.pop(0)
        return CITED

    def file(self, ticket_id, report) -> int:
        if self.file_errors:
            raise self.file_errors.pop(0)
        self.filed.append(report)
        return 7

    def send(self, ticket, to, body) -> None:
        if self.send_errors:
            raise self.send_errors.pop(0)
        self.sent.append((to, body))


@pytest.fixture
def office(monkeypatch) -> Office:
    try:
        with psycopg.connect(CHECKPOINT_DB, autocommit=True, connect_timeout=3) as db:
            db.execute("DROP DATABASE IF EXISTS fluxdesk_test WITH (FORCE)")
            db.execute("CREATE DATABASE fluxdesk_test")
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("needs the database: docker compose up -d --wait")
    monkeypatch.setattr(web, "CHECKPOINT_DB", TEST_DB)
    monkeypatch.setenv("REVIEW_PASSWORD", PASSWORD)
    return Office(monkeypatch)


@pytest.fixture
def client(office):
    with TestClient(web.app) as client:
        client.auth = LOGIN
        yield client


def until(check) -> None:
    for _ in range(200):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("it never happened")


def deliver_and_wait(client, raw: bytes = email()) -> None:
    assert client.post("/emails", content=raw).status_code == 202
    until(lambda: "Send reply" in client.get("/").text)


def answer(client, action="send", reply="Edited", ticket_id=TICKET_ID, **kwargs):
    return client.post("/review", data={"ticket_id": ticket_id, "action": action, "reply": reply}, follow_redirects=False, **kwargs)


def customers() -> list:
    with psycopg.connect(TEST_DB) as db:
        return [c for (c,) in db.execute("SELECT customer FROM tickets").fetchall()]


@pytest.mark.parametrize(("method", "path"), [("GET", "/"), ("POST", "/emails"), ("POST", "/review"), ("POST", "/report"), ("POST", "/retry")])
def test_nothing_opens_without_the_password(client, method, path) -> None:
    for auth in (None, ("reviewer", "wrong"), ("reviewer", "")):
        client.auth = auth
        assert client.request(method, path).status_code == 401


def test_a_stranger_is_refused_before_their_email_is_read(client) -> None:
    client.auth = None
    read, answers = [], []

    # The test client reads the whole upload itself, so ask the app directly.
    async def receive():
        read.append(1)
        return {"type": "http.request", "body": b"x", "more_body": False}

    async def send(message) -> None:
        answers.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "https",
        "path": "/emails", "raw_path": b"/emails", "root_path": "", "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"content-type", b"message/rfc822")],
    }
    client.portal.call(web.app, scope, receive, send)
    assert answers[0]["status"] == 401 and read == []


def test_the_api_description_is_not_public(client) -> None:
    assert [client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


@pytest.mark.parametrize("password", ["", "short"])
def test_the_app_does_not_start_with_a_weak_password(office, monkeypatch, password) -> None:
    monkeypatch.setenv("REVIEW_PASSWORD", password)
    with pytest.raises(RuntimeError, match="REVIEW_PASSWORD"), TestClient(web.app):
        pass


def test_another_site_cannot_press_send_for_a_logged_in_reviewer(client, office) -> None:
    deliver_and_wait(client)
    for site in ("cross-site", "same-site", "none"):
        assert answer(client, headers={"Sec-Fetch-Site": site}).status_code == 403
    assert office.sent == []
    assert answer(client, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 303


def test_an_older_browser_is_judged_by_its_origin(client, office) -> None:
    deliver_and_wait(client)
    for origin in ("https://evil.example", "null"):
        assert answer(client, headers={"Origin": origin}).status_code == 403
    assert office.sent == []
    assert answer(client, headers={"Origin": "http://testserver"}).status_code == 303


def test_an_email_waits_for_a_person_and_their_version_is_sent(client, office) -> None:
    deliver_and_wait(client)
    assert office.sent == []
    assert answer(client, reply="Line one\r\nLine two").status_code == 303
    assert office.sent == [(ADDRESS, "Line one\nLine two")]
    assert "Nothing is waiting" in client.get("/").text


def test_a_routine_reply_is_sent_with_nobody_logged_in(client, office) -> None:
    office.category = "question"
    client.post("/emails", content=email())
    until(lambda: office.sent == [(ADDRESS, "Reset it from the sign-in page.")])


def test_a_rejected_reply_is_never_sent(client, office) -> None:
    deliver_and_wait(client)
    assert answer(client, "reject", reply="").status_code == 303
    assert office.sent == [] and customers() == [None]


def test_an_empty_reply_is_refused_and_the_ticket_keeps_waiting(client, office) -> None:
    deliver_and_wait(client)
    assert answer(client, reply="  \r\n ").status_code == 400
    assert office.sent == [] and "Send reply" in client.get("/").text


def test_two_people_answering_at_once_send_one_reply(client, office) -> None:
    deliver_and_wait(client)
    statuses = []
    people = [threading.Thread(target=lambda n=n: statuses.append(answer(client, reply=f"Person {n}").status_code)) for n in range(5)]
    [p.start() for p in people]
    [p.join() for p in people]
    assert sorted(statuses) == [303, 409, 409, 409, 409]
    assert len(office.sent) == 1


def report_waiting(client, office) -> None:
    office.category = "bug"
    client.post("/emails", content=email())
    until(lambda: "Post on GitHub" in client.get("/").text)


def post_report(client, action="post", text="Export fails"):
    return client.post("/report", data={"ticket_id": TICKET_ID, "action": action, "text": text}, follow_redirects=False)


def test_a_bug_is_answered_at_once_and_a_person_edits_what_goes_public(client, office) -> None:
    report_waiting(client, office)
    assert len(office.sent) == 1 and office.filed == []
    assert post_report(client, text=" ").status_code == 400
    assert post_report(client, text="Export fails\r\n\r\nEvery time").status_code == 303
    assert office.filed == ["Export fails\n\nEvery time"] and customers() == [None]


def test_a_report_can_be_left_out(client, office) -> None:
    report_waiting(client, office)
    assert post_report(client, "skip").status_code == 303
    assert office.filed == [] and "Nothing is waiting" in client.get("/").text


def test_a_late_send_never_posts_the_report(client, office) -> None:
    report_waiting(client, office)
    assert answer(client, reply="Private: call 555 0142").status_code == 409
    assert answer(client, "reject", reply="").status_code == 409
    assert office.filed == [] and "Post on GitHub" in client.get("/").text


def test_a_report_click_never_sends_a_waiting_reply(client, office) -> None:
    deliver_and_wait(client)
    assert post_report(client).status_code == 409
    assert office.sent == [] and office.filed == []


def test_a_report_github_refuses_is_kept_for_another_try(client, office) -> None:
    import httpx

    report_waiting(client, office)
    office.file_errors = [httpx.HTTPStatusError("no", request=httpx.Request("POST", "https://api.github.com"), response=httpx.Response(401))]
    assert post_report(client, text="Approved").status_code == 303
    assert "Try again" in client.get("/").text
    client.post("/retry", data={"ticket_id": TICKET_ID})
    until(lambda: office.filed == ["Approved"])
    assert len(office.sent) == 1


def test_the_same_email_twice_is_one_ticket_even_after_it_is_answered(client, office) -> None:
    deliver_and_wait(client)
    client.post("/emails", content=email())
    answer(client)
    client.post("/emails", content=email())
    assert "Nothing is waiting" in client.get("/").text
    assert office.drafts == 1 and len(office.sent) == 1


def test_a_failed_send_keeps_the_approved_reply_for_another_try(client, office) -> None:
    deliver_and_wait(client)
    office.send_errors = [smtplib.SMTPServerDisconnected("gone")]
    assert answer(client, reply="Approved").status_code == 303
    assert "Try again" in client.get("/").text
    assert answer(client, reply="Something else").status_code == 409
    client.post("/retry", data={"ticket_id": TICKET_ID})
    until(lambda: office.sent == [(ADDRESS, "Approved")])


def test_the_log_names_the_error_but_never_the_customer(client, office, caplog) -> None:
    deliver_and_wait(client)
    office.send_errors = [smtplib.SMTPRecipientsRefused({ADDRESS: (550, b"no such user")})]
    answer(client)
    assert "SMTPRecipientsRefused" in caplog.text and "in send" in caplog.text
    assert ADDRESS not in caplog.text


def test_a_failed_draft_is_shown_and_can_be_tried_again(client, office) -> None:
    office.draft_errors = [RuntimeError("overloaded")]
    client.post("/emails", content=email())
    until(lambda: "Try again" in client.get("/").text and office.drafts == 1)
    client.post("/retry", data={"ticket_id": TICKET_ID})
    until(lambda: "Send reply" in client.get("/").text)


def test_retrying_while_it_is_being_drafted_does_not_draft_twice(client, office) -> None:
    office.may_finish.clear()
    client.post("/emails", content=email())
    assert office.drafting.wait(5)
    assert "Working on it" in client.get("/").text
    client.post("/retry", data={"ticket_id": TICKET_ID})
    office.may_finish.set()
    until(lambda: "Send reply" in client.get("/").text)
    time.sleep(0.2)
    assert office.drafts == 1


def test_a_restart_carries_on_with_unfinished_tickets(office) -> None:
    office.draft_errors = [RuntimeError("the server stopped here")]
    with TestClient(web.app) as client:
        client.auth = LOGIN
        client.post("/emails", content=email())
        until(lambda: office.drafts == 1 and "Try again" in client.get("/").text)
    with TestClient(web.app) as client:
        client.auth = LOGIN
        until(lambda: "Send reply" in client.get("/").text)
    assert office.drafts == 2


def test_a_restart_never_sends_a_reply_that_may_have_gone_out(office) -> None:
    with TestClient(web.app) as client:
        client.auth = LOGIN
        deliver_and_wait(client)
        office.send_errors = [smtplib.SMTPServerDisconnected("gone")]
        answer(client, reply="Approved")
    with TestClient(web.app) as client:
        client.auth = LOGIN
        time.sleep(0.3)
        assert office.sent == [] and "may already have gone out" in client.get("/").text
        client.post("/retry", data={"ticket_id": TICKET_ID})
        until(lambda: office.sent == [(ADDRESS, "Approved")])


def test_the_address_is_forgotten_once_answered_and_the_card_is_never_saved(client, office) -> None:
    deliver_and_wait(client)
    assert customers() == [ADDRESS]
    with psycopg.connect(TEST_DB) as db:
        saved = repr(db.execute("SELECT ticket FROM tickets").fetchall())
    assert "REDACTED" in saved and CARD not in saved and ADDRESS not in saved
    answer(client)
    assert customers() == [None]


@pytest.mark.parametrize(
    "raw",
    [b"", b"not an email", email(body=""), email(body="a\0b"),
     b"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: text/plain; charset=nope\n\nhi",
     b"Message-ID: <a@b>\nFrom: " + b"(" * 2000 + b"a@b.example\n\nhi"],
)
def test_an_email_we_cannot_read_is_refused(client, office, raw) -> None:
    assert client.post("/emails", content=raw).status_code in (400, 422)
    assert office.drafts == 0


def test_an_email_cannot_put_html_on_the_page(client, office) -> None:
    deliver_and_wait(client, email(subject="<script>alert(1)</script>", body="</textarea><img src=x onerror=alert(1)>"))
    page = client.get("/").text
    assert "<script>" not in page and "<img" not in page
