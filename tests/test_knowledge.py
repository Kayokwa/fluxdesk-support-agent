import pytest

from fluxdesk_support_agent import knowledge
from fluxdesk_support_agent.knowledge import load_docs


def test_every_chunk_carries_page_and_heading() -> None:
    chunks = load_docs()
    assert len({c.metadata["page"] for c in chunks}) == 8
    assert all(c.metadata["heading"] and c.page_content.strip() for c in chunks)


def test_504_section_is_its_own_chunk_under_its_page() -> None:
    headings = {c.metadata["heading"] for c in load_docs() if c.metadata["page"] == "api-reference-and-errors"}
    assert "API reference & errors > 502, 503 and 504 errors > How to fix 504s" in headings


def test_docs_survive_when_openai_is_down(monkeypatch) -> None:
    def refuse(self, texts):
        raise ConnectionError

    monkeypatch.setattr(knowledge.OpenAIEmbeddings, "embed_documents", refuse)
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    monkeypatch.setattr(knowledge, "_engine", lambda: pytest.fail("touched the saved docs"))
    with pytest.raises(ConnectionError):
        knowledge.ingest()
