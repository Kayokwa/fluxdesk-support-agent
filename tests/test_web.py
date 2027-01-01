import hmac
import json
import os
import re
import smtplib
import threading
import time
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from hashlib import sha256

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from fluxdesk_support_agent import graph as g
from fluxdesk_support_agent import web
from fluxdesk_support_agent.channels.email import ticket_from_email
from fluxdesk_support_agent.cli import CHECKPOINT_DB
from fluxdesk_support_agent.schemas import Classification
from fluxdesk_support_agent.web import DAILY_LIMIT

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


@pytest.mark.parametrize(("method", "path"), [("GET", "/"), ("POST", "/emails"), ("POST", "/review"), ("POST", "/report"), ("POST", "/retry"), ("POST", "/seen"), ("POST", "/failed-seen")])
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


SECRET = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"


class Inbox:
    """Delivers email the way Resend does: a signed request, then the original on demand."""

    def __init__(self, client, monkeypatch) -> None:
        self.client, self.raw, self.dmarc = client, email(), "pass"
        self.errors: list[Exception] = []
        monkeypatch.setenv("RESEND_WEBHOOK_SECRET", SECRET)
        monkeypatch.setattr(web, "fetch_email", self.fetch)

    def fetch(self, email_id) -> tuple[bytes, str]:
        if self.errors:
            raise self.errors.pop(0)
        return self.raw, self.dmarc

    def deliver(self, raw: bytes | None = None, dmarc: str = "pass", sender: str = ADDRESS, kind: str = "email.received", secret: str = SECRET, email_id: str = "e-1") -> int:
        self.raw, self.dmarc = raw or email(), dmarc
        body = json.dumps({"type": kind, "data": {"email_id": email_id, "from": sender}}).encode()
        now = str(int(time.time()))
        right = hmac.digest(b64decode(secret.removeprefix("whsec_")), f"m1.{now}.".encode() + body, "sha256")
        headers = {"svix-id": "m1", "svix-timestamp": now, "svix-signature": "v1," + b64encode(right).decode()}
        return self.client.post("/inbound", content=body, headers=headers, auth=None).status_code


@pytest.fixture
def inbox(client, monkeypatch) -> Inbox:
    client.auth = None  # Resend doesn't have the reviewers' password
    return Inbox(client, monkeypatch)


def rows(what: str) -> list:
    with psycopg.connect(TEST_DB) as db:
        return db.execute(f"SELECT {what} FROM tickets ORDER BY received").fetchall()


def page(client) -> str:
    return client.get("/", auth=LOGIN).text


def test_a_checked_email_from_resend_is_answered_without_a_person(office, inbox) -> None:
    office.category = "question"
    assert inbox.deliver() == 202
    until(lambda: office.sent)
    assert office.sent == [(ADDRESS, "Reset it from the sign-in page.")]


def test_inbound_opens_only_with_resends_signature(office, client, inbox) -> None:
    assert inbox.deliver(secret="whsec_" + b64encode(b"another secret").decode()) == 401
    for auth in (None, LOGIN):
        assert client.post("/inbound", content=b"{}", auth=auth).status_code == 401
    assert client.post("/inbound", content=b"x" * (web.MAX_NOTICE + 1)).status_code == 413
    for path in ("/inbound/", "/Inbound", "/inbound/../", "//inbound"):
        assert client.post(path, content=b"{}", follow_redirects=False).status_code in (401, 404)
    assert rows("id") == [] and not office.drafts


@pytest.mark.parametrize("host", ["x/inbound?", "x/inbound#", "x/inbound"])
@pytest.mark.parametrize(("method", "path"), [("GET", "/"), ("POST", "/emails"), ("POST", "/review"), ("POST", "/seen")])
def test_a_made_up_host_does_not_skip_the_password(client, method, path, host) -> None:
    client.auth = None
    assert client.request(method, path, headers={"Host": host}).status_code == 401


def test_an_email_we_cannot_trace_to_its_sender_waits_for_a_person(office, client, inbox) -> None:
    office.category = "question"
    for i, (dmarc, sender) in enumerate([("gray", ADDRESS), ("unknown", ADDRESS), ("pass", "someone@attacker.example")]):
        assert inbox.deliver(email(f"<u{i}@coastline.example>"), dmarc, sender) == 202
    until(lambda: page(client).count("Send reply") == 3)
    assert page(client).count("We couldn't check who sent this") == 3
    assert not office.sent


def test_an_unchecked_sender_is_remembered_after_a_restart(office, client, inbox) -> None:
    office.category, office.draft_errors = "question", [RuntimeError("stopped")]
    inbox.deliver(dmarc="gray")
    until(lambda: "Try again" in page(client))
    with TestClient(web.app) as again:
        until(lambda: "Send reply" in page(again))
    assert not office.sent


@pytest.mark.parametrize(("raw", "dmarc"), [
    (email(), "fail"),
    (b"Auto-Submitted: auto-replied\n" + email(), "pass"),
    (b"no message id", "pass"),
    (b"Message-ID: <a@[>\nFrom: a@b.example\n\nhi", "pass"),
    (b"Message-ID: <a@b>\nFrom: a@b.example\nContent-Type: text/plain; charset=nonsense\n\nhi", "pass"),
    (b"Message-ID: <a@b>\nFrom: a@b.example\n\nhi\x00there", "pass"),
])
def test_what_we_do_not_answer_is_accepted_so_resend_keeps_our_address_on(office, inbox, raw, dmarc) -> None:
    assert inbox.deliver(raw, dmarc) == 202
    time.sleep(0.1)
    assert rows("id") == [] and not office.drafts


def test_other_events_are_ignored(office, inbox) -> None:
    assert inbox.deliver(kind="email.delivered") == 202
    assert rows("id") == []


def test_resend_tries_again_when_we_could_not_fetch_the_email(office, client, inbox) -> None:
    inbox.errors = [httpx.ConnectTimeout("slow"), OSError("no original")]
    assert [inbox.deliver(), inbox.deliver(), inbox.deliver(), inbox.deliver()] == [502, 502, 202, 202]
    until(lambda: "Send reply" in page(client))
    assert office.drafts == 1 and len(rows("id")) == 1


def test_an_automatic_email_is_not_answered_when_posted_by_hand_either(office, client) -> None:
    assert client.post("/emails", content=b"Auto-Submitted: auto-replied\n" + email()).status_code == 202
    assert rows("id") == []


def send_many(inbox, count: int, start: int = 0) -> None:
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: inbox.client.post("/emails", content=email(f"<n{i}@coastline.example>"), auth=LOGIN).status_code, range(start, start + count)))
    assert set(codes) == {202}


def test_the_fifth_email_is_answered_and_the_sixth_only_gets_a_notice(office, client, inbox) -> None:
    send_many(inbox, 5)
    until(lambda: page(client).count("Send reply") == 5)
    assert "Over today's limit" not in page(client)

    send_many(inbox, 1, start=5)
    text = page(client)
    assert f"Over today's limit: {ADDRESS}" in text and "1 email from this sender got no answer, because we answer at most 5" in text
    assert text.count("Send reply") == 5 and office.drafts == 5


def test_one_sender_gets_a_few_answers_a_day_and_the_team_is_told_about_the_rest(office, client, inbox) -> None:
    send_many(inbox, DAILY_LIMIT + 3)
    until(lambda: page(client).count("Send reply") == DAILY_LIMIT)
    assert office.drafts == DAILY_LIMIT
    text = page(client)
    assert f"Over today's limit: {ADDRESS}" in text and "3 emails from this sender got no answer" in text
    assert [t for t, over in rows("ticket, over_limit") if over] == [{}] * 3

    other = email("<o@b.example>").replace(ADDRESS.encode(), b"ann@b.example")
    assert client.post("/emails", content=other, auth=LOGIN).status_code == 202
    until(lambda: office.drafts == DAILY_LIMIT + 1)


def test_forged_emails_do_not_use_up_the_real_senders_limit(office, client, inbox) -> None:
    for i in range(DAILY_LIMIT + 1):
        # Python reads the name as the address, and Resend doesn't.
        raw = email(f"<f{i}@attacker.example>").replace(f"Tom <{ADDRESS}>".encode(), f"{ADDRESS} <x@attacker.example>".encode())
        assert inbox.deliver(raw, sender="x@attacker.example") == 202
    assert [over for (over,) in rows("over_limit")] == [False] * DAILY_LIMIT + [True]
    assert inbox.deliver(email("<real@coastline.example>")) == 202
    assert rows("verified, over_limit")[-1] == (True, False)


def test_emails_that_arrive_together_cannot_all_be_the_last(office, client, inbox) -> None:
    with psycopg.connect(TEST_DB) as db:
        db.execute("CREATE FUNCTION slowly() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN PERFORM pg_sleep(0.05); RETURN NEW; END'")
        db.execute("CREATE TRIGGER slowly BEFORE INSERT ON tickets FOR EACH ROW EXECUTE FUNCTION slowly()")
    send_many(inbox, DAILY_LIMIT + 4)
    assert len([1 for (over,) in rows("over_limit") if over]) == 4


def test_the_notice_goes_away_only_for_the_emails_that_were_on_the_page(office, client, inbox) -> None:
    send_many(inbox, DAILY_LIMIT + 2)
    fields = dict(re.findall(r'name="(sender|newest)" value="([^"]+)"', page(client)))
    send_many(inbox, 1, start=50)
    assert client.post("/seen", data=fields, auth=LOGIN, follow_redirects=False).status_code == 303
    assert "1 email from this sender got no answer" in page(client)
    assert client.post("/seen", data=fields).status_code == 401
    assert len([c for c, over in rows("customer, over_limit") if over and c]) == 1
    # The ones that are waiting for a person stay.
    assert len([c for c, over in rows("customer, over_limit") if not over and c]) == DAILY_LIMIT


def test_an_email_over_the_limit_is_never_drafted_not_even_after_a_restart(office, client, inbox) -> None:
    send_many(inbox, DAILY_LIMIT + 1)
    until(lambda: page(client).count("Send reply") == DAILY_LIMIT)
    over = next(i for i, over in rows("id, over_limit") if over)
    assert web.work_on(over)
    with TestClient(web.app) as again:
        assert "1 email from this sender" in page(again)
    time.sleep(0.2)
    assert office.drafts == DAILY_LIMIT


def test_the_limit_counts_only_the_last_24_hours(office, client, inbox) -> None:
    send_many(inbox, DAILY_LIMIT)
    until(lambda: office.drafts == DAILY_LIMIT)
    with psycopg.connect(TEST_DB) as db:
        db.execute("UPDATE tickets SET received = received - interval '25 hours'")
    send_many(inbox, 1, start=50)
    until(lambda: office.drafts == DAILY_LIMIT + 1)


def claiming(address: str) -> bytes:
    return email().replace(f"Tom <{ADDRESS}>".encode(), address.encode())


def nothing_was_written(office) -> bool:
    time.sleep(0.1)
    return rows("id") == [] and not office.drafts and not office.sent


def test_the_team_is_told_about_an_email_that_failed_the_sender_check(office, client, inbox) -> None:
    office.category = "question"
    assert "failed the sender check" not in page(client)
    assert inbox.deliver(dmarc="fail") == 202
    text = page(client)
    assert "1 email failed the sender check" in text and f"Claims to be from {ADDRESS}" in text
    assert "Nothing is waiting" not in text and CARD not in text
    assert nothing_was_written(office)


def test_the_same_failed_email_twice_counts_once_even_after_done(office, client, inbox) -> None:
    for _ in range(2):
        assert inbox.deliver(dmarc="fail") == 202
    assert "1 email failed" in page(client)
    press_done(client)
    assert inbox.deliver(dmarc="fail") == 202
    assert "failed the sender check" not in page(client)
    assert nothing_was_written(office)


def test_a_flood_of_failed_emails_is_one_short_notice_and_uses_up_nobodys_limit(office, client, inbox) -> None:
    for i in range(web.MOST_SHOWN + 5):
        assert inbox.deliver(claiming(f"c{i}@coastline.example"), "fail", email_id=f"e-{i}") == 202
    for i in range(DAILY_LIMIT + 1):
        assert inbox.deliver(dmarc="fail", email_id=f"tom-{i}") == 202
    text = page(client)
    assert f"{web.MOST_SHOWN + DAILY_LIMIT + 6} emails failed the sender check" in text
    assert text.count("failed the sender check") == 1
    assert text.count("Claims to be from") == web.MOST_SHOWN and "and 6 more" in text
    assert nothing_was_written(office)

    inbox.deliver()
    until(lambda: office.drafts == 1)
    assert rows("over_limit") == [(False,)]


@pytest.mark.parametrize(("address", "shown"), [
    ("<script>x</script>@b.example", "&lt;script"),
    ("a\u202eb@b.example", "Claims to be from ab@b.example"),
    ("a" * 300 + "@b.example", "a" * 300 + "@b.example"),
])
def test_a_strange_claimed_address_is_shown_safely(office, client, inbox, address, shown) -> None:
    assert inbox.deliver(claiming(f'"{address}"' if "<" in address else address), "fail") == 202
    text = page(client)
    assert shown in text and "<script" not in text and "\u202e" not in text
    assert nothing_was_written(office)


def press_done(client, **fields) -> None:
    newest = re.search(r'action="/failed-seen">\s*<input type="hidden" name="newest" value="([^"]+)"', page(client))[1]
    assert client.post("/failed-seen", data={"newest": newest} | fields, auth=LOGIN, follow_redirects=False).status_code == 303


def test_done_hides_only_the_failed_emails_that_were_on_the_page_and_forgets_the_address(office, client, inbox) -> None:
    inbox.deliver(dmarc="fail")
    newest = re.search(r'name="newest" value="([^"]+)"', page(client))[1]
    inbox.deliver(claiming("ann@b.example"), "fail", email_id="e-2")
    press_done(client, newest=newest)
    text = page(client)
    assert "1 email failed" in text and "ann@b.example" in text and ADDRESS not in text
    with psycopg.connect(TEST_DB) as db:
        assert db.execute("SELECT claimed FROM failed_checks ORDER BY received").fetchall() == [(None,), ("ann@b.example",)]
    assert nothing_was_written(office)


def test_a_failed_email_is_forgotten_after_30_days(office, client, inbox) -> None:
    inbox.deliver(dmarc="fail")
    with psycopg.connect(TEST_DB) as db:
        db.execute("UPDATE failed_checks SET received = received - interval '31 days'")
    assert "failed the sender check" not in page(client)
    with psycopg.connect(TEST_DB) as db:
        assert db.execute("SELECT count(*) FROM failed_checks").fetchone() == (0,)


def test_the_sender_stays_only_as_a_keyed_hash(office, client) -> None:
    deliver_and_wait(client)
    answer(client)
    ((customer, sender),) = rows("customer, sender")
    assert customer is None and len(sender) == 64
    assert sender != sha256(ADDRESS.encode()).hexdigest()


def test_a_database_from_episode_5_gets_the_new_columns(office) -> None:
    with psycopg.connect(TEST_DB) as db:
        db.execute("CREATE TABLE tickets (id text PRIMARY KEY, customer text, ticket jsonb NOT NULL, received timestamptz NOT NULL DEFAULT now())")
        db.execute("INSERT INTO tickets VALUES ('old', %s, %s)", [ADDRESS, json.dumps({"id": "old", "channel": "email", "sender": "x", "subject": "s", "body": "b"})])
    with TestClient(web.app) as client:
        until(lambda: "Send reply" in page(client))
        assert "We couldn't check" not in page(client)


def test_a_refusal_by_resend_keeps_the_approval(office, client) -> None:
    deliver_and_wait(client)
    office.send_errors = [httpx.ReadTimeout("slow")]
    assert answer(client).status_code == 303
    assert "Try again" in client.get("/").text
    client.post("/retry", data={"ticket_id": TICKET_ID})
    until(lambda: office.sent == [(ADDRESS, "Edited")])
