import logging
import os
from collections.abc import Awaitable, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import compare_digest
from traceback import format_tb
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
import psycopg
from fastapi import Body, FastAPI, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from starlette.datastructures import Headers

from fluxdesk_support_agent.agent import CITATION, unknown_citations, unknown_sites
from fluxdesk_support_agent.channels.email import ticket_from_email
from fluxdesk_support_agent.cli import CHECKPOINT_DB
from fluxdesk_support_agent.graph import Customer, Report, Review, build_graph
from fluxdesk_support_agent.models import redact_ticket
from fluxdesk_support_agent.schemas import Ticket

log = logging.getLogger("uvicorn.error")
pages = Jinja2Templates(Path(__file__).parent / "templates")

# customer is the address to reply to, erased when the ticket is finished.
TABLE = """
CREATE TABLE IF NOT EXISTS tickets (
    id text PRIMARY KEY,
    customer text,
    ticket jsonb NOT NULL,
    received timestamptz NOT NULL DEFAULT now()
)"""


def login(request: Request, user: HTTPBasicCredentials) -> None:
    password = os.environ["REVIEW_PASSWORD"]
    if not compare_digest(user.password.encode(), password.encode()):
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
    # Browsers resend the password by themselves, so another site
    # could press Send for a reviewer who is logged in.
    if request.method == "POST" and not from_our_page(request.headers):
        raise HTTPException(403)


def from_our_page(headers: Headers) -> bool:
    if site := headers.get("sec-fetch-site"):
        return site == "same-origin"
    # Older browsers only send Origin, and curl sends neither.
    origin = headers.get("origin")
    return origin is None or urlsplit(origin).netloc == headers.get("host")


@asynccontextmanager
async def running(app: FastAPI) -> Iterator[None]:
    if len(os.environ.get("REVIEW_PASSWORD", "")) < 16:
        raise RuntimeError("set REVIEW_PASSWORD in .env, 16 characters or more")
    with (
        ConnectionPool(
            CHECKPOINT_DB,
            kwargs={"autocommit": True, "row_factory": dict_row},
            check=ConnectionPool.check_connection,
        ) as pool,
        psycopg.connect(CHECKPOINT_DB) as db,
    ):
        saver = PostgresSaver(pool)
        saver.setup()
        db.execute(TABLE)
        unfinished = db.execute("SELECT id FROM tickets WHERE customer IS NOT NULL").fetchall()
        db.commit()
        app.state.graph = build_graph(saver)
        # At most four drafts at once.
        app.state.workers = ThreadPoolExecutor(4)
        for (ticket_id,) in unfinished:
            config = {"configurable": {"thread_id": ticket_id}}
            # It may have gone out already, so a person decides.
            if app.state.graph.get_state(config).next != ("send_reply",):
                app.state.workers.submit(in_background, ticket_id)
        yield
        app.state.workers.shutdown(wait=False, cancel_futures=True)


app = FastAPI(
    lifespan=running,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


# Before anything is read: a stranger's 10 MB never reaches memory.
@app.middleware("http")
async def login_first(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    try:
        login(request, await HTTPBasic()(request))
    except HTTPException as refused:
        return await http_exception_handler(request, refused)
    return await call_next(request)


@app.post("/emails", status_code=202)
def receive(raw: Annotated[bytes, Body(media_type="message/rfc822")]) -> None:
    try:
        ticket = ticket_from_email(raw)
        with psycopg.connect(CHECKPOINT_DB) as db:
            new = db.execute(
                "INSERT INTO tickets (id, customer, ticket) "
                "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                [
                    ticket.id,
                    ticket.sender,
                    Jsonb(redact_ticket(ticket).model_dump()),
                ],
            )
    except (ValueError, LookupError, RecursionError, psycopg.DataError) as error:
        raise HTTPException(400, "unreadable email") from error
    # The same email can be delivered twice.
    if new.rowcount:
        app.state.workers.submit(in_background, ticket.id)


def work_on(ticket_id: str, answer: Review | Report | None = None) -> bool:
    """False if a person's answer came too late to be used."""
    config = {"configurable": {"thread_id": ticket_id}}
    graph = app.state.graph
    with psycopg.connect(CHECKPOINT_DB) as db:
        # One at a time: anyone else waits here until we finish.
        row = db.execute(
            "SELECT customer, ticket FROM tickets WHERE id = %s "
            "AND customer IS NOT NULL FOR UPDATE",
            [ticket_id],
        ).fetchone()
        if row is None:
            return answer is None
        customer, ticket = row
        saved = graph.get_state(config)
        if bool(saved.interrupts) != bool(answer):
            return answer is None
        if answer:
            # A late "Send" must never count as "Post".
            step = "human_review" if isinstance(answer, Review) else "check_report"
            if saved.next != (step,):
                return False
            work = Command(resume=answer.model_dump())
        elif saved.values:
            work = None  # carry on from the last checkpoint
        else:
            work = {"ticket": Ticket(**ticket)}
        if saved.next or not saved.values:
            graph.invoke(
                work,
                config,
                context=Customer(email=customer),
                durability="sync",
            )
        if not graph.get_state(config).next:
            db.execute(
                "UPDATE tickets SET customer = NULL WHERE id = %s",
                [ticket_id],
            )
    return True


def log_failure(ticket_id: str, error: Exception) -> None:
    # Without the message: a refused email's error names the customer.
    where = "".join(format_tb(error.__traceback__))
    log.error("%r stopped: %s\n%s", ticket_id, type(error).__name__, where)


def in_background(ticket_id: str) -> None:
    try:
        work_on(ticket_id)
    except Exception as error:
        # The ticket keeps its last checkpoint, and the page offers to try again.
        log_failure(ticket_id, error)


# Rows that are locked are being worked on right now.
OPEN_TICKETS = """
WITH idle AS MATERIALIZED (
    SELECT id FROM tickets WHERE customer IS NOT NULL FOR UPDATE SKIP LOCKED
)
SELECT id, customer, ticket, id IN (SELECT id FROM idle) AS idle
FROM tickets WHERE customer IS NOT NULL ORDER BY received"""


@app.get("/", response_class=HTMLResponse)
def inbox(request: Request):
    with psycopg.connect(CHECKPOINT_DB, row_factory=dict_row) as db:
        tickets = db.execute(OPEN_TICKETS).fetchall()
    for ticket in tickets:
        saved = app.state.graph.get_state({"configurable": {"thread_id": ticket["id"]}})
        ticket |= saved.values | {"waiting": bool(saved.interrupts), "next": (saved.next or ("classify",))[0]}
        if ticket["next"] == "human_review":
            ticket["bad_citations"] = unknown_citations(ticket["draft"])
            ticket["new_sites"] = unknown_sites(ticket["draft"])
            ticket["cited"] = bool(CITATION.search(ticket["draft"]))
    return pages.TemplateResponse(request, "inbox.html", {"tickets": tickets})


@app.post("/review")
def review(
    ticket_id: Annotated[str, Form()],
    action: Annotated[Literal["send", "reject"], Form()],
    reply: Annotated[str, Form()] = "",
) -> RedirectResponse:
    reply = reply.replace("\r\n", "\n").strip()
    if action == "send" and not reply:
        raise HTTPException(400, "the reply is empty")
    answer = Review(approved=action == "send", reply=reply)
    try:
        used = work_on(ticket_id, answer)
    except OSError as error:
        # The approval is saved, so trying again sends this same reply.
        log_failure(ticket_id, error)
        used = True
    if not used:
        raise HTTPException(409, "Someone has already answered this ticket.")
    return RedirectResponse("/", status_code=303)


@app.post("/report")
def report(
    ticket_id: Annotated[str, Form()],
    action: Annotated[Literal["post", "skip"], Form()],
    text: Annotated[str, Form()] = "",
) -> RedirectResponse:
    text = text.replace("\r\n", "\n").strip()
    if action == "post" and not text:
        raise HTTPException(400, "the report is empty")
    try:
        used = work_on(ticket_id, Report(text=text if action == "post" else ""))
    except (OSError, httpx.HTTPError) as error:
        # The approval is saved, so trying again posts this same report.
        log_failure(ticket_id, error)
        used = True
    if not used:
        raise HTTPException(409, "Someone has already answered this ticket.")
    return RedirectResponse("/", status_code=303)


@app.post("/retry")
def retry(ticket_id: Annotated[str, Form()]) -> RedirectResponse:
    app.state.workers.submit(in_background, ticket_id)
    return RedirectResponse("/", status_code=303)
