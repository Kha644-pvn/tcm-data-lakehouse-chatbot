"""One-time migration of legacy YHCT Silver sources into operational metadata.

Copy to: tools/migrate_legacy_batch.py
Run from repository root:
  python -m tools.migrate_legacy_batch --dry-run
  python -m tools.migrate_legacy_batch --apply --approve-cleaning-exclusions

This only registers metadata; it does not OCR, rewrite Delta, or index vectors.
The QA is structural, NOT a medical-content or copyright review.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from deltalake import DeltaTable
from psycopg.rows import dict_row

from api.database import open_connection
from api.services.manifest_service import baseline_source_ids, find_by_source_id
from tools.register_legacy_processing import get_legacy_run_id


TARGETS = tuple(source for source in baseline_source_ids() if source not in {"SRC-05", "SRC-06"})
VERSION = "v1.0"
MANIFEST_CSV = Path("bronze/_manifest/data_manifest_v1.csv")
BRONZE_PATH = "delta-tables/bronze_raw_text"
SILVER_PATH = "delta-tables/silver_cleaned"
# A page removed by cleaning with this much original text needs investigation.
SUBSTANTIVE_DROP_CHARS = 200
STAGES = (
    "bronze_ingested", "silver_cleaned", "quality_checked",
    "silver_qa_passed", "rag_ready",
)


@dataclass
class SourcePlan:
    document_id: str
    manifest: dict[str, str]
    bronze_count: int
    silver_count: int
    missing_pages: list[tuple[str, int, str]]


def load_manifest() -> dict[str, dict[str, str]]:
    with MANIFEST_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    mapping = {}
    for source_id in TARGETS:
        found = [r for r in rows if r.get("source_id") == source_id]
        if len(found) != 1:
            raise ValueError(
                f"{source_id}: expected exactly one manifest row; found {len(found)}"
            )
        row = found[0]
        required = (
            "manifest_id", "file_name", "file_hash_sha256",
            "file_size_bytes", "storage_path",
        )
        for key in required:
            if not str(row.get(key, "")).strip():
                raise ValueError(f"{source_id}: manifest field {key!r} is empty")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", row["file_hash_sha256"]):
            raise ValueError(f"{source_id}: invalid SHA256 in manifest")
        if int(row["file_size_bytes"]) <= 0:
            raise ValueError(f"{source_id}: invalid file size in manifest")
        if row.get("version", VERSION) not in ("", VERSION):
            raise ValueError(
                f"{source_id}: manifest version {row['version']!r}, expected {VERSION}"
            )
        mapping[source_id] = row
    return mapping


def page_texts(df, text_col: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for _, row in df.iterrows():
        page = str(row["page_or_section"]).strip()
        value = row[text_col]
        content = "" if value is None else str(value)
        result.setdefault(page, []).append(content)
    return result


def build_plans() -> list[SourcePlan]:
    manifest = load_manifest()
    bronze = DeltaTable(BRONZE_PATH).to_pandas()
    silver = DeltaTable(SILVER_PATH).to_pandas()
    plans: list[SourcePlan] = []
    print("\nSOURCE  MANIFEST   BRONZE  SILVER  EXCLUDED")
    print("-" * 58)

    for source_id in TARGETS:
        row = manifest[source_id]
        b = bronze.loc[bronze["document_id"] == source_id]
        s = silver.loc[silver["document_id"] == source_id]
        if b.empty or s.empty:
            raise ValueError(f"{source_id}: Bronze or Silver data missing")
        if (b["manifest_id"].astype(str) != row["manifest_id"]).any():
            raise ValueError(f"{source_id}: Bronze manifest_id mismatch")
        if (s["manifest_id"].astype(str) != row["manifest_id"]).any():
            raise ValueError(f"{source_id}: Silver manifest_id mismatch")
        if s["cleaned_text"].isna().any():
            raise ValueError(f"{source_id}: null cleaned_text detected")
        if (s["cleaned_text"].astype(str).str.strip() == "").any():
            raise ValueError(f"{source_id}: blank cleaned_text detected")
        if s["page_or_section"].isna().any():
            raise ValueError(f"{source_id}: null page label detected")

        bronze_pages = page_texts(b, "raw_text")
        silver_pages = page_texts(s, "cleaned_text")
        if not set(silver_pages).issubset(set(bronze_pages)):
            raise ValueError(f"{source_id}: Silver page not found in Bronze")
        duplicates = [page for page, values in silver_pages.items() if len(values) != 1]
        if duplicates:
            raise ValueError(
                f"{source_id}: duplicate page labels in Silver: {duplicates[:5]}"
            )

        missing = []
        for page in sorted(set(bronze_pages) - set(silver_pages)):
            source_text = "\n".join(bronze_pages[page]).strip()
            missing.append((page, len(source_text), source_text[:120]))

        # Ensure API's existing manifest registry will locate the exact same source.
        registry_rows = find_by_source_id(source_id)
        matches = [
            item for item in registry_rows
            if item.get("manifest_id") == row["manifest_id"]
            and item.get("version") == VERSION
        ]
        if len(matches) != 1:
            raise ValueError(
                f"{source_id}: API manifest lookup mismatch: {len(matches)} rows for "
                f"{row['manifest_id']} / {VERSION}; inspect find_by_source_id()"
            )

        print(
            f"{source_id:<7} {row['manifest_id']:<10} "
            f"{len(b):>6} {len(s):>7} {len(missing):>8}"
        )
        plans.append(SourcePlan(source_id, row, len(b), len(s), missing))

    print("\nEXCLUDED BRONZE PAGES (inspect before approval):")
    has_substantive_drop = False
    for p in plans:
        for page, length, excerpt in p.missing_pages:
            flag = "REVIEW REQUIRED" if length >= SUBSTANTIVE_DROP_CHARS else "short"
            if length >= SUBSTANTIVE_DROP_CHARS:
                has_substantive_drop = True
            print(
                f"  {p.document_id} {page}: raw_chars={length}, {flag}; "
                f"excerpt={excerpt!r}"
            )
    if not any(p.missing_pages for p in plans):
        print("  None")
    if has_substantive_drop:
        raise RuntimeError(
            f"A missing Bronze page has >= {SUBSTANTIVE_DROP_CHARS} raw characters; "
            "investigate lost text before registering silver_qa_passed."
        )
    return plans


def verify_gold_and_versions(plans: list[SourcePlan]) -> None:
    with open_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            for plan in plans:
                cur.execute(
                    "SELECT document_id FROM yhct_gold.document WHERE document_id=%s",
                    (plan.document_id,),
                )
                if cur.fetchone() is None:
                    raise RuntimeError(f"{plan.document_id}: missing Gold document")
                cur.execute(
                    """SELECT file_name, file_hash_sha256, file_size_bytes, storage_path
                       FROM yhct_ops.document_version_history
                       WHERE document_id=%s AND version=%s""",
                    (plan.document_id, VERSION),
                )
                existing = cur.fetchone()
                if existing:
                    expected = plan.manifest
                    fields = {
                        "file_name": expected["file_name"],
                        "file_hash_sha256": expected["file_hash_sha256"],
                        "file_size_bytes": int(expected["file_size_bytes"]),
                        "storage_path": expected["storage_path"],
                    }
                    for key, value in fields.items():
                        if str(existing[key]) != str(value):
                            raise RuntimeError(
                                f"{plan.document_id}: existing v1.0 {key} conflicts "
                                "with manifest; stop instead of overwriting"
                            )
    print("\nGOLD + EXISTING VERSION CONSISTENCY: PASS")


def apply_migration(plans: list[SourcePlan]) -> None:
    # A single transaction means an unexpected database error rolls back the batch.
    with open_connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cur:
                for plan in plans:
                    doc_id = plan.document_id
                    manifest = plan.manifest
                    run_id = get_legacy_run_id(doc_id, VERSION)
                    cur.execute(
                        "SELECT document_id FROM yhct_gold.document "
                        "WHERE document_id=%s FOR UPDATE",
                        (doc_id,),
                    )
                    if cur.fetchone() is None:
                        raise RuntimeError(f"{doc_id}: Gold document disappeared")

                    cur.execute(
                        "SELECT 1 FROM yhct_ops.document_version_history "
                        "WHERE document_id=%s AND version=%s",
                        (doc_id, VERSION),
                    )
                    if cur.fetchone() is None:
                        cur.execute(
                            """INSERT INTO yhct_ops.document_version_history
                               (document_id, version, file_name, file_hash_sha256,
                                file_size_bytes, storage_path, changed_note)
                               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                            (
                                doc_id, VERSION, manifest["file_name"],
                                manifest["file_hash_sha256"],
                                int(manifest["file_size_bytes"]),
                                manifest["storage_path"],
                                "Legacy v1.0 metadata migration; source file unchanged",
                            ),
                        )
                        print(f"{doc_id}: version v1.0 CREATED")
                    else:
                        print(f"{doc_id}: version v1.0 EXISTS")

                    for stage in STAGES:
                        cur.execute(
                            """SELECT 1 FROM yhct_ops.document_processing_log
                               WHERE document_id=%s AND version=%s AND stage=%s
                               LIMIT 1""",
                            (doc_id, VERSION, stage),
                        )
                        if cur.fetchone() is not None:
                            continue
                        detail = (
                            f"Legacy batch migration. Bronze={plan.bronze_count}, "
                            f"Silver={plan.silver_count}, "
                            f"excluded_pages={len(plan.missing_pages)}. "
                            "QA is structural only; no medical validation. "
                            "License status requires independent review; "
                            "research/internal use only."
                        )
                        cur.execute(
                            """INSERT INTO yhct_ops.document_processing_log
                               (document_id, run_id, version, stage,
                                status_detail, processed_by)
                               VALUES (%s, %s, %s, %s, %s, %s)""",
                            (
                                doc_id, run_id, VERSION, stage,
                                detail, "legacy-batch-migration",
                            ),
                        )
                    print(f"{doc_id}: stages VERIFIED / REGISTERED")
    print("\nLEGACY BATCH METADATA MIGRATION: PASS")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--approve-cleaning-exclusions", action="store_true",
        help="Acknowledge you inspected the short Bronze pages omitted from Silver",
    )
    args = parser.parse_args()
    plans = build_plans()
    verify_gold_and_versions(plans)
    omitted = sum(len(p.missing_pages) for p in plans)
    print(
        f"\nPRE-FLIGHT PASS: {len(plans)} docs, "
        f"{sum(p.silver_count for p in plans)} Silver rows, "
        f"{omitted} excluded Bronze pages"
    )
    if args.dry_run:
        print("DRY RUN: no database changes made")
        return
    if omitted and not args.approve_cleaning_exclusions:
        raise RuntimeError(
            "Review the excluded page list, then rerun with "
            "--apply --approve-cleaning-exclusions if those exclusions are valid."
        )
    apply_migration(plans)


if __name__ == "__main__":
    main()
