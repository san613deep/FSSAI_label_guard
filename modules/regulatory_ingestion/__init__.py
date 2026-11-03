"""Regulatory PDF extraction and provision parsing for FSSAI LabelGuard.

Extraction and parsing do not interpret compliance or update the manifest.
"""

__all__ = [
    "RegulatoryExtractionError",
    "extract_principal_documents",
    "extract_regulatory_pdf",
    "parse_extraction",
    "parse_principal_documents",
]


def __getattr__(name):
    if name in {"RegulatoryExtractionError", "extract_principal_documents", "extract_regulatory_pdf"}:
        from .extract_regulatory_pdf import (
            RegulatoryExtractionError,
            extract_principal_documents,
            extract_regulatory_pdf,
        )
        values = {
            "RegulatoryExtractionError": RegulatoryExtractionError,
            "extract_principal_documents": extract_principal_documents,
            "extract_regulatory_pdf": extract_regulatory_pdf,
        }
        globals().update(values)
        return values[name]
    if name in {"parse_extraction", "parse_principal_documents"}:
        from .parse_provisions import parse_extraction, parse_principal_documents
        globals()["parse_extraction"] = parse_extraction
        globals()["parse_principal_documents"] = parse_principal_documents
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
