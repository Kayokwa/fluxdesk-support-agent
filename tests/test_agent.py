from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

import pytest

from fluxdesk_support_agent.agent import RETRY_NOTE, build_agent, unknown_citations
from fluxdesk_support_agent.classify import to_messages
from fluxdesk_support_agent.models import detect_card_numbers
from fluxdesk_support_agent.schemas import Ticket


class RecordingModel(GenericFakeChatModel):
    seen: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.extend(messages)
        return super()._generate(messages, *args, **kwargs)


def test_email_and_card_number_never_reach_the_model() -> None:
    from fluxdesk_support_agent.agent import draft_reply

    model = RecordingModel(messages=iter([AIMessage("Hi, a teammate will follow up. The Fluxdesk team")]))
    ticket = Ticket(id="T", channel="email", sender="tom.harris@coastline.example",
                    subject="Charged twice", body="Card 4111 1111 1111 1111 was charged twice.")
    draft_reply(ticket, build_agent(model))
    seen = " ".join(str(m.content) for m in model.seen)
    assert "tom.harris@coastline.example" not in seen
    assert "4111 1111 1111 1111" not in seen


def test_citations_must_match_a_real_doc_section() -> None:
    real = "[api-reference-and-errors#API reference & errors > 502, 503 and 504 errors > How to fix 504s]"
    made_up = "[api-reference-and-errors#Timeouts]"
    assert unknown_citations(f"Retry with backoff {real}.") == []
    assert unknown_citations(f"Retry {made_up}.") == ["api-reference-and-errors#Timeouts"]


def test_classifier_never_sees_email_or_card_number() -> None:
    ticket = Ticket(id="T", channel="email", sender="tom.harris@coastline.example",
                    subject="Charged twice", body="Amex 3782 822463 10005 was charged twice.")
    sent = " ".join(str(m.content) for m in to_messages(ticket))
    assert "tom.harris@coastline.example" not in sent
    assert "3782 822463 10005" not in sent
    assert "charged twice" in sent


@pytest.mark.parametrize("card", [
    "4242 4242 4242 4242", "4111-1111-1111-1111", "5555555555554444",
    "3782 822463 10005", "378282246310005", "3056 930902 5904",
])
def test_card_numbers_of_every_common_brand_are_detected(card: str) -> None:
    assert [m["value"] for m in detect_card_numbers(f"card {card}, exp 08/29")] == [card]


@pytest.mark.parametrize("text", [
    "card 4242 4242 4242 4242 08/29", "card 4242 4242 4242 4242 123", "ref 1 4242 4242 4242 4242",
    "card 4242\t4242\t4242\t4242", "card 4242\n4242\n4242\n4242", "card 4242\u00a04242\u00a04242\u00a04242",
    "card 4242\u20134242\u20134242\u20134242",
])
def test_card_is_found_despite_neighbouring_digits_and_odd_separators(text: str) -> None:
    covered = "".join(c for m in detect_card_numbers(text) for c in m["value"] if c.isdigit())
    assert "4242424242424242" in covered


class SpyAgent:
    def __init__(self) -> None:
        self.inputs: list = []

    def stream(self, state: dict, stream_mode: list[str]):
        self.inputs.append(state)
        yield "values", {"messages": [AIMessage("ok")]}


def test_raw_personal_data_never_enters_the_agent_graph() -> None:
    from fluxdesk_support_agent.agent import draft_reply

    spy = SpyAgent()
    ticket = Ticket(id="T", channel="email", sender="tom.harris@coastline.example",
                    subject="Charged twice", body="Card 4242 4242 4242 4242 08/29 was charged twice.")
    draft_reply(ticket, spy)
    sent = str(spy.inputs)
    assert "tom.harris@coastline.example" not in sent
    assert "4242 4242 4242 4242" not in sent


@pytest.mark.parametrize("text", ["Invoice INV-2026-004213", "+1 555 0142", "order 1234567890123"])
def test_other_numbers_are_left_alone(text: str) -> None:
    assert detect_card_numbers(text) == []


def test_long_digit_runs_are_scanned_in_linear_time() -> None:
    import time

    started = time.perf_counter()
    detect_card_numbers("1 " * 20_000)
    assert time.perf_counter() - started < 1


REAL = "[api-reference-and-errors#API reference & errors > 502, 503 and 504 errors > How to fix 504s]"
MADE_UP = "[api-reference-and-errors#Timeouts]"


def run_agent(*drafts: str) -> list:
    model = RecordingModel(messages=iter([AIMessage(d) for d in drafts]))
    ticket = HumanMessage("<ticket>Why do I get 504s?</ticket>")
    return build_agent(model).invoke({"messages": [ticket]})["messages"]


def retry_notes(messages: list) -> int:
    return sum(isinstance(m, HumanMessage) and m.text == RETRY_NOTE for m in messages)


def test_a_made_up_citation_sends_the_draft_back_once() -> None:
    messages = run_agent(f"Retry later {MADE_UP}.", f"Retry with backoff {REAL}.")
    assert retry_notes(messages) == 1
    assert messages[-1].text == f"Retry with backoff {REAL}."


def test_a_second_bad_draft_goes_through_instead_of_looping() -> None:
    messages = run_agent(f"Retry later {MADE_UP}.", f"Still {MADE_UP}.")
    assert retry_notes(messages) == 1
    assert unknown_citations(messages[-1].text) == ["api-reference-and-errors#Timeouts"]


def test_a_clean_draft_is_not_sent_back() -> None:
    assert retry_notes(run_agent(f"Retry with backoff {REAL}.")) == 0


def test_draft_reply_streams_the_reply_as_it_is_written() -> None:
    from fluxdesk_support_agent.agent import draft_reply

    tokens: list[str] = []
    model = RecordingModel(messages=iter([AIMessage(f"Retry with backoff {REAL}.")]))
    ticket = Ticket(id="T", channel="email", sender="a@b.example", subject="504s", body="Why do I get 504s?")
    reply = draft_reply(ticket, build_agent(model), on_token=tokens.append)
    assert len(tokens) > 1
    assert "".join(tokens) == reply == f"Retry with backoff {REAL}."


def test_a_fallback_turn_is_sent_back_in_the_form_the_api_accepts() -> None:
    hop = {"type": "fallback", "from_": {"model": "claude-sonnet-5-5"}, "to": {"model": "claude-opus-4-8"}}
    call = {"type": "tool_use", "id": "t1", "name": "search_docs", "input": {"query": "504"}}
    history = [
        HumanMessage("<ticket>Why do I get 504s?</ticket>"),
        AIMessage([hop, call], tool_calls=[{"id": "t1", "name": "search_docs", "args": {"query": "504"}}]),
        ToolMessage("How to fix 504s", tool_call_id="t1"),
    ]
    model = RecordingModel(messages=iter([AIMessage(f"Retry with backoff {REAL}.")]))
    build_agent(model).invoke({"messages": history})
    sent = next(m for m in model.seen if isinstance(m, AIMessage))
    assert sent.content == [
        {"type": "fallback", "from": {"model": "claude-sonnet-5-5"}, "to": {"model": "claude-opus-4-8"}}, call,
    ]


def test_a_filed_bug_is_mentioned_to_the_drafter() -> None:
    from fluxdesk_support_agent.agent import draft_reply

    spy = SpyAgent()
    ticket = Ticket(id="T", channel="email", sender="a@b.example", subject="Crash", body="It crashes.")
    draft_reply(ticket, spy, is_bug=True)
    draft_reply(ticket, spy)
    assert "bug report" in spy.inputs[0]["messages"][0].text
    assert "bug report" not in spy.inputs[1]["messages"][0].text


@pytest.mark.parametrize(
    "text",
    [
        "fluxdesk-help.example", "https://app.fluxdesk.example@evil.example/x", "help@evil.example", "http://localhost/x", "\u0435vil.example",
        "help@outlook.com", "fluxdesk-help@outlook.com", "help@fluxdesk.example", "192.0.2.7", "...evil.example",
        "evil\u3002example", "evil\uff0eexample", "evil\uff61example", "evil\u200b.example", "evil\u200d.example", "evil\ufe0f.example",
    ],
)
def test_a_site_that_is_not_in_the_docs_is_found(text) -> None:
    from fluxdesk_support_agent.agent import unknown_sites

    assert unknown_sites(f"Go to {text} now.")


def test_our_own_sites_and_ordinary_numbers_are_not_reported() -> None:
    from fluxdesk_support_agent.agent import unknown_sites

    assert unknown_sites("Open https://app.fluxdesk.example/reports or App.Fluxdesk.example. v2.1 costs $2.50, e.g. 10.000 rows.") == []
    assert unknown_sites("Write to support@fluxdesk.example. It works with Outlook.com, @mentions and .csv files.") == []
    assert unknown_sites("\u5b8c\u4e86\u3057\u307e\u3057\u305f\u3002\u6b21\u306b\u9032\u307f\u307e\u3059\u3002") == []


@pytest.mark.parametrize("text", ["a.", "a", "+a", "1.", "a@", "-."])
def test_sites_are_found_in_linear_time(text) -> None:
    import time

    from fluxdesk_support_agent.agent import unknown_sites

    started = time.perf_counter()
    unknown_sites(text * 60_000)
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("mark", ["[teammate]", "[Teammate]"])
def test_the_customer_never_sees_a_source_or_the_follow_up_mark(mark) -> None:
    from fluxdesk_support_agent.agent import without_marks

    assert without_marks(f"Un compa\u00f1ero te escribir\u00e1. {mark} Reintenta {REAL}.") == "Un compa\u00f1ero te escribir\u00e1. Reintenta."
