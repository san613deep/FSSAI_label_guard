"""Local settings loaded from the environment and an optional .env file."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env_file() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()


def setting(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


OLLAMA_HOST = setting("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
# The 7B q4_K_M tag is a 6 GB file, the same weights as qwen2.5vl:7b, so it
# cannot stay on a 4 GB card. The 3B q4_K_M file is 3.2 GB and can.
VISION_MODEL = setting("VISION_MODEL", "qwen2.5vl:3b-q4_K_M")
REVIEW_MODEL = setting("REVIEW_MODEL", "qwen2.5:7b")
OLLAMA_TIMEOUT = float(setting("OLLAMA_TIMEOUT", "180") or "180")
REGULATORY_LIBRARY = Path(
    setting(
        "REGULATORY_LIBRARY",
        r"C:\Users\podda\OneDrive\Documents\FSSAI_Regulatory_Library",
    )
)
STORE_PATH = ROOT / "data" / "provisions" / "store.json"
JOBS_DIR = ROOT / "data" / "jobs"
OUTPUT_DIR = ROOT / "output"
RISK_GUIDE_PATH = ROOT / "labelguard" / "report" / "risk_guide.json"
CATEGORY_CONFIRM_THRESHOLD = 0.6


def structured_classify_enabled() -> bool:
    """Optional enrichment. Off restores the extraction flow from before this pass."""
    return setting("STRUCTURED_CLASSIFY", "0").lower() in {"1", "true", "yes", "on"}

DISCLAIMER = (
    "These observations are potential deficiencies for human review. "
    "They are not a legal opinion and they are not a certificate of compliance. "
    "An empty list does not prove that the label complies with the law. "
    "Confirm every citation against the source document, including later amendments "
    "that were not part of this review."
)


def tesseract_cmd() -> str:
    configured = setting("TESSERACT_CMD", "")
    if configured:
        return configured
    windows_default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if windows_default.exists():
        return str(windows_default)
    return "tesseract"
