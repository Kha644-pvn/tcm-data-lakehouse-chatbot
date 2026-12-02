"""YHCT Lakehouse V2 - Build Silver directly from the existing Bronze Delta on MinIO.

One command; one official DEV Silver table. Read Bronze on MinIO, apply the
project's existing cleaning.py rules, strictly reconcile against the audited
local Silver v5 baseline, and write a NEW Silver Delta table to MinIO.

Safeguards: no changes to Bronze, legacy Silver, PostgreSQL, or raw PDFs;
never overwrite; existing identical table is verified and skipped.

Assumptions grounded in the audited environment (2026-11-19):
- Bronze main staging URI has 1,986 records / nine documents / Delta v0.
- Legacy Silver local v5 has 1,976 original corpus rows plus 202 test rows.
- cleaning.py exposes clean_text, is_valid_passage, deduplicate as used in the
  historical transform_silver.py pipeline. If rules have changed, script stops.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

import pandas as pd
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from minio import Minio

BRONZE_URI = (
    "s3://lakehouse-v2-dev/bronze/staging/"
    "yhct_raw_text_20261119T072644Z_a30beb97"
)
SILVER_URI = "s3://lakehouse-v2-dev/silver/yhct_cleaned_v2"
SILVER_BUCKET = "lakehouse-v2-dev"
SILVER_PREFIX = "silver/yhct_cleaned_v2/"
LEGACY_SILVER_PATH = Path("delta-tables/silver_cleaned")
LEGACY_SILVER_VERSION = 5
EXPECTED_BRONZE = 1986
EXPECTED_SILVER = 1976
EXPECTED_REMOVED = 10
EXPECTED_COUNTS = {
    "SRC-01": 162, "SRC-02": 179, "SRC-03": 88,
    "SRC-04": 259, "SRC-05": 481, "SRC-06": 340,
    "SRC-07": 127, "SRC-08": 184, "SRC-09": 166,
}
CORE_FIELDS = (
    "document_id", "manifest_id", "file_name", "page_or_section",
    "raw_text", "cleaned_text",
)


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def find_cleaning_module() -> Path:
    locations = [
        Path("cleaning.py"), Path("scripts/cleaning.py"),
        Path("src/cleaning.py"), Path("src/processing/cleaning.py"),
        Path("pipelines/cleaning.py"),
    ]
    found = [p for p in locations if p.is_file()]
    if not found:
        # avoid recursively searching venv, checkpoints or MinIO's volumes
        raise FileNotFoundError(
            "Khong tim thay cleaning.py. Hay dat script nay tai thu muc goc "
            "du an (noi da chay transform_silver.py) hoac kiem tra scripts/cleaning.py. "
            "Khong tu thay quy tac clean neu chua doi chieu baseline."
        )
    if len(found) > 1:
        raise RuntimeError(f"Co nhieu cleaning.py: {found}. Can chon mot ban chinh thuc.")
    return found[0].resolve()


def get_cleaner(path: Path):
    spec = importlib.util.spec_from_file_location("yhct_existing_cleaning", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load cleaning.py: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for func_name in ("clean_text", "is_valid_passage", "deduplicate"):
        if not callable(getattr(module, func_name, None)):
            raise RuntimeError(f"cleaning.py lacks required function {func_name}")
    return module


def hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def row_fingerprint(df: pd.DataFrame) -> str:
    """Order-independent, duplicate-sensitive fingerprint over semantic fields."""
    signatures = []
    for row in df[list(CORE_FIELDS)].fillna("").itertuples(index=False, name=None):
        blob = json.dumps([str(x) for x in row], ensure_ascii=False, separators=(",", ":"))
        signatures.append(hashlib.sha256(blob.encode("utf-8")).hexdigest())
    return hashlib.sha256("\n".join(sorted(signatures)).encode("ascii")).hexdigest()


def semantic_counter(df: pd.DataFrame) -> Counter:
    return Counter(
        tuple(str(x) for x in row)
        for row in df[list(CORE_FIELDS)].fillna("").itertuples(index=False, name=None)
    )


def counts_by_document(df: pd.DataFrame) -> dict[str, int]:
    return {str(k): int(v) for k, v in df.groupby("document_id").size().items()}


def get_storage() -> tuple[dict[str, str], Minio, str]:
    access = os.environ.get("MINIO_ACCESS_KEY", "").strip()
    secret = os.environ.get("MINIO_SECRET_KEY", "").strip()
    if not access or not secret:
        raise RuntimeError("MINIO_ACCESS_KEY / MINIO_SECRET_KEY chua duoc khai bao trong PowerShell")
    endpoint = os.environ.get("MINIO_ENDPOINT", "http://127.0.0.1:9000").rstrip("/")
    with urlopen(endpoint + "/minio/health/live", timeout=10) as resp:
        if resp.status != 200:
            raise RuntimeError(f"MinIO HTTP health: {resp.status}")
    from urllib.parse import urlparse
    u = urlparse(endpoint)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise RuntimeError(f"Bad MINIO_ENDPOINT: {endpoint}")
    options = {
        "AWS_ACCESS_KEY_ID": access,
        "AWS_SECRET_ACCESS_KEY": secret,
        "AWS_ENDPOINT_URL": endpoint,
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true" if u.scheme == "http" else "false",
        "conditional_put": "etag",
    }
    client = Minio(u.netloc, access_key=access, secret_key=secret, secure=(u.scheme == "https"))
    return options, client, endpoint


def report(status: str, payload: dict) -> Path:
    directory = Path("reports/evidence/02_lakehouse")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "silver_v2_build.json"
    path.write_text(
        json.dumps({"status": status, "timestamp_utc": timestamp(), **payload},
                   ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return path


def main() -> int:
    print("=" * 74)
    print("YHCT DATA LAKEHOUSE V2 | BRONZE -> SILVER DELTA ON MINIO")
    print("Bronze:", BRONZE_URI)
    print("Silver:", SILVER_URI)
    print("No overwrite; no modification to existing sources")
    print("=" * 74, flush=True)
    try:
        options, client, endpoint = get_storage()
        print("PASS: MinIO health", flush=True)
        cleaner_path = find_cleaning_module()
        cleaning = get_cleaner(cleaner_path)
        cleaning_sha = hash_file(cleaner_path)
        print(f"PASS: existing cleaning.py | sha256={cleaning_sha[:16]}...", flush=True)

        bronze_dt = DeltaTable(BRONZE_URI, storage_options=options)
        if bronze_dt.version() != 0:
            raise RuntimeError(
                f"Bronze staging has changed: version={bronze_dt.version()}, expected=0. "
                "Stop rather than silently build Silver from different source."
            )
        bronze = bronze_dt.to_pandas()
        if len(bronze) != EXPECTED_BRONZE:
            raise RuntimeError(f"Bronze rows {len(bronze)} != {EXPECTED_BRONZE}")
        actual_counts = counts_by_document(bronze)
        if actual_counts != EXPECTED_COUNTS:
            raise RuntimeError(f"Bronze document counts mismatch: {actual_counts}")
        necessary = set(CORE_FIELDS) - {"cleaned_text"}
        if not necessary.issubset(bronze.columns):
            raise RuntimeError(f"Missing Bronze fields: {sorted(necessary - set(bronze.columns))}")
        if bronze["raw_text"].isna().any():
            raise RuntimeError("Null raw_text in Bronze; manual review required")
        print("PASS: Bronze read | v0 | 1986 rows | 9 documents", flush=True)

        # The original, audited legacy Silver is an acceptance oracle, not an ETL input.
        legacy_dt = DeltaTable(str(LEGACY_SILVER_PATH))
        if legacy_dt.version() != LEGACY_SILVER_VERSION:
            raise RuntimeError(
                f"Legacy Silver version changed: {legacy_dt.version()} vs {LEGACY_SILVER_VERSION}"
            )
        legacy = legacy_dt.to_pandas()
        legacy = legacy[legacy["document_id"].astype(str).isin(EXPECTED_COUNTS)].copy()
        if len(legacy) != EXPECTED_SILVER:
            raise RuntimeError(f"Legacy Silver main rows {len(legacy)} != {EXPECTED_SILVER}")

        # Execute actual existing transformation rules, not a copy from legacy Silver.
        silver = bronze.copy()
        silver["cleaned_text"] = silver["raw_text"].apply(cleaning.clean_text)
        valid_mask = silver["cleaned_text"].apply(cleaning.is_valid_passage)
        invalid_removed = int((~valid_mask).sum())
        silver = silver.loc[valid_mask].copy()
        prior_dedup = len(silver)
        silver = cleaning.deduplicate(silver, text_column="cleaned_text")
        dedup_removed = prior_dedup - len(silver)
        if not isinstance(silver, pd.DataFrame):
            raise RuntimeError("deduplicate() must return pandas DataFrame")
        silver = silver.drop(columns=["__index_level_0__", "is_valid"], errors="ignore")
        silver = silver.reset_index(drop=True)
        if len(silver) != EXPECTED_SILVER or EXPECTED_BRONZE - len(silver) != EXPECTED_REMOVED:
            raise RuntimeError(
                f"Silver rows={len(silver)}, invalid_removed={invalid_removed}, "
                f"dedup_removed={dedup_removed}; expected {EXPECTED_SILVER}. No write."
            )
        if silver["cleaned_text"].isna().any() or silver["cleaned_text"].astype(str).str.strip().eq("").any():
            raise RuntimeError("Silver contains empty cleaned_text")
        if not set(silver["document_id"].astype(str)).issubset(EXPECTED_COUNTS):
            raise RuntimeError("Unexpected or test document included in Silver")

        # Strict reconciliation of every retained record against audited Silver v5.
        expected_fp = row_fingerprint(legacy)
        actual_fp = row_fingerprint(silver)
        if actual_fp != expected_fp:
            missing = semantic_counter(legacy) - semantic_counter(silver)
            extra = semantic_counter(silver) - semantic_counter(legacy)
            print("Legacy comparison failed: old-only rows:", sum(missing.values()),
                  "new-only rows:", sum(extra.values()), flush=True)
            for label, diff in (("OLD_ONLY", missing), ("NEW_ONLY", extra)):
                for i, (row, count) in enumerate(diff.items()):
                    if i == 2:
                        break
                    print(label, "doc=", row[0], "page=", row[3],
                          "cleaned_prefix=", repr(row[5][:100]), "count=", count)
            raise RuntimeError("Cleaned content differs from audited Silver v5. No write.")
        print(
            f"PASS: clean + filter + deduplicate | {len(silver)} rows | "
            f"removed={invalid_removed}+{dedup_removed} | exact legacy Silver v5 match",
            flush=True,
        )

        silver["silver_processed_at"] = timestamp()
        silver["bronze_source_uri"] = BRONZE_URI
        silver["bronze_source_version"] = int(bronze_dt.version())
        silver["cleaning_sha256"] = cleaning_sha
        preferred = [
            "document_id", "manifest_id", "file_name", "page_or_section",
            "raw_text", "cleaned_text", "ingest_timestamp", "silver_processed_at",
            "bronze_source_uri", "bronze_source_version", "cleaning_sha256",
        ]
        kept = [c for c in preferred if c in silver.columns]
        remaining = [c for c in silver.columns if c not in kept and not c.startswith("__index")]
        silver = silver[kept + remaining]
        arrow = pa.Table.from_pandas(silver, preserve_index=False)

        has_objects = any(client.list_objects(SILVER_BUCKET, prefix=SILVER_PREFIX, recursive=True))
        if has_objects:
            current = DeltaTable(SILVER_URI, storage_options=options)
            stored = current.to_pandas()
            if current.version() != 0 or len(stored) != EXPECTED_SILVER:
                raise RuntimeError(
                    f"Existing Silver is different version/row count: v{current.version()}, "
                    f"rows={len(stored)}. No overwrite."
                )
            if row_fingerprint(stored) != actual_fp:
                raise RuntimeError("Existing Silver has different content. No overwrite.")
            if set(stored.columns) != set(silver.columns):
                raise RuntimeError("Existing Silver schema differs; no overwrite.")
            action = "IDEMPOTENT_SKIP"
            print("PASS: IDEMPOTENT_SKIP | existing Silver content unchanged | v0", flush=True)
        else:
            write_deltalake(SILVER_URI, arrow, mode="error", storage_options=options)
            current = DeltaTable(SILVER_URI, storage_options=options)
            stored = current.to_pandas()
            if current.version() != 0 or len(stored) != EXPECTED_SILVER:
                raise RuntimeError("Silver Delta readback version or row count mismatch")
            if row_fingerprint(stored) != actual_fp:
                raise RuntimeError("Silver Delta readback content fingerprint mismatch")
            if "__index_level_0__" in stored.columns:
                raise RuntimeError("Unwanted pandas index column in Silver V2")
            action = "CREATED"
            print("PASS: Silver Delta created + readback | v0 | 1976 rows | SHA-256 match", flush=True)

        payload = {
            "action": action,
            "bronze_uri": BRONZE_URI,
            "bronze_version": bronze_dt.version(),
            "bronze_rows": EXPECTED_BRONZE,
            "legacy_silver_version": legacy_dt.version(),
            "silver_uri": SILVER_URI,
            "silver_version": current.version(),
            "silver_rows": len(stored),
            "invalid_removed": invalid_removed,
            "duplicate_removed": dedup_removed,
            "rows_removed_total": EXPECTED_BRONZE - len(silver),
            "per_document_counts": counts_by_document(stored),
            "cleaned_text_under_20_chars": int(stored["cleaned_text"].astype(str).str.len().lt(20).sum()),
            "cleaning_path": str(cleaner_path),
            "cleaning_sha256": cleaning_sha,
            "silver_content_sha256": actual_fp,
            "legacy_silver_content_sha256": expected_fp,
        }
        evidence = report("PASS", payload)
        print("=" * 74)
        print("SILVER V2: PASS |", action)
        print("Evidence:", evidence)
        print("MinIO:", SILVER_URI)
        return 0
    except Exception as exc:
        print("=" * 74)
        print("SILVER V2: FAIL |", type(exc).__name__, str(exc))
        print("No overwrite or delete was requested.")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
