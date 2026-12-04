"""Turns data/<tenant>/*.md into chunks tagged with the metadata that permissions depend on."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from .config import Settings
from .embeddings import get_embeddings
from .security import DEPARTMENTS

_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def parse_markdown(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(text)
    if not match:
        raise ValueError(f"{path}: missing front matter (title, department)")
    meta = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta, text[match.end():].strip()


def load_documents(data_dir: Path, uploads_dir: Path | None = None) -> list[Document]:
    """Every chunk is tagged tenant (from its folder) + department (from its front matter).

    A document with an unknown department is rejected loudly: silently defaulting it to something readable
    would be a permissions bug.
    """
    splitter = RecursiveCharacterTextSplitter(chunk_size=700, chunk_overlap=100)
    chunks: list[Document] = []
    roots = [(Path(data_dir), "")]
    if uploads_dir is not None:
        roots.append((Path(uploads_dir), "uploads/"))
    for root, source_prefix in roots:
        if not root.is_dir():
            continue
        for tenant_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            for path in sorted(tenant_dir.rglob("*.md")):
                meta, body = parse_markdown(path)
                department = meta.get("department", "")
                if department not in DEPARTMENTS:
                    raise ValueError(f"{path}: unknown department {department!r}; expected one of {sorted(DEPARTMENTS)}")
                if not meta.get("title"):
                    raise ValueError(f"{path}: missing title")
                for i, piece in enumerate(splitter.split_text(body)):
                    chunks.append(
                        Document(
                            page_content=piece,
                            metadata={
                                "tenant": tenant_dir.name,
                                "department": department,
                                "title": meta["title"],
                                "source": (
                                    f"{tenant_dir.name}/{source_prefix}"
                                    f"{path.relative_to(tenant_dir).as_posix()}"
                                ),
                                "chunk": i,
                            },
                        )
                    )
    return chunks


def open_store(settings: Settings, embeddings: Embeddings | None = None):
    embedding_function = embeddings or get_embeddings(settings)
    if settings.database_url:
        from .neon import NeonVectorStore

        dimensions = getattr(embedding_function, "dim", settings.vector_dimensions)
        return NeonVectorStore(
            settings.database_url,
            f"clearance_{settings.embeddings}",
            embedding_function,
            dimensions,
        )
    from langchain_chroma import Chroma

    # The collection name includes the embedding type: vectors from different models are not comparable.
    return Chroma(
        collection_name=f"clearance_{settings.embeddings}",
        embedding_function=embedding_function,
        persist_directory=str(settings.chroma_dir),
        collection_metadata={"hnsw:space": "cosine"},
    )


def load_persisted_documents(rows: list[dict]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=700, chunk_overlap=100)
    chunks = []
    for row in rows:
        if row["department"] not in DEPARTMENTS or not row["title"]:
            raise ValueError(f"Invalid persisted document metadata for {row['id']}.")
        for i, piece in enumerate(splitter.split_text(row["content"])):
            chunks.append(Document(
                page_content=piece,
                metadata={
                    "tenant": row["tenant"],
                    "department": row["department"],
                    "title": row["title"],
                    "source": f"{row['tenant']}/uploads/{row['id']}.md",
                    "chunk": i,
                },
            ))
    return chunks


def ingest(
    settings: Settings,
    store=None,
    *,
    reset: bool = False,
    persisted_documents: list[dict] | None = None,
):
    """Reconcile static and uploaded documents with the selected vector store."""
    store = store or open_store(settings)
    if reset:
        store.delete_collection()
        store = open_store(settings, store.embeddings)
    chunks = load_documents(settings.data_dir, settings.db_path.parent / "uploads")
    if persisted_documents:
        chunks.extend(load_persisted_documents(persisted_documents))
    by_id = {
        f"{chunk.metadata['source']}#{chunk.metadata['chunk']}": chunk
        for chunk in chunks
    }
    ids = list(by_id)
    if not ids:
        return store, 0
    existing = set(store.get(ids=ids)["ids"])
    missing_ids = [doc_id for doc_id in ids if doc_id not in existing]
    missing_documents = [by_id[doc_id] for doc_id in missing_ids]
    if missing_documents:
        store.add_documents(missing_documents, ids=missing_ids)
    return store, len(missing_documents)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Index the documents in data/ into the vector store.")
    parser.add_argument("--reset", action="store_true", help="drop the existing index and rebuild it")
    args = parser.parse_args()
    from .db import open_database

    settings = Settings.from_env()
    _, count = ingest(
        settings,
        reset=args.reset,
        persisted_documents=open_database(settings).list_all_documents(),
    )
    print(f"Indexed {count} chunks." if count else "Index already populated (use --reset to rebuild).")
