from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from fluxdesk_support_agent.agent import build_agent, unknown_citations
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
