"""Applicability and rule selection for extracted labels.

This package decides scope and whether a rule has the label fields it needs.
It does not decide whether a label complies with FSSAI law.
"""

from .analyzer import ApplicabilityResult, RuleAssessment, analyze
from .rules import RULES

__all__ = ["RULES", "ApplicabilityResult", "RuleAssessment", "analyze"]
