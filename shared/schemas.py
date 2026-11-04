
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, ConfigDict


# =====================================================
# 1. ENUMS – Standardized status values
# =====================================================

class DetectionStatus(str, Enum):
    DETECTED = "detected"
    NOT_DETECTED = "not_detected"
    UNCERTAIN = "uncertain"


class ComplianceStatus(str, Enum):
    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    NOT_VERIFIABLE = "not_verifiable"
    NOT_APPLICABLE = "not_applicable"
    REVIEW_REQUIRED = "review_required"


class ApplicabilityStatus(str, Enum):
    IN_SCOPE = "in_scope"
    OUT_OF_SCOPE = "out_of_scope"
    UNKNOWN = "unknown"


class CategorySource(str, Enum):
    EXPLICIT = "explicit"
    EXTRACTED_LABEL = "extracted_label"


class DocumentStatus(str, Enum):
    OFFICIAL = "official"
    CONSOLIDATED = "consolidated"
    AMENDED = "amended"
    SUPERSEDED = "superseded"
    UNVERIFIED = "unverified"


class CorrectionStatus(str, Enum):
    NOT_REQUIRED = "not_required"
    SUGGESTED = "suggested"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


# =====================================================
# 2. LABEL EXTRACTION SCHEMAS
# =====================================================

class BoundingBox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class ExtractedLabelElement(BaseModel):
    element_id: str

    extracted_text: str
    element_type: str

    panel_name: Optional[str] = None

    bounding_box: Optional[BoundingBox] = None

    confidence: Optional[float] = Field(
        default=None,
        ge=0,
        le=1
    )

    source_page: Optional[int] = None


class ExtractedLabel(BaseModel):
    label_id: str
    file_name: str

    product_name: Optional[str] = None
    product_category: Optional[str] = None

    elements: list[ExtractedLabelElement] = Field(
        default_factory=list
    )

    extraction_timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# =====================================================
# 3. REGULATORY DOCUMENT SCHEMAS
# =====================================================

class RegulatoryDocument(BaseModel):
    document_id: str

    document_name: str
    document_type: str

    issuing_authority: str = "FSSAI"

    publication_date: Optional[datetime] = None
    effective_date: Optional[datetime] = None

    version: Optional[str] = None

    document_status: DocumentStatus = DocumentStatus.UNVERIFIED

    source_file_path: Optional[str] = None
    source_url: Optional[str] = None

    ingested_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# =====================================================
# 4. REGULATORY PROVISION SCHEMAS
# =====================================================

class RegulatoryProvision(BaseModel):
    provision_id: str
    document_id: str

    regulation_name: str

    chapter: Optional[str] = None
    section: Optional[str] = None
    regulation_number: Optional[str] = None
    clause: Optional[str] = None
    sub_clause: Optional[str] = None
    schedule: Optional[str] = None

    page_number: Optional[int] = None

    exact_text: str

    applicable_categories: list[str] = Field(
        default_factory=list
    )

    effective_date: Optional[datetime] = None

    verified: bool = False


# =====================================================
# 5. EVIDENCE AND CITATION SCHEMAS
# =====================================================

class EvidenceReference(BaseModel):
    evidence_id: str

    provision_id: str
    document_id: str

    exact_legal_text: str

    page_number: Optional[int] = None

    source_file_path: Optional[str] = None
    source_url: Optional[str] = None

    verification_status: str = "pending"


# =====================================================
# 6. CORRECTION ASSISTANT SCHEMAS
# =====================================================

class CorrectionSuggestion(BaseModel):
    correction_id: str

    original_text: str
    suggested_text: Optional[str] = None

    explanation: Optional[str] = None

    correction_status: CorrectionStatus = (
        CorrectionStatus.SUGGESTED
    )

    requires_human_approval: bool = True


# =====================================================
# 7. COMPLIANCE FINDING SCHEMAS
# =====================================================

class ComplianceFinding(BaseModel):
    finding_id: str

    label_id: str
    element_id: Optional[str] = None

    detected_text: Optional[str] = None

    detection_status: DetectionStatus

    compliance_status: ComplianceStatus

    rule_id: Optional[str] = None

    violation_description: Optional[str] = None

    correction_required: bool = False

    suggested_correction: Optional[CorrectionSuggestion] = None

    evidence: list[EvidenceReference] = Field(
        default_factory=list
    )

    verification_notes: Optional[str] = None

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# =====================================================
# 8. COMPLETE SCREENING REPORT SCHEMA
# =====================================================

class ComplianceReport(BaseModel):
    report_id: str

    label: ExtractedLabel

    findings: list[ComplianceFinding] = Field(
        default_factory=list
    )

    regulatory_documents: list[str] = Field(
        default_factory=list
    )

    overall_status: Optional[ComplianceStatus] = None

    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# =====================================================
# 9. COMMON MODEL CONFIGURATION
# =====================================================

# Prevent accidental acceptance of unexpected fields.
# Apply this configuration to future models where needed.
