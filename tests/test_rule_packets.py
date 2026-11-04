"""Rule packets stay immutable, and permission flags stay separate."""

import json

import pytest
from pydantic import ValidationError

from modules.compliance_engine.legal_decisions import SYNTHETIC_ORIGINAL_PROVISION_ID, SYNTHETIC_REGISTRY_ID
from modules.compliance_engine.rule_packets import (
    PacketApplicability,
    PacketEvidenceReference,
    PacketStatus,
    ReferenceRole,
    RelatedReference,
    ResolutionState,
    RulePacket,
    load_packet_index,
    load_rule_packet,
    record_rule_packet,
)
from modules.compliance_engine.rule_candidates import default_curated_rule_packet_path
from modules.knowledge_base.provision_registry import default_output_dir, project_root
from modules.compliance_engine.legal_decisions import default_curated_legal_path


FOOD = "provision:fssai-labelling-display-original:0369"


def _packet(rule_id="rule-synthetic-name", version="1", **overrides):
    registry_id = overrides.pop("registry_id", SYNTHETIC_REGISTRY_ID)
    values = {
        "packet_id": f"{rule_id}--{version}",
        "rule_id": rule_id,
        "title": "Synthetic product name",
        "description": "Fixture packet.",
        "version": version,
        "status": PacketStatus.ACCEPTED,
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "source_document_id": "test-gazette",
        "provision_number": "1",
        "evidence_references": [PacketEvidenceReference(
            evidence_role="original_gazette",
            registry_id=registry_id,
            source_document_id="test-gazette",
        )],
        "applicability": PacketApplicability(applicable_categories=["health_supplement"]),
        "created_by": "test-reviewer",
        "created_at": "2026-11-04T00:00:00Z",
    }
    values.update(overrides)
    return RulePacket(**values)


def test_accepted_packet_keeps_permissions_separate(tmp_path):
    packet = _packet()
    assert packet.status == PacketStatus.ACCEPTED
    assert packet.eligible_for_assessment is False
    assert packet.finding_permitted is False
    assert packet.risk_category is None
    path = record_rule_packet(tmp_path, packet)
    loaded = load_rule_packet(path)
    assert loaded.packet_id == packet.packet_id
    assert loaded.finding_permitted is False


def test_verified_boolean_and_missing_evidence_are_rejected(tmp_path):
    payload = _packet().model_dump(mode="json")
    payload["verified"] = True
    path = tmp_path / "verified.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="verified"):
        load_rule_packet(path)
    with pytest.raises(ValidationError):
        _packet(evidence_references=[])
    with pytest.raises(ValidationError):
        _packet(eligible_for_assessment=False, finding_permitted=True)


def test_non_enforceable_provision_cannot_permit_a_finding():
    with pytest.raises(ValidationError, match="non-enforceable"):
        _packet(
            rule_id="rule-food-name",
            registry_id=FOOD,
            eligible_for_assessment=True,
            finding_permitted=True,
        )


def test_related_reference_defaults_to_unresolved():
    reference = RelatedReference(reference_role=ReferenceRole.EXEMPTION, reason="The exemption is still open.")
    assert reference.resolution_status == ResolutionState.UNRESOLVED


def test_supersession_keeps_the_prior_version(tmp_path):
    first = record_rule_packet(tmp_path, _packet(version="1"))
    original = first.read_bytes()
    record_rule_packet(tmp_path, _packet(version="2", superseded_packet_id="rule-synthetic-name--1"))
    assert first.read_bytes() == original
    assert load_rule_packet(first).status == PacketStatus.ACCEPTED
    current = load_packet_index(tmp_path)
    assert current.entries[0].packet_id == "rule-synthetic-name--2"
    audit = json.loads((tmp_path / "audit" / "audit-rule-synthetic-name--2.json").read_text(encoding="utf-8"))
    assert audit["event_type"] == "packet_superseded"
    assert audit["prior_packet_id"] == "rule-synthetic-name--1"
    with pytest.raises(FileExistsError):
        record_rule_packet(tmp_path, _packet(version="1", description="A rewrite that must not land."))
    assert first.read_bytes() == original


def test_duplicate_current_entries_fail(tmp_path):
    (tmp_path / "rule_index.json").write_text(json.dumps({
        "entries": [
            {"rule_id": "rule-synthetic-name", "packet_id": "rule-synthetic-name--1", "version": "1"},
            {"rule_id": "rule-synthetic-name", "packet_id": "rule-synthetic-name--2", "version": "2"},
        ],
    }), encoding="utf-8")
    with pytest.raises(ValidationError, match="More than one current packet"):
        load_packet_index(tmp_path)


def test_synthetic_fixture_loads_and_stays_out_of_production():
    fixture = project_root() / "tests" / "fixtures" / "curated_rule_packets"
    packet = load_rule_packet(fixture / "rule_packets" / "rule-synthetic-name" / "1.json")
    assert packet.registry_id == SYNTHETIC_REGISTRY_ID
    assert packet.finding_permitted is True
    assert packet.risk_category.value == "High"
    assert load_packet_index(fixture).entries[0].packet_id == packet.packet_id
    assert list((default_curated_rule_packet_path() / "rule_packets").glob("*/*.json")) == []
    packet = _packet(eligible_for_assessment=True, finding_permitted=True)
    with pytest.raises(ValueError, match="synthetic"):
        record_rule_packet(default_curated_rule_packet_path(), packet)
    assert list((default_curated_rule_packet_path() / "rule_packets").glob("*/*.json")) == []
    with pytest.raises(ValueError, match="evidence registry"):
        record_rule_packet(default_output_dir(), packet)
    with pytest.raises(ValueError, match="reviewer-decision"):
        record_rule_packet(default_curated_legal_path(), packet)
    assert SYNTHETIC_ORIGINAL_PROVISION_ID == packet.original_provision_id
