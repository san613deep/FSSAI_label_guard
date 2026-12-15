"""Shared data structures for extraction, provisions, and findings."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields


@dataclass
class Block:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page: int = 1
    confidence: float = 1.0
    source: str = "native"


@dataclass
class Region:
    content_type: str
    text: str
    page: int = 1
    panel: str = "unknown"
    source: str = "native"
    confidence: float = 1.0
    nutrition_rows: list[dict] = field(default_factory=list)
    is_artwork: bool = False


@dataclass
class ExtractedLabel:
    product_name: str = ""
    page_count: int = 0
    regions: list[Region] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    artwork_notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source_name: str = ""
    structured_summary: dict = field(default_factory=dict)
    classified: dict = field(default_factory=dict)
    grammar_flags: list = field(default_factory=list)

    @property
    def consumer_regions(self) -> list[Region]:
        return [region for region in self.regions if not region.is_artwork]

    def text_for(self, *types: str) -> str:
        wanted = set(types)
        return "\n".join(
            region.text.strip()
            for region in self.consumer_regions
            if region.content_type in wanted and region.text.strip()
        )

    @property
    def consumer_text(self) -> str:
        return "\n".join(
            region.text.strip()
            for region in self.consumer_regions
            if region.text.strip()
        )


@dataclass
class Provision:
    id: str
    regulation_name: str
    provision_ref: str
    text: str
    source_file: str
    page: int
    categories: list[str]
    topics: list[str]
    role: str = "operative"


@dataclass
class Finding:
    label_element: str
    applicable_regulation: str
    existing_declaration: str
    deficiency: str
    suggested_wording: str
    corrective_action: str
    risk_category: str
    rationale: str
    reference: str
    provision_ids: list[str] = field(default_factory=list)


@dataclass
class CategoryProposal:
    category: str
    confidence: float
    reason: str


@dataclass
class ReviewSummary:
    product_name: str
    product_category: str
    category_label: str
    regulations_reviewed: list[str]
    artwork_excluded: list[str]
    model_note: str
    disclaimer: str
    findings: list[Finding] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.findings)

    def count(self, risk: str) -> int:
        return sum(1 for finding in self.findings if finding.risk_category == risk)


def _filter(data: dict, cls: type) -> dict:
    allowed = {item.name for item in fields(cls)}
    return {key: value for key, value in data.items() if key in allowed}


def label_to_dict(label: ExtractedLabel) -> dict:
    return asdict(label)


def label_from_dict(data: dict) -> ExtractedLabel:
    regions = [Region(**_filter(item, Region)) for item in data.get("regions", [])]
    payload = _filter(data, ExtractedLabel)
    payload["regions"] = regions
    return ExtractedLabel(**payload)


def finding_to_dict(finding: Finding) -> dict:
    return asdict(finding)
