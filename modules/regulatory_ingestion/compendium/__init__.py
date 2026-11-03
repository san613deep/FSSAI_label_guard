"""Compendium extraction and comparison.

Compendium output is stored apart from Gazette extractions and provisions.
A compendium remains a reference document. Nothing in this package marks a
provision legally verified or chooses which differing wording is operative.
"""

__all__ = [
    "compare_compendium",
    "extract_compendium_documents",
    "run_compendium_pipeline",
]


def __getattr__(name):
    if name == "extract_compendium_documents":
        from .extract import extract_compendium_documents

        globals()[name] = extract_compendium_documents
        return extract_compendium_documents
    if name == "compare_compendium":
        from .compare import compare_compendium

        globals()[name] = compare_compendium
        return compare_compendium
    if name == "run_compendium_pipeline":
        from .pipeline import run_compendium_pipeline

        globals()[name] = run_compendium_pipeline
        return run_compendium_pipeline
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
