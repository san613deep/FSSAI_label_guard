"""Build the provision store from the local regulatory PDFs."""

from __future__ import annotations

from pathlib import Path

from labelguard.config import REGULATORY_LIBRARY, STORE_PATH
from labelguard.extraction.pdf_inspect import read_source_pages
from labelguard.knowledge.sources import SOURCES
from labelguard.knowledge.split import split_pages
from labelguard.knowledge.store import save_store
from labelguard.knowledge.topics import tag_topics
from labelguard.schemas import Provision


def ingest(library: Path | None = None, store_path: Path | None = None) -> dict:
    root = library or REGULATORY_LIBRARY
    destination = store_path or STORE_PATH
    provisions: list[Provision] = []
    documents: list[dict] = []
    seen_ids: set[str] = set()
    for source in SOURCES:
        path = root / source.relative_path
        record = {
            "id": source.id,
            "regulation_name": source.regulation_name,
            "path": str(path),
            "role": source.role,
            "pages": 0,
            "provisions": 0,
            "missing": not path.exists(),
        }
        if not path.exists():
            documents.append(record)
            continue
        pages = read_source_pages(path)
        record["pages"] = len(pages)
        section_filter = set(source.section_filter) if source.section_filter else None
        before = len(provisions)
        chunks = split_pages(pages, section_filter=section_filter)
        for chunk in chunks:
            provision_id = _unique_id(source.id, chunk.provision_ref, chunk.page, seen_ids)
            provisions.append(
                Provision(
                    id=provision_id,
                    regulation_name=source.regulation_name,
                    provision_ref=chunk.provision_ref,
                    text=chunk.text,
                    source_file=path.name,
                    page=chunk.page,
                    categories=list(source.categories),
                    topics=tag_topics(f"{chunk.provision_ref}\n{chunk.text}"),
                    role=source.role,
                )
            )
        record["provisions"] = len(provisions) - before
        documents.append(record)
    save_store(destination, provisions, documents)
    return {"store": str(destination), "provisions": len(provisions), "documents": documents}


def _unique_id(document_id: str, provision_ref: str, page: int, seen: set[str]) -> str:
    slug = "".join(char.lower() if char.isalnum() else "-" for char in provision_ref)
    slug = "-".join(part for part in slug.split("-") if part)[:70]
    base = f"{document_id}-{slug or 'provision'}-p{page}"
    candidate = base
    suffix = 2
    while candidate in seen:
        candidate = f"{base}-{suffix}"
        suffix += 1
    seen.add(candidate)
    return candidate
