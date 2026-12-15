"""Read and write the local provision store."""

from __future__ import annotations

import json
from pathlib import Path

from labelguard.config import STORE_PATH
from labelguard.schemas import Provision


def save_store(path: Path, provisions: list[Provision], documents: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "documents": documents,
        "provisions": [provision.__dict__ for provision in provisions],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_store(path: Path | None = None) -> list[Provision]:
    store = path or STORE_PATH
    if not store.exists():
        raise FileNotFoundError(
            "The regulatory store was not found. Run: python -m labelguard ingest"
        )
    payload = json.loads(store.read_text(encoding="utf-8"))
    return [Provision(**item) for item in payload.get("provisions", [])]


def load_documents(path: Path | None = None) -> list[dict]:
    store = path or STORE_PATH
    if not store.exists():
        return []
    payload = json.loads(store.read_text(encoding="utf-8"))
    return list(payload.get("documents") or [])
