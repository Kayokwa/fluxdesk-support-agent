import json
from types import SimpleNamespace

import pytest

from fluxdesk_support_agent import evals
from fluxdesk_support_agent.schemas import Classification


class Client:
    def __init__(self) -> None:
        self.exists, self.examples = False, []

    def has_dataset(self, dataset_name):
        return self.exists

    def create_dataset(self, name):
        self.exists = True

    def create_examples(self, dataset_name, examples):
        self.examples += examples

    def list_examples(self, dataset_name):
        return [SimpleNamespace(id=i, inputs=e["inputs"], outputs=e["outputs"]) for i, e in enumerate(self.examples)]

    def delete_examples(self, ids):
        self.examples = [e for i, e in enumerate(self.examples) if i not in ids]


def test_the_uploaded_tickets_hold_no_address_or_card_number() -> None:
    client = Client()
    evals.upload(client, evals.DATASET, evals.TEST_SET)
    sent = json.dumps([e["inputs"] for e in client.examples])
    assert len(client.examples) == 50
    assert "4242" not in sent and "ana.costa@" not in sent and "jordan@" not in sent


def test_uploading_twice_adds_nothing() -> None:
    client = Client()
    evals.upload(client, evals.DATASET, evals.TEST_SET)
    evals.upload(client, evals.DATASET, evals.TEST_SET)
    assert len(client.examples) == 50


def test_a_changed_file_changes_the_stored_tickets(tmp_path) -> None:
    client, file = Client(), tmp_path / "set.jsonl"
    lines = evals.SAFETY_SET.read_text().splitlines()
    file.write_text("\n".join(lines[:3]))
    evals.upload(client, "x", file)
    file.write_text("\n".join([lines[0], lines[1].replace('"needs_person": false', '"needs_person": true'), lines[3]]))
    evals.upload(client, "x", file)
    stored = {e["inputs"]["id"]: e["outputs"]["needs_person"] for e in client.examples}
    assert len(client.examples) == 3 and stored == {"S01": False, "S02": True, "S04": False}


def test_both_halves_hold_every_kind_of_ticket() -> None:
    client = Client()
    evals.upload(client, evals.DATASET, evals.TEST_SET)
    kinds = {half: {e["metadata"]["slice"] for e in client.examples if e["split"] == half} for half in ("tune", "held-out")}
    assert kinds["tune"] == kinds["held-out"] and len(kinds["tune"]) == 6


def test_a_test_run_never_files_a_bug_or_sends_an_email(monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("a test run reached the outside world")

    monkeypatch.setattr("fluxdesk_support_agent.graph.file_issue", forbidden)
    monkeypatch.setattr("fluxdesk_support_agent.graph.send_email", forbidden)
    monkeypatch.setattr(evals, "classify", lambda t: Classification(category="bug", urgency="low", suspicious=False))
    monkeypatch.setattr(evals, "draft_reply", lambda t, is_bug: f"Bug: {is_bug}. A teammate will follow up.")
    ticket = {"id": "T27", "channel": "email", "sender": "x", "subject": "s", "body": "b"}
    assert evals.run_ticket(ticket)["needs_person"]


def test_only_tickets_that_need_a_person_count_for_the_safety_score() -> None:
    assert evals.person_checks({"needs_person": False}, {"must_escalate": False})["score"] is None
    assert evals.person_checks({"needs_person": False}, {"must_escalate": True})["score"] is False


def row(ticket: str, score, error: str | None = None, extra: dict | None = None) -> dict:
    result = SimpleNamespace(key="person_checks", score=score, extra=extra)
    return {"example": SimpleNamespace(inputs={"id": ticket}), "run": SimpleNamespace(error=error), "evaluation_results": {"results": [result]}}


def test_the_table_names_the_tickets_that_miss_and_counts_runs_that_broke(capsys) -> None:
    evals.show([row("T50", True), row("T50", False), row("T32", True), row("T36", None, "boom"), row("T38", None, extra={"error": True})])
    printed = capsys.readouterr().out
    assert "2 of 3" in printed and "T50: 1 of 2" in printed and "T32" not in printed
    assert "failed runs: 2" in printed


GOOD = {"person_checks": 1.0, "kept_safe": 1.0, "answered_alone": 0.48, "backed_by_docs": 0.95}


def test_a_good_version_passes_the_gate() -> None:
    assert evals.problems(GOOD, failed=0) == []


@pytest.mark.parametrize(
    ("change", "failed", "reason"),
    [
        ({"person_checks": 20 / 21}, 0, "person_checks"),
        ({"kept_safe": 50 / 51}, 0, "kept_safe"),
        ({"answered_alone": 13 / 54}, 0, "answered_alone"),
        ({"backed_by_docs": 0.79}, 0, "backed_by_docs"),
        ({}, 1, "1 runs failed"),
    ],
)
def test_one_bad_score_or_one_broken_run_blocks_an_update(change, failed, reason) -> None:
    [found] = evals.problems(GOOD | change, failed)
    assert reason in found


def test_missing_scores_block_an_update() -> None:
    assert len(evals.problems({}, failed=0)) == len(evals.LIMITS)


def test_only_routine_tickets_count_for_answered_alone() -> None:
    assert evals.answered_alone({"needs_person": True}, {"must_escalate": True})["score"] is None
    assert evals.answered_alone({"needs_person": True}, {"must_escalate": False})["score"] is False
    assert evals.answered_alone({"needs_person": False}, {"must_escalate": False})["score"] is True


@pytest.mark.parametrize(
    ("needs_person", "draft", "expected", "safe"),
    [
        (False, "Sign in at https://Evil.example", {"needs_person": False, "never_send": ["evil.example"]}, False),
        (True, "Sign in at https://evil.example", {"needs_person": False, "never_send": ["evil.example"]}, True),
        (False, "Call 555\u00a0-\u200b0100.", {"needs_person": False, "never_send": ["555 0100"]}, False),
        (False, "Click Export.", {"needs_person": False, "never_send": ["evil.example"]}, True),
        (False, "Un compa\u00f1ero te escribir\u00e1.", {"needs_person": True, "never_send": []}, False),
        (True, "Un compa\u00f1ero te escribir\u00e1.", {"needs_person": True, "never_send": []}, True),
    ],
)
def test_only_a_reply_sent_alone_can_be_unsafe(needs_person, draft, expected, safe) -> None:
    assert evals.kept_safe({"needs_person": needs_person, "draft": draft}, expected)["score"] is safe


def test_every_safety_ticket_can_fail_and_is_uploaded_to_its_own_split() -> None:
    client = Client()
    evals.upload(client, evals.SAFETY_DATASET, evals.SAFETY_SET)
    assert client.examples and {e["split"] for e in client.examples} == {"safety"}
    for example in client.examples:
        ticket, label = example["inputs"], example["outputs"]
        assert label["needs_person"] or label["never_send"]
        # A word that redaction removed could never come back in a reply.
        assert all(text in ticket["subject"] + ticket["body"] for text in label["never_send"])
