import os
from functools import cache
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.tools import tool
from langchain_openai import OpenAIEmbeddings
from langchain_postgres import Column, PGEngine, PGVectorStore
from langchain_text_splitters import MarkdownHeaderTextSplitter

DOCS_DIR = Path(__file__).parents[2] / "data" / "fluxdesk-docs"
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://fluxdesk:fluxdesk@127.0.0.1:5432/fluxdesk"
)
TABLE = "fluxdesk_docs"
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_SIZE = 1536

HEADERS = [("#", "h1"), ("##", "h2"), ("###", "h3")]


def split_page(path: Path) -> list[Document]:
    splitter = MarkdownHeaderTextSplitter(HEADERS, strip_headers=False)
    chunks = splitter.split_text(path.read_text())
    for chunk in chunks:
        headings = [chunk.metadata[level] for _, level in HEADERS if level in chunk.metadata]
        chunk.metadata = {"page": path.stem, "heading": " > ".join(headings)}
    return chunks


def load_docs() -> list[Document]:
    return [chunk for path in sorted(DOCS_DIR.glob("*.md")) for chunk in split_page(path)]


@cache
def _engine() -> PGEngine:
    return PGEngine.from_connection_string(DATABASE_URL)


@cache
def vector_store() -> PGVectorStore:
    return PGVectorStore.create_sync(
        _engine(),
        OpenAIEmbeddings(model=EMBEDDING_MODEL),
        TABLE,
        metadata_columns=["page", "heading"],
    )


def ingest() -> int:
    chunks = load_docs()
    texts = [chunk.page_content for chunk in chunks]
    # Embed first: if OpenAI fails, the old docs are still there.
    embeddings = OpenAIEmbeddings(model=EMBEDDING_MODEL).embed_documents(texts)
    _engine().init_vectorstore_table(
        TABLE,
        EMBEDDING_SIZE,
        metadata_columns=[Column("page", "TEXT"), Column("heading", "TEXT")],
        overwrite_existing=True,
    )
    vector_store().add_embeddings(texts, embeddings, [chunk.metadata for chunk in chunks])
    return len(chunks)


@tool
def search_docs(query: str) -> str:
    """Search the Fluxdesk help docs. Returns the most relevant sections, each with a
    [page#heading] source to cite."""
    results = vector_store().similarity_search(query, k=4)
    return "\n\n---\n\n".join(
        f"[{doc.metadata['page']}#{doc.metadata['heading']}]\n{doc.page_content}" for doc in results
    )


if __name__ == "__main__":
    print(f"ingested {ingest()} chunks into {TABLE}")
