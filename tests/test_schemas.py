
from shared.schemas import (
    ExtractedLabel,
    ExtractedLabelElement,
    ComplianceFinding,
    DetectionStatus,
    ComplianceStatus,
)


def test_label_schema():

    label = ExtractedLabel(
        label_id="LABEL001",
        file_name="sample_label.pdf",
        product_name="Vitamin C",
        product_category="Health Supplement",
        elements=[
            ExtractedLabelElement(
                element_id="EL001",
                extracted_text="Vitamin C 500 mg",
                element_type="product_name"
            )
        ]
    )

    assert label.product_name == "Vitamin C"
    assert len(label.elements) == 1


def test_compliance_finding_schema():

    finding = ComplianceFinding(
        finding_id="FIND001",
        label_id="LABEL001",
        element_id="EL001",
        detected_text="Vitamin C 500 mg",
        detection_status=DetectionStatus.DETECTED,
        compliance_status=ComplianceStatus.REVIEW_REQUIRED
    )

    assert finding.detection_status == DetectionStatus.DETECTED
    assert finding.compliance_status == ComplianceStatus.REVIEW_REQUIRED
