import pytest

from fluxdesk_support_agent.cli import ask_report, run
from fluxdesk_support_agent.schemas import Ticket

TICKET = Ticket(id="T", channel="email", sender="a@b.example", subject="Hi", body="Hello?")


class Graph:
    def __init__(self, *typed: str) -> None:
        self.typed = typed

    def stream(self, *args, **kwargs):
        yield from (("custom", text) for text in self.typed)
        yield "updates", {"write_draft": {"draft": "Final reply"}}


@pytest.mark.parametrize("typed", [(), ("Bad draft", "Final reply"), ("Final", " reply")])
def test_the_reviewer_always_sees_the_reply_that_would_be_sent(typed, capsys) -> None:
    run(Graph(*typed), None, TICKET)
    assert capsys.readouterr().out.rstrip().endswith("Final reply")


def test_a_reply_typed_out_in_full_is_not_shown_twice(capsys) -> None:
    run(Graph("Final", " reply"), None, TICKET)
    assert capsys.readouterr().out.count("Final reply") == 1


@pytest.mark.parametrize(("typed", "text"), [("yes", "Export fails"), ("no", "")])
def test_only_a_yes_posts_the_report(monkeypatch, typed, text) -> None:
    answers = iter(["", "send", typed])
    monkeypatch.setattr("builtins.input", lambda question: next(answers))
    assert ask_report("Export fails").text == text


def test_a_report_can_wait(monkeypatch) -> None:
    monkeypatch.setattr("builtins.input", lambda question: "later")
    assert ask_report("Export fails") is None
