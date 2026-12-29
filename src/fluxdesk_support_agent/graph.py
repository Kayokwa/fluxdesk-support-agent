from dataclasses import dataclass
from typing import Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy, interrupt
from pydantic import BaseModel

from fluxdesk_support_agent.agent import (
    CITATION,
    draft_reply,
    unknown_citations,
    without_citations,
)
from fluxdesk_support_agent.channels.email import send_email
from fluxdesk_support_agent.classify import classify
from fluxdesk_support_agent.github import file_issue
from fluxdesk_support_agent.schemas import Classification, Ticket


class SupportState(TypedDict, total=False):
    ticket: Ticket
    classification: Classification
    issue: int
    draft: str


@dataclass(frozen=True)
class Customer:
    # Passed in on every run, never saved in a checkpoint.
    email: str


class Review(BaseModel):
    approved: bool
    reply: str


def classify_ticket(
    state: SupportState,
) -> Command[Literal["file_bug", "write_draft"]]:
    result = classify(state["ticket"])
    return Command(
        update={"classification": result},
        goto="file_bug"
        if result.goes_to_github
        else "write_draft",
    )


def file_bug(state: SupportState) -> Command[Literal["write_draft"]]:
    number = file_issue(state["ticket"])
    return Command(update={"issue": number}, goto="write_draft")


def write_draft(
    state: SupportState,
) -> Command[Literal["human_review", "send_reply"]]:
    draft = draft_reply(
        state["ticket"],
        issue=state.get("issue"),
        on_token=get_stream_writer(),
    )
    review = needs_review(state["classification"], draft)
    return Command(
        update={"draft": draft},
        goto="human_review" if review else "send_reply",
    )


def needs_review(result: Classification, draft: str) -> bool:
    if result.must_escalate:
        return True
    if "teammate" in draft.lower():
        return True
    if not CITATION.search(draft):
        return True
    return bool(unknown_citations(draft))


def human_review(
    state: SupportState,
) -> Command[Literal["send_reply", "__end__"]]:
    review = interrupt(
        {"ticket": state["ticket"].body, "draft": state["draft"]},
        response_schema=Review,
    )
    if not review.approved:
        return Command(goto=END)
    return Command(
        update={"draft": review.reply}, goto="send_reply"
    )


def send_reply(
    state: SupportState, runtime: Runtime[Customer]
) -> None:
    reply = without_citations(state["draft"])
    try:
        send_email(state["ticket"], runtime.context.email, reply)
    except Exception as error:
        # Errors are saved and traced, and this one's text can
        # hold the customer's address: keep only its type.
        error.args = ()
        raise error from None


def build_graph(
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph:
    graph = StateGraph(SupportState, Customer)
    graph.add_node("classify", classify_ticket)
    graph.add_node(
        "file_bug", file_bug, retry_policy=RetryPolicy()
    )
    graph.add_node("write_draft", write_draft)
    graph.add_node("human_review", human_review)
    graph.add_node("send_reply", send_reply)
    graph.add_edge(START, "classify")
    graph.add_edge("send_reply", END)
    return graph.compile(checkpointer=checkpointer)
