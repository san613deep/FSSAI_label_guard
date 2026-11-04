"""Resolve the current reviewer decision for one registry provision.

Decision files stay immutable. The index names the current decision. A later
decision that points at an earlier one supersedes it.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .legal_decisions import ReviewerDecision, load_decision, store_layout


class IndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_id: str
    decision_id: str


class DecisionIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[IndexEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def one_current_decision_per_provision(self):
        seen = set()
        for entry in self.entries:
            if entry.registry_id in seen:
                raise ValueError(f"More than one current decision is indexed for {entry.registry_id}.")
            seen.add(entry.registry_id)
        return self

    def current_id(self, registry_id: str) -> str | None:
        for entry in self.entries:
            if entry.registry_id == registry_id:
                return entry.decision_id
        return None


def load_index(curated_legal_path: Path | None = None) -> DecisionIndex:
    path = store_layout(curated_legal_path).index
    if not path.is_file():
        return DecisionIndex()
    return DecisionIndex.model_validate(json.loads(path.read_text(encoding="utf-8")))


def load_decisions(curated_legal_path: Path | None = None) -> list[ReviewerDecision]:
    directory = store_layout(curated_legal_path).decisions
    if not directory.is_dir():
        return []
    return [load_decision(path) for path in sorted(directory.glob("*.json"))]


def superseded_ids(decisions: list[ReviewerDecision]) -> set[str]:
    return {decision.superseded_decision_id for decision in decisions if decision.superseded_decision_id}


def current_decision(registry_id: str, curated_legal_path: Path | None = None) -> ReviewerDecision | None:
    """Return the current decision, or none when it is missing or superseded."""
    index = load_index(curated_legal_path)
    decision_id = index.current_id(registry_id)
    if decision_id is None:
        return None
    path = store_layout(curated_legal_path).decisions / f"{decision_id}.json"
    if not path.is_file():
        return None
    decision = load_decision(path)
    if decision.decision_id in superseded_ids(load_decisions(curated_legal_path)):
        return None
    return decision
