"""Applicability and rule selection for extracted labels.

This package decides scope and whether a rule has the label fields it needs.
It does not decide whether a label complies with FSSAI law.
"""

from .analyzer import ApplicabilityResult, RuleAssessment, analyze
from .assessment import run_compliance_assessment
from .checks import CheckResult, evaluate_curated_rules
from .compliance_checks import evaluate_compliance_checks
from .curated_rules import CURATED_RULES
from .deficiency_rules import DEFICIENCY_RULES
from .deficiency_evaluator import evaluate_deficiency_rules
from .evaluator import EvidenceEvaluationResult, RuleEvaluation, evaluate_rules
from .fact_resolution import resolve_label_facts
from .label_facts import extract_label_facts
from .label_interpretation import interpret_label
from .rule_readiness import evaluate_rule_readiness
from .rules import RULES
from .verified_assessment import run_verified_assessment
from .rule_candidates import discover_rule_candidates
from .rule_packets import record_rule_packet
from .rule_fact_requirements import resolve_rule_facts
from .rule_packet_evaluator import evaluate_rule_packets
from .rule_onboarding import (
    audit_records,
    build_review_package,
    build_rule_specification,
    commit_rule_packet,
    prepare_rule_packet,
)
from .rule_reviews import (
    create_rule_review,
    get_current_review,
    get_packet_review_status,
    get_rule_review,
    list_rule_reviews,
    transition_rule_review,
)
from .rule_testing import (
    get_rule_test_case,
    get_rule_test_run,
    get_validation_summary,
    list_rule_test_cases,
    list_rule_test_runs,
    record_rule_test_case,
    run_rule_test_case,
    run_rule_test_suite,
)
from .rule_promotion import (
    assess_rule_promotion_readiness,
    get_current_promotion_assessment,
    get_promotion_assessment,
    list_promotion_assessments,
)
from .production_approvals import (
    create_production_review,
    get_current_production_approval,
    get_production_approval,
    list_production_approvals,
    transition_production_approval,
)
from .assessment_report import build_assessment_report
from .report_export import export_review_workbook

__all__ = [
    "CURATED_RULES",
    "DEFICIENCY_RULES",
    "RULES",
    "ApplicabilityResult",
    "CheckResult",
    "EvidenceEvaluationResult",
    "RuleAssessment",
    "RuleEvaluation",
    "analyze",
    "run_compliance_assessment",
    "run_verified_assessment",
    "evaluate_compliance_checks",
    "evaluate_deficiency_rules",
    "evaluate_curated_rules",
    "evaluate_rules",
    "extract_label_facts",
    "resolve_label_facts",
    "evaluate_rule_readiness",
    "interpret_label",
    "discover_rule_candidates",
    "record_rule_packet",
    "resolve_rule_facts",
    "evaluate_rule_packets",
    "audit_records",
    "build_review_package",
    "build_rule_specification",
    "commit_rule_packet",
    "prepare_rule_packet",
    "create_rule_review",
    "transition_rule_review",
    "get_rule_review",
    "get_current_review",
    "list_rule_reviews",
    "get_packet_review_status",
    "record_rule_test_case",
    "run_rule_test_case",
    "run_rule_test_suite",
    "get_rule_test_case",
    "list_rule_test_cases",
    "get_rule_test_run",
    "list_rule_test_runs",
    "get_validation_summary",
    "assess_rule_promotion_readiness",
    "get_promotion_assessment",
    "get_current_promotion_assessment",
    "list_promotion_assessments",
    "create_production_review",
    "transition_production_approval",
    "get_production_approval",
    "get_current_production_approval",
    "list_production_approvals",
    "build_assessment_report",
    "export_review_workbook",
]
