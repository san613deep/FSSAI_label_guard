"""Label extraction for FSSAI LabelGuard.

Other modules should call extract_label() and, when they need the shared
schema, to_extracted_label(). Neither function builds a compliance report.
Imports are lazy so `python -m modules.label_extraction.pipeline` can run
without the package loading that module first.
"""

__all__ = [
    "LabelExtractionError",
    "extract_label",
    "to_extracted_label",
]


def __getattr__(name):
    if name in {"LabelExtractionError", "extract_label"}:
        from .pipeline import LabelExtractionError, extract_label
        value = LabelExtractionError if name == "LabelExtractionError" else extract_label
        globals()[name] = value
        return value
    if name == "to_extracted_label":
        from .schema_adapter import to_extracted_label
        globals()[name] = to_extracted_label
        return to_extracted_label
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
