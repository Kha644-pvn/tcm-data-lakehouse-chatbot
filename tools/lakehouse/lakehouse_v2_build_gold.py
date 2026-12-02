"""YHCT Lakehouse V2 | Build three curated Gold Delta tables from Silver V2.

Read-only sources: Bronze V2 staging, Silver V2, local source manifest.
Write-only targets: three NEW Delta tables under s3://lakehouse-v2-dev/gold/.

This is an analytical/document Gold mart, NOT the domain-reviewed YHCT
herb/formula/disease entities currently held in PostgreSQL. No medical
entities or clinical conclusions are extracted or invented by this script.

Idempotent: each existing target is compared semantically before skipping.
A partial run is recoverable by rerunning; no distributed multi-table ACID
transaction is claimed. Uses the same delta-rs MinIO options as the verified
Silver V2 script and performs full readback checks.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

import pandas as pd
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from minio import Minio

BUCKET = "lakehouse-v2-dev"
BRONZE_URI = (
    "s3://lakehouse-v2-dev/bronze/staging/"
    "yhct_raw_text_20261119T072644Z_a30beb97"
)
SILVER_URI = "s3://lakehouse-v2-dev/silver/yhct_cleaned_v2"
MANIFEST_PATH = Path("bronze/_manifest/data_manifest_v1.csv")
EXPECTED_BRONZE_COUNTS = {
    "SRC-01": 162, "SRC-02": 179, "SRC-03": 88,
    "SRC-04": 259, "SRC-05": 481, "SRC-06": 340,
    "SRC-07": 127, "SRC-08": 184, "SRC-09": 166,
}
EXPECTED_SILVER_COUNTS = {
    "SRC-01": 160, "SRC-02": 179, "SRC-03": 88,
    "SRC-04": 259, "SRC-05": 481, "SRC-06": 340,
    "SRC-07": 119, "SRC-08": 184, "SRC-09": 166,
}
TARGETS = {
    "dim_document": f"s3://{BUCKET}/gold/dim_document_v2",
    "fact_cleaned_passage": f"s3://{BUCKET}/gold/fact_cleaned_passage_v2",
    "fact_document_quality": f"s3://{BUCKET}/gold/fact_document_quality_v2",
}
EVIDENCE = Path("reports/evidence/02_lakehouse/gold_v2_build.json")


def fingerprint(frame: pd.DataFrame) -> str:
    """Order-independent, duplicate-sensitive checksum of rows and column names."""
    columns = sorted(frame.columns.tolist())
    values = []
    for row in frame[columns].itertuples(index=False, name=None):
        normalized = []
        for val in row:
            if pd.isna(val):
                normalized.append(None)
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                normalized.append(float(val) if isinstance(val, float) else int(val))
            else:
                normalized.append(str(val))
        encoded = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
        values.append(hashlib.sha256(encoded.encode("utf-8")).hexdigest())
    body = "\n".join(sorted(values))
    return hashlib.sha256(
        (json.dumps(columns, ensure_ascii=False) + "\n" + body).encode("utf-8")
    ).hexdigest()


def storage_config():
    access = os.environ.get("MINIO_ACCESS_KEY", "").strip()
    secret = os.environ.get("MINIO_SECRET_KEY", "").strip()
    if not access or not secret:
        raise RuntimeError("Thiếu MINIO_ACCESS_KEY hoặc MINIO_SECRET_KEY trong phiên PowerShell")
    endpoint = os.environ.get("MINIO_ENDPOINT", "http://127.0.0.1:9000").rstrip("/")
    u = urlparse(endpoint)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise RuntimeError(f"MINIO_ENDPOINT không hợp lệ: {endpoint}")
    with urlopen(endpoint + "/minio/health/live", timeout=10) as response:
        if response.status != 200:
            raise RuntimeError(f"MinIO HTTP health: {response.status}")
    options = {
        "AWS_ACCESS_KEY_ID": access,
        "AWS_SECRET_ACCESS_KEY": secret,
        "AWS_ENDPOINT_URL": endpoint,
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true" if u.scheme == "http" else "false",
        "conditional_put": "etag",
    }
    client = Minio(u.netloc, access_key=access,
                   secret_key=secret, secure=(u.scheme == "https"))
    if not client.bucket_exists(BUCKET):
        raise RuntimeError(f"Bucket không tồn tại: {BUCKET}")
    return options, client


def doc_counts(df: pd.DataFrame) -> dict[str, int]:
    return {str(k): int(v) for k, v in df.groupby("document_id").size().items()}


def ensure_valid_inputs(bronze: pd.DataFrame, silver: pd.DataFrame):
    required_b = {"document_id", "manifest_id", "file_name", "page_or_section", "raw_text"}
    required_s = required_b | {"cleaned_text"}
    for name, df, cols in (("Bronze", bronze, required_b), ("Silver", silver, required_s)):
        missing = cols - set(df.columns)
        if missing:
            raise RuntimeError(f"{name} thiếu cột: {sorted(missing)}")
    if doc_counts(bronze) != EXPECTED_BRONZE_COUNTS:
        raise RuntimeError(f"Bronze counts không khớp: {doc_counts(bronze)}")
    if doc_counts(silver) != EXPECTED_SILVER_COUNTS:
        raise RuntimeError(f"Silver counts không khớp: {doc_counts(silver)}")
    if len(bronze) != 1986 or len(silver) != 1976:
        raise RuntimeError("Số lượng Bronze/Silver ngoài baseline")
    if silver["cleaned_text"].isna().any() or silver["cleaned_text"].astype(str).str.strip().eq("").any():
        raise RuntimeError("Silver có cleaned_text rỗng")
    if silver[["document_id", "manifest_id", "page_or_section", "raw_text"]].isna().any().any():
        raise RuntimeError("Silver thiếu lineage")
    b_key = Counter(map(tuple, bronze[["document_id", "manifest_id", "page_or_section", "raw_text"]].itertuples(index=False, name=None)))
    s_key = Counter(map(tuple, silver[["document_id", "manifest_id", "page_or_section", "raw_text"]].itertuples(index=False, name=None)))
    extra = s_key - b_key
    if extra or sum((b_key - s_key).values()) != 10:
        raise RuntimeError("Silver không phải tập con Bronze theo lineage/raw_text")


def registry_for_main() -> dict[str, dict]:
    if not MANIFEST_PATH.is_file():
        raise FileNotFoundError(f"Không thấy manifest: {MANIFEST_PATH}")
    manifest = pd.read_csv(MANIFEST_PATH, dtype=str, encoding="utf-8-sig").fillna("")
    required = {"source_id", "manifest_id", "file_name", "storage_path",
                "file_hash_sha256", "file_size_bytes", "license_status", "version"}
    if not required.issubset(manifest.columns):
        raise RuntimeError(f"Manifest thiếu cột: {sorted(required - set(manifest.columns))}")
    registry = {}
    for row in manifest.to_dict(orient="records"):
        src = row["source_id"].strip()
        if src not in EXPECTED_BRONZE_COUNTS:
            continue
        if src in registry:
            raise RuntimeError(f"Nhiều manifest cho tài liệu chính: {src}")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", row["file_hash_sha256"].strip()):
            raise RuntimeError(f"SHA-256 manifest chưa hợp lệ: {src}")
        if not row["file_size_bytes"].strip().isdigit():
            raise RuntimeError(f"file_size_bytes manifest chưa hợp lệ: {src}")
        registry[src] = row
    if set(registry) != set(EXPECTED_BRONZE_COUNTS):
        raise RuntimeError(f"Manifest thiếu tài liệu: {set(EXPECTED_BRONZE_COUNTS)-set(registry)}")
    return registry


def build_tables(bronze: pd.DataFrame, silver: pd.DataFrame,
                 manifest: dict[str, dict], silver_version: int) -> dict[str, pd.DataFrame]:
    dimensions, qualities = [], []
    for document_id in sorted(EXPECTED_BRONZE_COUNTS):
        r = manifest[document_id]
        b = bronze.loc[bronze["document_id"] == document_id]
        s = silver.loc[silver["document_id"] == document_id]
        if b["manifest_id"].nunique() != 1 or s["manifest_id"].nunique() != 1:
            raise RuntimeError(f"Nhiều manifest_id trong cùng tài liệu: {document_id}")
        if str(b["manifest_id"].iloc[0]) != r["manifest_id"] or str(s["manifest_id"].iloc[0]) != r["manifest_id"]:
            raise RuntimeError(f"Manifest mismatch: {document_id}")
        if b["file_name"].nunique() != 1 or str(b["file_name"].iloc[0]) != r["file_name"]:
            raise RuntimeError(f"Filename mismatch: {document_id}")
        bc, sc = len(b), len(s)
        src_path = r["storage_path"].replace("\\", "/").lstrip("/")
        if not src_path.startswith("bronze/"):
            raise RuntimeError(f"Invalid storage path: {document_id}")
        dimensions.append({
            "document_id": document_id,
            "manifest_id": r["manifest_id"],
            "file_name": r["file_name"],
            "source_uri": "s3://" + src_path,
            "source_version": str(r["version"]),
            "source_sha256": r["file_hash_sha256"].lower(),
            "source_size_bytes": int(r["file_size_bytes"]),
            "license_status": str(r["license_status"]),
            "bronze_passages": int(bc),
            "silver_passages": int(sc),
            "excluded_from_silver": int(bc - sc),
            "silver_table_uri": SILVER_URI,
            "silver_table_version": int(silver_version),
        })
        chars = s["cleaned_text"].astype(str).map(len)
        whitespace_tokens = s["cleaned_text"].astype(str).map(lambda t: len(t.split()))
        qualities.append({
            "document_id": document_id,
            "manifest_id": r["manifest_id"],
            "bronze_passages": int(bc),
            "silver_passages": int(sc),
            "excluded_passages": int(bc - sc),
            "retention_pct": round(100.0 * sc / bc, 4),
            "silver_total_characters": int(chars.sum()),
            "silver_avg_characters": round(float(chars.mean()), 4),
            "silver_short_passages_lt20": int((chars < 20).sum()),
            "silver_whitespace_token_count": int(whitespace_tokens.sum()),
            "silver_table_version": int(silver_version),
        })
    dim = pd.DataFrame(dimensions)
    quality = pd.DataFrame(qualities)
    passages = []
    for row in silver[["document_id", "manifest_id", "page_or_section", "raw_text", "cleaned_text"]].itertuples(index=False, name=None):
        doc, manifest_id, page, raw_text, cleaned_text = map(str, row)
        line = json.dumps([doc, manifest_id, page, raw_text], ensure_ascii=False, separators=(",", ":"))
        record_id = hashlib.sha256(line.encode("utf-8")).hexdigest()
        passages.append({
            "passage_id": record_id,
            "document_id": doc,
            "manifest_id": manifest_id,
            "page_or_section": page,
            "cleaned_text": cleaned_text,
            "character_count": int(len(cleaned_text)),
            "whitespace_token_count": int(len(cleaned_text.split())),
            "silver_table_uri": SILVER_URI,
            "silver_table_version": int(silver_version),
        })
    fact = pd.DataFrame(passages)
    if fact["passage_id"].duplicated().any():
        raise RuntimeError("Phát hiện passage_id trùng; kiểm tra grain trước khi tạo Gold")
    if len(dim) != 9 or len(fact) != 1976 or len(quality) != 9:
        raise RuntimeError("Gold output counts mismatch")
    if int(dim["silver_passages"].sum()) != len(fact):
        raise RuntimeError("Foreign-key aggregation mismatch")
    if set(fact["document_id"]) != set(dim["document_id"]):
        raise RuntimeError("Fact contains unknown document_id")
    if int(quality["excluded_passages"].sum()) != 10:
        raise RuntimeError("Gold quality excluded count mismatch")
    if fact["cleaned_text"].str.strip().eq("").any():
        raise RuntimeError("Gold contains empty cleaned passage")
    return {"dim_document": dim, "fact_cleaned_passage": fact, "fact_document_quality": quality}


def write_or_verify(name: str, data: pd.DataFrame, uri: str, options: dict, client: Minio) -> dict:
    prefix = uri.removeprefix(f"s3://{BUCKET}/").rstrip("/") + "/"
    expected_hash = fingerprint(data)
    exists = any(client.list_objects(BUCKET, prefix=prefix, recursive=True))
    if exists:
        existing = DeltaTable(uri, storage_options=options)
        stored = existing.to_pandas()
        if existing.version() != 0 or len(stored) != len(data) or set(stored.columns) != set(data.columns):
            raise RuntimeError(f"{name}: existing target differs; refuse overwrite")
        if fingerprint(stored) != expected_hash:
            raise RuntimeError(f"{name}: existing content differs; refuse overwrite")
        action = "IDEMPOTENT_SKIP"
    else:
        write_deltalake(uri, pa.Table.from_pandas(data, preserve_index=False),
                        mode="error", storage_options=options)
        existing = DeltaTable(uri, storage_options=options)
        stored = existing.to_pandas()
        if existing.version() != 0 or len(stored) != len(data) or fingerprint(stored) != expected_hash:
            raise RuntimeError(f"{name}: Delta readback reconciliation FAILED")
        action = "CREATED"
    print(f"PASS: {name} | {action} | rows={len(data)} | version=0 | SHA-256 match", flush=True)
    return {"uri": uri, "rows": len(data), "version": 0, "action": action,
            "semantic_sha256": expected_hash}


def main() -> int:
    print("=" * 76)
    print("YHCT LAKEHOUSE V2 | SILVER -> GOLD DOCUMENT ANALYTICS")
    print("Targets: 3 curated Gold Delta tables on MinIO; no overwrite")
    print("=" * 76, flush=True)
    try:
        options, client = storage_config()
        print("PASS: MinIO health", flush=True)
        b_dt = DeltaTable(BRONZE_URI, storage_options=options)
        s_dt = DeltaTable(SILVER_URI, storage_options=options)
        if b_dt.version() != 0 or s_dt.version() != 0:
            raise RuntimeError("Nguồn Bronze/Silver đã thay đổi version; cần kiểm tra trước")
        bronze, silver = b_dt.to_pandas(), s_dt.to_pandas()
        ensure_valid_inputs(bronze, silver)
        print("PASS: Bronze v0=1986, Silver v0=1976, lineage and counts matched", flush=True)
        registry = registry_for_main()
        print("PASS: manifest metadata for 9 main documents", flush=True)
        tables = build_tables(bronze, silver, registry, s_dt.version())
        print("PASS: Gold validation | dim=9, passages=1976, quality=9, excluded=10", flush=True)
        results = {}
        for name, df in tables.items():
            results[name] = write_or_verify(name, df, TARGETS[name], options, client)
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "status": "PASS", "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "bronze_uri": BRONZE_URI, "bronze_version": b_dt.version(),
            "silver_uri": SILVER_URI, "silver_version": s_dt.version(),
            "scope": "Document/passage/quality analytics only; medical domain entities remain in PostgreSQL",
            "tables": results,
        }
        EVIDENCE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("=" * 76)
        print("GOLD V2: PASS")
        print("Evidence:", EVIDENCE)
        return 0
    except Exception as exc:
        print("=" * 76)
        print("GOLD V2: FAIL |", type(exc).__name__, str(exc))
        print("No existing Delta table was overwritten or deleted.")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
