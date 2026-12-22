from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

import pytest

from fluxdesk_support_agent.agent import build_agent, unknown_citations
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

    def invoke(self, state: dict) -> dict:
        self.inputs.append(state)
        return {"messages": [AIMessage("ok")]}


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
