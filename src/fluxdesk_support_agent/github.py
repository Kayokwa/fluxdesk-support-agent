import os
from textwrap import indent

import httpx

from fluxdesk_support_agent.schemas import Ticket

ISSUES = "/repos/Kayokwa/fluxdesk-issues/issues"


def github_client() -> httpx.Client:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise EnvironmentError("set GITHUB_TOKEN in .env to file bugs")
    return httpx.Client(
        base_url="https://api.github.com",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        },
        timeout=10,
    )


def file_issue(ticket: Ticket) -> int:
    title = f"[{ticket.id}] {ticket.subject}"
    with github_client() as github:
        # A step can run twice, so look before filing.
        # shortcut: checks the newest 100 bugs only, search by
        # ticket ID once more than that arrive during an outage.
        newest = {
            "labels": "bug", "state": "all", "per_page": 100
        }
        recent = github.get(ISSUES, params=newest)
        for issue in recent.raise_for_status().json():
            if issue["title"] == title:
                return issue["number"]
        new = {
            "title": title,
            # Indented, so @mentions and images stay plain text.
            "body": indent(ticket.body, "    "),
            "labels": ["bug"],
        }
        filed = github.post(ISSUES, json=new)
        return filed.raise_for_status().json()["number"]
