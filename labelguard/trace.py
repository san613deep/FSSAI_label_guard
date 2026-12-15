"""Append a stage record for every step of one label run."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


class StageTrace:
    def __init__(self, pdf: Path, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data: dict[str, Any] = {"pdf": str(pdf), "stages": []}
        self.flush()

    def flush(self) -> None:
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def add(
        self,
        stage: str,
        system: str,
        status: str,
        received: dict,
        produced: dict,
        error: str | None = None,
    ) -> None:
        self.data["stages"].append(
            {
                "stage": stage,
                "system": system,
                "status": status,
                "input": received,
                "output": produced,
                "error": error,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.flush()

    def call(
        self,
        stage: str,
        system: str,
        received: dict,
        fn: Callable[[], Any],
        summarize: Callable[[Any], dict],
        expect: Callable[[Any, dict], tuple[bool, str | None]],
    ) -> Any | None:
        try:
            value = fn()
        except Exception as exc:
            self.add(stage, system, "failed", received, {}, f"{type(exc).__name__}: {exc}")
            return None
        produced = summarize(value)
        ok, reason = expect(value, produced)
        self.add(stage, system, "ok" if ok else "failed", received, produced, None if ok else reason)
        return value
