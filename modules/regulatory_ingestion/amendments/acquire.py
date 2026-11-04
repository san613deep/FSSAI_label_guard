"""Download official FSSAI amendment Gazettes.

Compendiums are not accepted as substitutes. The manifest is updated only
for the amendment records this module downloaded or found unavailable.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import fitz

from ..extract_regulatory_pdf import project_root, sha256_file
from .gazette_meta import parse_gazette_identity


OFFICIAL_HOSTS = {"www.fssai.gov.in", "fssai.gov.in"}
LISTING_SCRIPTS = {
    "nutraceuticals": "assets/NutraceuticalsAmendments-C8VVyZEo.js",
    "labelling-display": "assets/LabellingDisplayAmendments-DC9sDJPm.js",
    "packaging": "assets/PackagingAmendments-BX2MJzqP.js",
    "advertising-claims": "assets/AdvertisingClaimsAmendments-BZGIjxGy.js",
    "contaminants-toxins": "assets/ContaminantsToxinsAmendments-CB6Luz__.js",
    "food-products-standards": "assets/FoodProductsAmendments-B2Y79Hve.js",
}
GROUPS = {
    "nutraceuticals": {
        "parent_document_id": "fssai-health-supplements-original",
        "folder": "health_supplements",
        "id_prefix": "fssai-health-supplements-amendment",
        "regulation_name": (
            "Food Safety and Standards (Health Supplements, Nutraceuticals, "
            "Food for Special Dietary Use, Food for Special Medical Purpose, "
            "Functional Food and Novel Food) Regulations, 2016"
        ),
    },
    "labelling-display": {
        "parent_document_id": "fssai-labelling-display-original",
        "folder": "labelling_display",
        "id_prefix": "fssai-labelling-display-amendment",
        "regulation_name": "Food Safety and Standards (Labelling and Display) Regulations, 2020",
    },
    "packaging": {
        "parent_document_id": "fssai-packaging-original",
        "folder": "packaging",
        "id_prefix": "fssai-packaging-amendment",
        "regulation_name": "Food Safety and Standards (Packaging) Regulations, 2018",
    },
    "advertising-claims": {
        "parent_document_id": "fssai-advertising-claims-original",
        "folder": "advertising_claims",
        "id_prefix": "fssai-advertising-claims-amendment",
        "regulation_name": "Food Safety and Standards (Advertising and Claims) Regulations, 2018",
    },
    "contaminants-toxins": {
        "parent_document_id": "fssai-contaminants-residues-original",
        "folder": "contaminants_residues",
        "id_prefix": "fssai-contaminants-residues-amendment",
        "regulation_name": "Food Safety and Standards (Contaminants, Toxins and Residues) Regulations, 2011",
    },
    "food-products-standards": {
        "parent_document_id": "fssai-food-products-additives-original",
        "folder": "food_products_additives",
        "id_prefix": "fssai-food-products-additives-amendment",
        "regulation_name": "Food Safety and Standards (Food Products Standards and Food Additives) Regulations, 2011",
    },
}
PRIORITY_IDS = (
    "fssai-labelling-display-amendment-5",
    "fssai-food-products-additives-amendment-84",
    "fssai-food-products-additives-amendment-83",
)


class AmendmentAcquisitionError(Exception):
    """An amendment download left the official FSSAI host or was not a PDF."""


def default_manifest_path() -> Path:
    return project_root() / "data" / "document_manifest.json"


def fetch_official_listings() -> list[dict]:
    """Read amendment PDF links from the official FSSAI amendment pages."""
    listings = []
    for group_key, script in LISTING_SCRIPTS.items():
        url = "https://www.fssai.gov.in/" + script
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(request, timeout=60).read().decode("utf-8", "replace")
        prefix = re.search(r'const [a-z]="([^"]+)"', data)
        if prefix is None or not prefix.group(1).startswith("/docs/food-law/"):
            raise AmendmentAcquisitionError(f"Official listing prefix missing for {group_key}")
        seen_numbers = {}
        for part in data.split("{no:")[1:]:
            number = re.match(r"(\d+)", part)
            href = re.search(r"href:`\$\{[a-z]\}/([^`]+)`", part)
            listed = re.search(r'date:"([^"]+)"', part)
            label = re.search(r'label:"([^"]+)"', part)
            if not number or not href:
                continue
            amendment_number = number.group(1)
            document_id = f"{GROUPS[group_key]['id_prefix']}-{amendment_number}"
            if amendment_number in seen_numbers:
                document_id += "-corrigenda" if label and "orrigenda" in label.group(1) else "-duplicate"
            seen_numbers[amendment_number] = document_id
            listings.append({
                "group": group_key,
                "document_id": document_id,
                "amendment_number": amendment_number,
                "listing_date": listed.group(1) if listed else None,
                "listing_label": label.group(1) if label else None,
                "href": href.group(1),
                "prefix": prefix.group(1),
                "filename": unquote(href.group(1)),
                "source_url": _pdf_url(prefix.group(1), href.group(1)),
                "listing_page": "https://www.fssai.gov.in/food-law/regulations/amendments/" + group_key,
            })
    return listings


def acquire_amendments(manifest_path: Path | None = None) -> list[dict]:
    """Download official amendment PDFs and update only amendment manifest records."""
    path = Path(manifest_path) if manifest_path else default_manifest_path()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    by_id = {record["document_id"]: record for record in manifest["documents"]}
    results = []
    for listing in _priority_first(fetch_official_listings()):
        group = GROUPS[listing["group"]]
        destination = (
            project_root()
            / "data"
            / "regulatory_raw"
            / "fssai"
            / group["folder"]
            / "amendments"
            / listing["filename"]
        )
        _guard_destination(destination)
        outcome = _download(listing, destination)
        record = _upsert_record(manifest, by_id, listing, group, outcome)
        outcome["document_id"] = record["document_id"]
        outcome["parent_document_id"] = record["parent_document_id"]
        results.append(outcome)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return results


def _download(listing: dict, destination: Path) -> dict:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.read_bytes()[:4] == b"%PDF":
        data = destination.read_bytes()
        status = "already_present"
    else:
        request = urllib.request.Request(listing["source_url"], headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                final = response.geturl()
                if urlparse(final).hostname not in OFFICIAL_HOSTS:
                    raise AmendmentAcquisitionError(f"Redirect left FSSAI: {final}")
                data = response.read()
        except Exception as exc:
            code = getattr(exc, "code", None)
            return {
                "download_status": "unavailable",
                "http_status": code,
                "error": str(exc),
                "filename": listing["filename"],
                "source_url": listing["source_url"],
                "local_file_path": None,
                "checksum_sha256": None,
                "page_count": None,
                "text_extraction_status": None,
                "identity": None,
                "page_text": [],
            }
        if not data.startswith(b"%PDF"):
            return {
                "download_status": "unavailable",
                "http_status": None,
                "error": "Response was not a PDF",
                "filename": listing["filename"],
                "source_url": listing["source_url"],
                "local_file_path": None,
                "checksum_sha256": None,
                "page_count": None,
                "text_extraction_status": None,
                "identity": None,
                "page_text": [],
            }
        destination.write_bytes(data)
        status = "downloaded"
    checksum = hashlib.sha256(data).hexdigest()
    if checksum != sha256_file(destination):
        raise AmendmentAcquisitionError(f"Checksum changed while storing {destination.name}")
    document = fitz.open(destination)
    try:
        pages = []
        for index, page in enumerate(document, start=1):
            pages.append({"pdf_page_number": index, "text": page.get_text("text", sort=True) or ""})
        nonspace = sum(len("".join(page["text"].split())) for page in pages[:2])
        identity = parse_gazette_identity("\n".join(page["text"] for page in pages[:3]))
        return {
            "download_status": status,
            "http_status": 200,
            "error": None,
            "filename": destination.name,
            "source_url": listing["source_url"],
            "local_file_path": destination.relative_to(project_root()).as_posix(),
            "checksum_sha256": checksum,
            "page_count": document.page_count,
            "text_extraction_status": "readable_text" if nonspace >= 40 else "no_readable_text",
            "identity": identity,
            "page_text": pages,
        }
    finally:
        document.close()


def _upsert_record(manifest: dict, by_id: dict, listing: dict, group: dict, outcome: dict) -> dict:
    document_id = listing["document_id"]
    record = by_id.get(document_id)
    if record is None:
        record = {
            "document_id": document_id,
            "document_name": _document_name(group, listing),
            "issuing_authority": "Food Safety and Standards Authority of India",
            "regulation_number": None,
            "document_type": "amendment",
            "source_url": listing["listing_page"],
            "local_file_path": None,
            "publication_date": None,
            "effective_date": None,
            "amendment_number": listing["amendment_number"],
            "version": None,
            "parent_document_id": group["parent_document_id"],
            "supersedes_document_id": None,
            "legal_status": "pending_verification",
            "verification_status": "pending",
            "ingestion_status": "not_started",
            "notes": "",
            "checksum_sha256": None,
            "page_count": None,
            "text_extraction_status": None,
        }
        manifest["documents"].append(record)
        by_id[document_id] = record
    if record.get("parent_document_id") != group["parent_document_id"]:
        raise AmendmentAcquisitionError(f"Parent link differs for {document_id}")
    if record.get("document_type") != "amendment":
        raise AmendmentAcquisitionError(f"{document_id} is not an amendment record")
    record["legal_status"] = "pending_verification"
    record["supersedes_document_id"] = None
    identity = outcome.get("identity") or {}
    if outcome["download_status"] == "unavailable":
        record["source_url"] = listing["source_url"]
        record["local_file_path"] = None
        record["checksum_sha256"] = None
        record["page_count"] = None
        record["text_extraction_status"] = None
        record["publication_date"] = None
        record["effective_date"] = None
        record["regulation_number"] = None
    else:
        record["source_url"] = outcome["source_url"]
        record["local_file_path"] = outcome["local_file_path"]
        record["checksum_sha256"] = outcome["checksum_sha256"]
        record["page_count"] = outcome["page_count"]
        record["text_extraction_status"] = outcome["text_extraction_status"]
        record["publication_date"] = identity.get("publication_date")
        record["effective_date"] = identity.get("effective_date")
        record["regulation_number"] = identity.get("regulation_number")
    record["notes"] = _notes(listing, outcome, identity)
    return record


def _notes(listing: dict, outcome: dict, identity: dict) -> str:
    listing_date = listing.get("listing_date") or "not shown"
    parts = [
        f"Download status: {outcome['download_status']}.",
        f"FSSAI listing Date: {listing_date}.",
        "The FSSAI listing Date is kept separate from publication_date and effective_date.",
        f"Listing page: {listing['listing_page']}.",
    ]
    if listing.get("listing_label"):
        parts.append(f"Listing label: {listing['listing_label']}.")
    if outcome["download_status"] == "unavailable":
        parts.append(
            f"Official PDF URL {listing['source_url']} was not downloaded "
            f"({outcome.get('error')}). No compendium or unofficial copy was substituted."
        )
        return " ".join(parts)
    parts.append(f"Official filename: {outcome['filename']}.")
    parts.append(f"PyMuPDF opened {outcome['page_count']} pages ({outcome['text_extraction_status']}).")
    if identity.get("publication_evidence"):
        parts.append(f"Publication date is taken from the Gazette dateline: {identity['publication_evidence']}.")
    else:
        parts.append("publication_date stays null because the Gazette dateline was not explicit.")
    if identity.get("effective_evidence"):
        parts.append(f"Effective date is taken from the Gazette commencement words: {identity['effective_evidence']}.")
    else:
        parts.append("effective_date stays null because commencement was not explicit.")
    if identity.get("regulation_number_evidence"):
        parts.append(f"Notification number is taken from the Gazette text: {identity['regulation_number_evidence']}.")
    else:
        parts.append("regulation_number stays null because no single notification number was explicit.")
    if identity.get("unresolved"):
        parts.append("Unresolved Gazette identity: " + ", ".join(identity["unresolved"]) + ".")
    parts.append("legal_status remains pending_verification. This record does not set supersession.")
    return " ".join(parts)


def _document_name(group: dict, listing: dict) -> str:
    label = listing["amendment_number"]
    if listing["document_id"].endswith("-corrigenda"):
        label += " corrigenda"
    return f"{group['regulation_name']}, amendment No. {label}"


def _pdf_url(prefix: str, href: str) -> str:
    segment = href if "%" in href else quote(href, safe="")
    url = "https://www.fssai.gov.in" + prefix + "/" + segment
    if urlparse(url).hostname not in OFFICIAL_HOSTS:
        raise AmendmentAcquisitionError(url)
    return url


def _priority_first(listings: list[dict]) -> list[dict]:
    rank = {document_id: index for index, document_id in enumerate(PRIORITY_IDS)}
    return sorted(listings, key=lambda item: (rank.get(item["document_id"], len(rank)), item["document_id"]))


def _guard_destination(path: Path) -> None:
    resolved = path.resolve()
    amendments = resolved.parent.name == "amendments"
    raw = project_root().resolve() / "data" / "regulatory_raw" / "fssai"
    if not amendments or raw not in resolved.parents:
        raise AmendmentAcquisitionError(f"Refusing to write outside an amendments folder: {resolved}")
