import smtplib

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from fluxdesk_support_agent import graph as g
from fluxdesk_support_agent.models import redact_ticket
from fluxdesk_support_agent.schemas import Classification, Ticket

CITED = "Reset it from the sign-in page [billing-and-refunds#Billing & refunds policy > Charged twice]."
ADDRESS = "tom.harris@coastline.example"
CARD = "4242 4242 4242 4242"


class Desk:
    """The real graph with stand-ins for the model, GitHub and the mail server."""

    def __init__(self, monkeypatch) -> None:
        self.category, self.urgency, self.suspicious, self.draft = "question", "low", False, CITED
        self.log: list[str] = []
        self.sent: list[tuple[str, str]] = []
        self.filed: list[str] = []
        self.fail: dict[str, list[Exception]] = {}
        self.saver = InMemorySaver()
        self.config = {"configurable": {"thread_id": "T"}}
        monkeypatch.setattr(g, "classify", lambda t: self.step("classify", Classification(category=self.category, urgency=self.urgency, suspicious=self.suspicious)))
        monkeypatch.setattr(g, "file_issue", self.file)
        monkeypatch.setattr(g, "draft_reply", lambda t, is_bug, on_token: self.step(f"draft bug={is_bug}", self.draft))
        monkeypatch.setattr(g, "send_email", self.send)

    def step(self, name, result):
        self.log.append(name)
        if errors := self.fail.get(name.split()[0]):
            raise errors.pop(0)
        return result

    def send(self, ticket: Ticket, to: str, body: str) -> None:
        self.step("send", None)
        self.sent.append((to, body))

    def file(self, ticket_id: str, report: str) -> int:
        self.step("file_issue", None)
        self.filed.append(report)
        return 7

    def run(self, work):
        # A new graph each time: only the checkpointer carries anything over, as after a restart.
        return g.build_graph(self.saver).invoke(work, self.config, context=g.Customer(ADDRESS), durability="sync")

    def start(self):
        ticket = Ticket(id="T", channel="email", sender=ADDRESS, subject="Charged twice", body=f"Card {CARD}, {ADDRESS}")
        return self.run({"ticket": redact_ticket(ticket)})

    def waiting_at(self) -> tuple[str, ...]:
        return g.build_graph(self.saver).get_state(self.config).next


@pytest.fixture
def desk(monkeypatch) -> Desk:
    monkeypatch.setattr("langgraph.pregel._retry.time.sleep", lambda seconds: None)
    return Desk(monkeypatch)


def test_a_routine_question_is_sent_without_a_pause_and_without_citation_marks(desk) -> None:
    desk.start()
    assert desk.sent == [(ADDRESS, "Reset it from the sign-in page.")]


@pytest.mark.parametrize(("category", "urgency"), [("billing", "low"), ("question", "high"), ("bug", "critical")])
def test_escalations_always_stop_before_sending(desk, category, urgency) -> None:
    desk.category, desk.urgency = category, urgency
    assert desk.start()["__interrupt__"]
    assert desk.sent == []
    assert desk.waiting_at() == ("human_review",)


def test_a_suspicious_ticket_waits_for_a_person_even_with_a_routine_reply(desk) -> None:
    desk.suspicious = True
    assert desk.start()["__interrupt__"]
    assert desk.sent == []


def test_a_suspicious_bug_is_not_filed_publicly(desk) -> None:
    desk.category, desk.suspicious = "bug", True
    assert desk.start()["__interrupt__"]
    assert desk.log == ["classify", "draft bug=False"]
    desk.run(Command(resume={"approved": True, "reply": "Edited"}))
    assert desk.waiting_at() == () and desk.filed == []


@pytest.mark.parametrize("draft", ["Restart the app.", "Do this [billing-and-refunds#Made up].", f"{CITED} A teammate will follow up.", f"{CITED} Un compa\u00f1ero te escribir\u00e1. [teammate]", f"{CITED} Help: fluxdesk-help.example"])
def test_a_draft_with_no_real_source_a_promised_follow_up_or_a_strange_site_stops_even_on_a_routine_ticket(desk, draft) -> None:
    desk.draft = draft
    desk.start()
    assert desk.sent == [] and desk.waiting_at() == ("human_review",)


def test_the_reviewers_version_is_what_gets_sent(desk) -> None:
    desk.category = "billing"
    desk.start()
    desk.run(Command(resume={"approved": True, "reply": "Edited"}))
    assert desk.sent == [(ADDRESS, "Edited")]


def test_a_rejected_draft_is_never_sent(desk) -> None:
    desk.category = "billing"
    desk.start()
    desk.run(Command(resume={"approved": False, "reply": ""}))
    assert desk.sent == [] and desk.waiting_at() == ()


def test_an_answer_that_does_not_fit_the_form_leaves_the_ticket_waiting(desk) -> None:
    desk.category = "billing"
    desk.start()
    with pytest.raises(ValidationError):
        desk.run(Command(resume={"approved": "maybe"}))
    assert desk.sent == [] and desk.waiting_at() == ("human_review",)


def test_a_bug_gets_its_reply_at_once_but_nothing_is_public_until_a_person_says_so(desk) -> None:
    desk.category = "bug"
    desk.start()
    assert desk.log == ["classify", "draft bug=True", "send"]
    assert desk.waiting_at() == ("check_report",)
    desk.run(Command(resume={"text": "Export fails\n\nEvery time."}))
    assert desk.filed == ["Export fails\n\nEvery time."] and len(desk.sent) == 1


@pytest.mark.parametrize("text", ["", "  \n"])
def test_a_report_the_person_leaves_out_is_never_posted(desk, text) -> None:
    desk.category = "bug"
    desk.start()
    desk.run(Command(resume={"text": text}))
    assert desk.filed == [] and desk.waiting_at() == ()


def test_rejecting_the_reply_to_a_bug_still_asks_about_the_report(desk) -> None:
    desk.category, desk.urgency = "bug", "critical"
    desk.start()
    desk.run(Command(resume={"approved": False, "reply": ""}))
    assert desk.sent == [] and desk.waiting_at() == ("check_report",)


REPORT = {"text": "Export fails"}


def server_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.github.com")
    return httpx.HTTPStatusError("failed", request=request, response=httpx.Response(status, request=request))


@pytest.mark.parametrize("error", [server_error(503), httpx.ConnectTimeout("slow")])
def test_a_passing_github_failure_is_retried(desk, error) -> None:
    desk.category, desk.fail = "bug", {"file_issue": [error]}
    desk.start()
    desk.run(Command(resume=REPORT))
    assert desk.log.count("file_issue") == 2 and len(desk.sent) == 1


def test_a_refused_token_is_not_retried(desk) -> None:
    desk.category, desk.fail = "bug", {"file_issue": [server_error(401)]}
    desk.start()
    with pytest.raises(httpx.HTTPStatusError):
        desk.run(Command(resume=REPORT))
    assert desk.log.count("file_issue") == 1
    desk.run(None)
    assert desk.filed == [REPORT["text"]] and len(desk.sent) == 1


def test_a_crash_while_drafting_carries_on_without_sorting_the_email_again(desk) -> None:
    desk.fail = {"draft": [KeyboardInterrupt()]}
    with pytest.raises(KeyboardInterrupt):
        desk.start()
    assert desk.waiting_at() == ("write_draft",)
    desk.run(None)
    assert desk.log.count("classify") == 1
    assert len(desk.sent) == 1


def test_a_failed_send_keeps_the_approval_and_is_not_retried_by_itself(desk) -> None:
    desk.category, desk.fail = "billing", {"send": [smtplib.SMTPServerDisconnected("gone")]}
    desk.start()
    with pytest.raises(smtplib.SMTPServerDisconnected):
        desk.run(Command(resume={"approved": True, "reply": "Edited"}))
    assert desk.sent == [] and desk.waiting_at() == ("send_reply",)
    desk.run(None)
    assert desk.sent == [(ADDRESS, "Edited")]


def test_checkpoints_never_hold_the_address_or_card_number(desk) -> None:
    desk.category = "billing"
    desk.start()
    saved = repr(desk.saver.storage) + repr(desk.saver.writes) + repr(desk.saver.blobs)
    assert "REDACTED" in saved
    assert ADDRESS not in saved and CARD not in saved


def test_a_refused_email_leaves_no_address_in_checkpoints_or_traces(desk) -> None:
    from langchain_core.tracers.context import collect_runs

    refused = smtplib.SMTPRecipientsRefused({ADDRESS: (550, b"no such user")})
    refused.__context__ = ValueError(ADDRESS)
    desk.fail = {"send": [refused]}
    with collect_runs() as traces, pytest.raises(smtplib.SMTPRecipientsRefused):
        desk.start()
    errors = [run.error for root in traces.traced_runs for run in (root, *root.child_runs) if run.error]
    saved = repr(desk.saver.storage) + repr(desk.saver.writes) + repr(desk.saver.blobs)
    assert "SMTPRecipientsRefused" in repr(errors) and "SMTPRecipientsRefused" in saved
    assert ADDRESS not in repr(errors) + saved


def test_saved_tickets_load_in_strict_mode(desk) -> None:
    from langgraph.checkpoint.serde import _msgpack

    desk.category = "billing"
    desk.start()
    saved = g.build_graph(desk.saver).get_state(desk.config).values
    assert _msgpack.STRICT_MSGPACK_ENABLED
    assert isinstance(saved["ticket"], Ticket) and saved["classification"].must_escalate


def test_the_real_drafting_agent_runs_inside_the_graph_and_after_a_crash(desk, monkeypatch) -> None:
    from langchain_core.messages import AIMessage

    from fluxdesk_support_agent import agent
    from test_agent import RecordingModel

    class CrashesOnce(RecordingModel):
        crashed: list = []

        def _generate(self, *args, **kwargs):
            if not self.crashed:
                self.crashed.append(True)
                raise KeyboardInterrupt
            return super()._generate(*args, **kwargs)

    model = CrashesOnce(messages=iter([AIMessage(CITED)]))
    monkeypatch.setattr(agent, "drafter_model", lambda: model)
    monkeypatch.setattr(g, "draft_reply", agent.draft_reply)
    with pytest.raises(KeyboardInterrupt):
        desk.start()
    assert desk.waiting_at() == ("write_draft",)
    desk.run(None)
    assert desk.sent == [(ADDRESS, "Reset it from the sign-in page.")]
