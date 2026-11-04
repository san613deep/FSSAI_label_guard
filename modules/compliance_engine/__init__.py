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
    "build_assessment_report",
    "export_review_workbook",
]
