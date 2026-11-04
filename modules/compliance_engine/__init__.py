"""Applicability and rule selection for extracted labels.

This package decides scope and whether a rule has the label fields it needs.
It does not decide whether a label complies with FSSAI law.
"""

from .analyzer import ApplicabilityResult, RuleAssessment, analyze
from .checks import CheckResult, evaluate_curated_rules
from .curated_rules import CURATED_RULES
from .evaluator import EvidenceEvaluationResult, RuleEvaluation, evaluate_rules
from .label_interpretation import interpret_label
from .rules import RULES

__all__ = [
    "CURATED_RULES",
    "RULES",
    "ApplicabilityResult",
    "CheckResult",
    "EvidenceEvaluationResult",
    "RuleAssessment",
    "RuleEvaluation",
    "analyze",
    "evaluate_curated_rules",
    "evaluate_rules",
    "interpret_label",
]
