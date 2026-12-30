import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from fluxdesk_support_agent.agent import CITATION, unknown_citations, unknown_sites
from fluxdesk_support_agent.classify import TEST_SET, ticket_from_case
from fluxdesk_support_agent.graph import Customer, Report, Review, build_graph
from fluxdesk_support_agent.knowledge import DATABASE_URL
from fluxdesk_support_agent.models import redact_ticket
from fluxdesk_support_agent.schemas import Ticket

CHECKPOINT_DB = DATABASE_URL.replace("+psycopg", "")  # the same database, without SQLAlchemy's driver name


def handle(graph: CompiledStateGraph, ticket: Ticket) -> None:
    config = {"configurable": {"thread_id": ticket.id}}
    saved = graph.get_state(config)
    if not saved.values:
        run(graph, {"ticket": redact_ticket(ticket)}, ticket)
    elif saved.interrupts:
        print("still waiting for a person")
        if "draft" in saved.interrupts[0].value:
            print(f"\n{saved.values['draft']}\n")
    elif saved.next:
        print(f"carrying on from {saved.next[0]}")
        run(graph, None, ticket)
    else:
        print("already finished; add --restart to run it again")

    while waiting := graph.get_state(config).interrupts:
        question = waiting[0].value
        answer = ask(question["draft"]) if "draft" in question else ask_report(question["report"])
        if answer is None:
            print("saved; run the same command to answer later")
            return
        run(graph, Command(resume=answer.model_dump()), ticket)


def run(graph: CompiledStateGraph, work: dict | Command | None, ticket: Ticket) -> None:
    typed = ""
    for mode, data in graph.stream(
        work,
        {"configurable": {"thread_id": ticket.id}},
        context=Customer(email=ticket.sender),
        stream_mode=["updates", "custom"],
        durability="sync",
    ):
        if mode == "custom":
            typed += data
            print(data, end="", flush=True)
        else:
            report(data, typed)


def report(step: dict, typed: str) -> None:
    match step:
        case {"classify": {"classification": c}}:
            print(f"classify: {c.category}, {c.urgency}")
        case {"file_bug": {"issue": number}}:
            print(f"file_bug: issue #{number}")
        case {"write_draft": {"draft": draft}}:
            # After a crash or a rewrite, what was typed out isn't what would be sent.
            print("\n" if typed == draft else f"\n\nthe reply is now:\n\n{draft}\n")
        case {"human_review": None}:
            print("human_review: rejected, nothing sent")
        case {"human_review": _}:
            print("human_review: approved")
        case {"send_reply": _}:
            print("send_reply: sent")
        case {"check_report": None}:
            print("check_report: nothing posted")
        case {"check_report": _}:
            print("check_report: approved")
        case {"__interrupt__": _}:
            print("PAUSED for a person.")


def ask(draft: str) -> Review | None:
    if not CITATION.search(draft):
        print("!! no citations")
    if bad := unknown_citations(draft):
        print(f"!! citations that match no doc section: {bad}")
    if new := unknown_sites(draft):
        print(f"!! sites that aren't in our docs: {new}")
    while True:
        answer = input("Send it? yes / edit / no / later: ").strip().lower()
        if answer in ("yes", "y"):
            return Review(approved=True, reply=draft)
        if answer in ("no", "n"):
            return Review(approved=False, reply="")
        if answer in ("later", "l"):
            return None
        if answer in ("edit", "e"):
            draft = edit(draft)
            print(f"\n--- your version ---\n{draft}\n")


def ask_report(report: str) -> Report | None:
    print(f"\n--- public bug report ---\n{report}\n")
    while True:
        answer = input("Post it on GitHub, where anyone can read it? yes / edit / no / later: ").strip().lower()
        if answer in ("yes", "y"):
            return Report(text=report)
        if answer in ("no", "n"):
            return Report(text="")
        if answer in ("later", "l"):
            return None
        if answer in ("edit", "e"):
            report = edit(report)
            print(f"\n--- your version ---\n{report}\n")


def edit(draft: str) -> str:
    editor = shlex.split(os.environ.get("EDITOR", "nano"))
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "reply.txt"
        file.write_text(draft)
        subprocess.run([*editor, str(file)], check=True)
        return file.read_text().strip()


def main() -> None:
    wanted = [a for a in sys.argv[1:] if a != "--restart"] or ["T01", "T31"]
    cases = {c["id"]: c for c in map(json.loads, TEST_SET.read_text().splitlines())}
    if unknown := [i for i in wanted if i not in cases]:
        sys.exit(f"no such ticket: {', '.join(unknown)}")
    with PostgresSaver.from_conn_string(CHECKPOINT_DB) as saver:
        saver.setup()
        graph = build_graph(saver)
        for ticket in (ticket_from_case(cases[i]) for i in wanted):
            print(f"\n=== {ticket.id}: {ticket.subject}")
            if "--restart" in sys.argv:
                saver.delete_thread(ticket.id)
            try:
                handle(graph, ticket)
            except (httpx.HTTPError, OSError) as error:
                sys.exit(f"stopped: {error}\nNothing is lost: run the same command to carry on.")


if __name__ == "__main__":
    main()
