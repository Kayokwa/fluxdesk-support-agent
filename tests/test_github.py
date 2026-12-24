import json

import httpx
import pytest

from fluxdesk_support_agent import github
from fluxdesk_support_agent.schemas import Ticket

TICKET = Ticket(id="T21", channel="email", sender="x", subject="PDF export crashes", body="It crashes.\n@someone ![x](http://x.example/a.png)")


def connect(monkeypatch, issues: list[dict], posted: list[dict], status: int = 201) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=issues)
        posted.append(json.loads(request.content))
        return httpx.Response(status, json={"number": 12})

    client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(answer))
    monkeypatch.setattr(github, "github_client", lambda: client)


def test_a_new_bug_is_filed(monkeypatch) -> None:
    posted: list[dict] = []
    connect(monkeypatch, [{"title": "[T2] Other", "number": 3}], posted)
    assert github.file_issue(TICKET) == 12
    assert posted == [{"title": "[T21] PDF export crashes", "body": "    It crashes.\n    @someone ![x](http://x.example/a.png)", "labels": ["bug"]}]


def test_a_bug_already_filed_is_not_filed_twice(monkeypatch) -> None:
    posted: list[dict] = []
    connect(monkeypatch, [{"title": "[T21] PDF export crashes", "number": 5}], posted)
    assert github.file_issue(TICKET) == 5
    assert posted == []


def test_a_refusal_from_github_is_raised(monkeypatch) -> None:
    connect(monkeypatch, [], [], status=403)
    with pytest.raises(httpx.HTTPStatusError):
        github.file_issue(TICKET)


def test_a_missing_token_is_explained(monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(EnvironmentError, match="GITHUB_TOKEN"):
        github.file_issue(TICKET)
