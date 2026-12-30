import os
from textwrap import indent

import httpx

ISSUES = "/repos/Kayokwa/fluxdesk-issues/issues"

MAX_TITLE = 256  # GitHub refuses a longer one
NEWEST_BUGS = {"labels": "bug", "state": "all", "per_page": 100}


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


def file_issue(ticket_id: str, report: str) -> int:
    first_line, _, rest = report.strip().partition("\n")
    title = f"[{ticket_id}] {first_line}".strip()[:MAX_TITLE]
    with github_client() as github:
        # A step can run twice, so look before filing.
        # shortcut: only the newest 100 bugs. Search by
        # ticket ID once an outage can bring more than that.
        recent = github.get(ISSUES, params=NEWEST_BUGS)
        for issue in recent.raise_for_status().json():
            if issue["title"] == title:
                return issue["number"]
        new = {
            "title": title,
            # Indented, so @mentions stay plain text.
            "body": indent(rest.strip("\n"), "    "),
            "labels": ["bug"],
        }
        filed = github.post(ISSUES, json=new)
        return filed.raise_for_status().json()["number"]
