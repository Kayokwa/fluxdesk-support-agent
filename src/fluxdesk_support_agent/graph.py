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
    unknown_sites,
    without_marks,
)
from fluxdesk_support_agent.channels.email import send_email
from fluxdesk_support_agent.classify import classify
from fluxdesk_support_agent.github import file_issue
from fluxdesk_support_agent.schemas import Classification, Ticket


class SupportState(TypedDict, total=False):
    ticket: Ticket
    classification: Classification
    draft: str
    report: str
    issue: int


@dataclass(frozen=True)
class Customer:
    # Passed in on every run, never saved in a checkpoint.
    email: str
    verified: bool = True  # we know that they sent it


class Review(BaseModel):
    approved: bool
    reply: str


class Report(BaseModel):
    text: str  # what goes public; empty posts nothing


def classify_ticket(state: SupportState) -> SupportState:
    return {"classification": classify(state["ticket"])}


def write_draft(
    state: SupportState, runtime: Runtime[Customer]
) -> Command[Literal["human_review", "send_reply"]]:
    draft = draft_reply(
        state["ticket"],
        is_bug=state["classification"].goes_to_github,
        on_token=get_stream_writer(),
    )
    review = not runtime.context.verified or needs_review(
        state["classification"], draft
    )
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
    return bool(unknown_citations(draft) or unknown_sites(draft))


def human_review(
    state: SupportState,
) -> Command[Literal["send_reply", "check_report", "__end__"]]:
    review = interrupt(
        {"ticket": state["ticket"].body, "draft": state["draft"]},
        response_schema=Review,
    )
    if not review.approved:
        return Command(goto=after_reply(state))
    return Command(
        update={"draft": review.reply}, goto="send_reply"
    )


def send_reply(
    state: SupportState, runtime: Runtime[Customer]
) -> Command[Literal["check_report", "__end__"]]:
    reply = without_marks(state["draft"])
    try:
        send_email(state["ticket"], runtime.context.email, reply)
    except Exception as error:
        # Errors are saved and traced, and this one's text can
        # hold the customer's address: keep only its type.
        error.args = ()
        raise error from None
    return Command(goto=after_reply(state))


def after_reply(state: SupportState) -> str:
    is_bug = state["classification"].goes_to_github
    return "check_report" if is_bug else END


def check_report(
    state: SupportState,
) -> Command[Literal["file_bug", "__end__"]]:
    # Issues are public, so a person decides what goes in them.
    ticket = state["ticket"]
    answer = interrupt(
        {"report": f"{ticket.subject}\n\n{ticket.body}"},
        response_schema=Report,
    )
    if not answer.text.strip():
        return Command(goto=END)
    return Command(
        update={"report": answer.text}, goto="file_bug"
    )


def file_bug(state: SupportState) -> SupportState:
    number = file_issue(state["ticket"].id, state["report"])
    return {"issue": number}


def build_graph(
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph:
    graph = StateGraph(SupportState, Customer)
    graph.add_node("classify", classify_ticket)
    graph.add_node("write_draft", write_draft)
    graph.add_node("human_review", human_review)
    graph.add_node("send_reply", send_reply)
    graph.add_node("check_report", check_report)
    graph.add_node(
        "file_bug", file_bug, retry_policy=RetryPolicy()
    )
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "write_draft")
    graph.add_edge("file_bug", END)
    return graph.compile(checkpointer=checkpointer)
