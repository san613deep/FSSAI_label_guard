"""Official amendment acquisition and reconciliation.

Amendment PDFs are stored apart from principal Gazettes and compendiums.
No amendment provision is marked legally verified, and ambiguous wording is
not treated as a decision about what is in force.
"""

__all__ = ["reconcile_amendment_text", "run_amendment_pipeline"]


def __getattr__(name):
    if name == "reconcile_amendment_text":
        from .reconcile import reconcile_amendment_text

        globals()[name] = reconcile_amendment_text
        return reconcile_amendment_text
    if name == "run_amendment_pipeline":
        from .pipeline import run_amendment_pipeline

        globals()[name] = run_amendment_pipeline
        return run_amendment_pipeline
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
