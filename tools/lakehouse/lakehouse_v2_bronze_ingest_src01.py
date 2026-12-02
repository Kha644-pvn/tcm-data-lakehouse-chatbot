"""YHCT Lakehouse V2: independent, read-from-MinIO Bronze ingestion for SRC-01.

Source: original PDF in MinIO referenced in data_manifest_v1.csv.
Processor: the project's *existing* parsers.py parse_pdf, not a replacement parser.
Sink: isolated, deterministic Delta table in lakehouse-v2-dev/bronze/ingestion_trials/.

Safety:
- Read-only on the raw MinIO bucket, original local Delta, and PostgreSQL.
- Never overwrite/delete any table or object.
- Strictly compare newly extracted raw_text to legacy Bronze v7 before any write.
- Reruns of identical source+parser verify and skip instead of appending duplicates.
- Does NOT declare the canonical Bronze V2 pipeline finished.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

DOCUMENT_ID = "SRC-01"
MANIFEST_ID = "MF-0002"
BUCKET_SOURCE = os.getenv("YHCT_MINIO_BUCKET", "data-raw")
BUCKET_DEST = "lakehouse-v2-dev"
BASELINE_BRONZE_PATH = Path("delta-tables/bronze_raw_text")
BASELINE_BRONZE_VERSION = 7
BASELINE_PAGES = 162
MANIFEST_PATH = Path("bronze/_manifest/data_manifest_v1.csv")
EVIDENCE_DIR = Path("reports/evidence/02_lakehouse")

# Fields used to compare records without relying on the ingestion run's timestamp.
STABLE_FIELDS = (
    "record_id", "document_id", "manifest_id", "file_name",
    "source_version", "source_object_key", "source_sha256",
    "parser_sha256", "page_number", "page_or_section", "segment_index",
    "extraction_method", "raw_text", "raw_text_sha256",
)


def sha256_file(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def find_parser(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise FileNotFoundError(f"Parser not found: {path}")
        return path.resolve()

    preferred = [
        Path("parsers.py"),
        Path("scripts/parsers.py"),
        Path("src/parsers.py"),
        Path("src/ingestion/parsers.py"),
        Path("pipelines/parsers.py"),
    ]
    available = [p.resolve() for p in preferred if p.is_file()]
    if not available:
        excluded = ("venv", ".venv", "checkpoints", "reports", "data", "__pycache__", ".git")
        available = [
            p.resolve() for p in Path(".").rglob("parsers.py")
            if not any(part.lower().startswith(excluded) for part in p.parts)
        ]
    available = sorted(set(available))
    if len(available) != 1:
        raise RuntimeError(
            f"Expected exactly one project parsers.py, found {len(available)}: "
            f"{[str(p) for p in available]}. Use --parser PATH."
        )
    return available[0]


def load_parser(path: Path):
    spec = importlib.util.spec_from_file_location("yhct_v2_existing_pdf_parser", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import parser module at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "parse_pdf", None)):
        raise RuntimeError("parsers.py must expose parse_pdf(filepath) -> list of dicts")
    return module


def manifest_record() -> dict:
    with MANIFEST_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
        records = list(csv.DictReader(handle))
    matches = [
        row for row in records
        if row.get("manifest_id", "").strip() == MANIFEST_ID
        and row.get("source_id", "").strip() == DOCUMENT_ID
    ]
    if len(matches) != 1:
        raise RuntimeError(f"Manifest must contain exactly one {MANIFEST_ID}/{DOCUMENT_ID}; got {len(matches)}")
    row = matches[0]
    if not re.fullmatch(r"[a-fA-F0-9]{64}", row.get("file_hash_sha256", "").strip()):
        raise RuntimeError("Missing or invalid source SHA256 in manifest")
    if not row.get("file_size_bytes", "").strip().isdigit():
        raise RuntimeError("Missing or invalid source size in manifest")
    path = row["storage_path"].strip().replace("\\", "/").lstrip("/")
    if not path.startswith("bronze/"):
        raise RuntimeError("Manifest storage_path must start with bronze/")
    if not path.lower().endswith(".pdf"):
        raise RuntimeError("Only PDF input is supported by this controlled trial")
    row["object_key"] = path[len("bronze/"):]
    return row


def dataset_hash(rows: list[dict]) -> str:
    hashed = []
    for row in rows:
        item = {name: row[name] for name in STABLE_FIELDS}
        raw = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        hashed.append(hashlib.sha256(raw.encode("utf-8")).hexdigest())
    return hashlib.sha256("\n".join(sorted(hashed)).encode("ascii")).hexdigest()


def parse_pages(parser, pdf_path: Path) -> tuple[list[dict], dict[int, str]]:
    # The parser is kept authoritative; the following page check is metadata only.
    import pymupdf
    doc = pymupdf.open(str(pdf_path))
    try:
        methods = {
            i + 1: ("text_layer" if p.get_text().strip() else "ocr")
            for i, p in enumerate(doc)
        }
        if len(doc) != BASELINE_PAGES:
            raise RuntimeError(f"Expected {BASELINE_PAGES} PDF pages, found {len(doc)}")
    finally:
        doc.close()
    items = parser.parse_pdf(str(pdf_path))
    if not isinstance(items, list):
        raise RuntimeError("parse_pdf did not return list")
    if len(items) != BASELINE_PAGES:
        raise RuntimeError(
            f"Parser extracted {len(items)} pages, baseline has {BASELINE_PAGES}. "
            "No write. Review parser/OCR before proceeding."
        )
    for item in items:
        if not isinstance(item, dict) or not item.get("raw_text"):
            raise RuntimeError("Parser returned blank/invalid item")
    return items, methods


def validate_against_baseline(items: list[dict]):
    from deltalake import DeltaTable
    base = DeltaTable(str(BASELINE_BRONZE_PATH))
    if base.version() != BASELINE_BRONZE_VERSION:
        raise RuntimeError(
            f"Baseline Bronze changed: v{base.version()}, expected v{BASELINE_BRONZE_VERSION}. "
            "Do not write; investigate first."
        )
    legacy = base.to_pandas()
    legacy = legacy[(legacy["document_id"] == DOCUMENT_ID) & (legacy["manifest_id"] == MANIFEST_ID)]
    if len(legacy) != BASELINE_PAGES:
        raise RuntimeError(f"Baseline must have {BASELINE_PAGES} records for SRC-01; got {len(legacy)}")

    old = Counter((str(a), str(b)) for a, b in zip(legacy["page_or_section"], legacy["raw_text"]))
    new = Counter((str(x["page_or_section"]), str(x["raw_text"])) for x in items)
    if old != new:
        old_by_page = {str(a): str(b) for a, b in zip(legacy["page_or_section"], legacy["raw_text"])}
        new_by_page = {str(x["page_or_section"]): str(x["raw_text"]) for x in items}
        different_pages = sorted(
            k for k in set(old_by_page) | set(new_by_page)
            if old_by_page.get(k) != new_by_page.get(k)
        )
        print("REVIEW: parser output differs from legacy Bronze v7.", flush=True)
        print("Differing pages (first 20):", different_pages[:20], flush=True)
        raise RuntimeError(
            "STRICT BRONZE RECONCILIATION FAILED: no new table was written. "
            "Check the project's current parsers.py and legacy font processing."
        )
    print(f"PASS: independent PDF parse matches legacy Bronze v7 exactly | records={len(items)}", flush=True)


def build_records(items: list[dict], methods: dict[int, str], row: dict, parser_hash: str, run_id: str):
    entries = []
    source_hash = row["file_hash_sha256"].lower()
    per_page = Counter()
    ingested_at = datetime.now(timezone.utc).isoformat()
    for item in items:
        page_label = str(item["page_or_section"]).strip()
        match = re.fullmatch(r"trang\s+(\d+)", page_label, flags=re.IGNORECASE)
        if not match:
            raise RuntimeError(f"Expected page label 'trang N', got {page_label!r}")
        page = int(match.group(1))
        if not 1 <= page <= BASELINE_PAGES:
            raise RuntimeError(f"Out of range page {page}")
        per_page[page] += 1
        idx = per_page[page]
        raw_text = str(item["raw_text"])
        raw_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        record_key = f"{MANIFEST_ID}|{source_hash}|{page}|{idx}|{raw_hash}"
        record_id = hashlib.sha256(record_key.encode("utf-8")).hexdigest()
        entries.append({
            "record_id": record_id,
            "document_id": DOCUMENT_ID,
            "manifest_id": MANIFEST_ID,
            "file_name": row["file_name"],
            "source_version": row["version"],
            "source_object_key": row["object_key"],
            "source_sha256": source_hash,
            "parser_sha256": parser_hash,
            "page_number": page,
            "page_or_section": page_label,
            "segment_index": idx,
            "extraction_method": methods[page],
            "raw_text": raw_text,
            "raw_text_sha256": raw_hash,
            "ingest_timestamp": ingested_at,
            "ingestion_run_id": run_id,
        })
    if len(set(row["record_id"] for row in entries)) != len(entries):
        raise RuntimeError("Duplicate stable record_id produced")
    if sorted(per_page) != list(range(1, BASELINE_PAGES + 1)):
        raise RuntimeError("Expected exactly one parsed passage per each page of SRC-01")
    if any(n != 1 for n in per_page.values()):
        raise RuntimeError("A PDF page has more than one record; investigate segmentation")
    return entries


def main() -> int:
    argp = argparse.ArgumentParser(description="SRC-01 controlled, source-backed Bronze V2 ingestion test")
    argp.add_argument("--parser", default=None, help="Path to existing parsers.py (if not auto-discoverable)")
    args = argp.parse_args()

    print("=" * 75)
    print("YHCT LAKEHOUSE V2 | SOURCE -> PARSER -> BRONZE DELTA (SRC-01)")
    print("Reads: MinIO bronze PDF | writes: separate deterministic DEV Delta table")
    print("Safety: no overwrite, no delete, no writes to legacy or production tables")
    print("=" * 75, flush=True)

    access = os.environ.get("MINIO_ACCESS_KEY", "").strip()
    secret = os.environ.get("MINIO_SECRET_KEY", "").strip()
    if not access or not secret:
        print("FAIL: Missing MINIO_ACCESS_KEY/MINIO_SECRET_KEY; use same PowerShell session.")
        return 2
    try:
        import pyarrow as pa
        from deltalake import DeltaTable, write_deltalake
        from deltalake.exceptions import TableNotFoundError
        from minio import Minio
        import pymupdf  # noqa: F401
    except ImportError as exc:
        print("FAIL: Install minio, deltalake, pyarrow, pymupdf and your parser's dependencies:", exc)
        return 2

    endpoint = os.getenv("MINIO_ENDPOINT", "http://127.0.0.1:9000").rstrip("/")
    from urllib.parse import urlparse
    u = urlparse(endpoint)
    if not u.hostname or not u.port or u.scheme not in ("http", "https"):
        print("FAIL: Invalid MINIO_ENDPOINT; expected http://127.0.0.1:9000")
        return 2

    options = {
        "AWS_ACCESS_KEY_ID": access,
        "AWS_SECRET_ACCESS_KEY": secret,
        "AWS_ENDPOINT_URL": endpoint,
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true" if u.scheme == "http" else "false",
        "conditional_put": "etag",
    }
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    try:
        with urlopen(endpoint + "/minio/health/live", timeout=8) as res:
            if res.status != 200:
                raise RuntimeError("MinIO health is not HTTP 200")
        print("PASS: MinIO health", flush=True)
        parser_path = find_parser(args.parser)
        parser_hash = sha256_file(parser_path)
        parser = load_parser(parser_path)
        print(f"Parser: {parser_path} | SHA256={parser_hash[:12]}", flush=True)

        row = manifest_record()
        object_key = row["object_key"]
        print(f"Source MinIO: s3://{BUCKET_SOURCE}/{object_key}", flush=True)

        client = Minio(
            f"{u.hostname}:{u.port}",
            access_key=access, secret_key=secret, secure=u.scheme == "https"
        )
        with tempfile.TemporaryDirectory(prefix="yhct_lh_v2_src01_") as tmpdir:
            path = Path(tmpdir) / row["file_name"]
            response = client.get_object(BUCKET_SOURCE, object_key)
            try:
                with path.open("wb") as out:
                    for chunk in response.stream(1024 * 1024):
                        out.write(chunk)
            finally:
                response.close()
                response.release_conn()
            actual_bytes = path.stat().st_size
            actual_sha = sha256_file(path)
            if actual_bytes != int(row["file_size_bytes"]):
                raise RuntimeError(f"Source size mismatch: {actual_bytes} != {row['file_size_bytes']}")
            if actual_sha != row["file_hash_sha256"].lower():
                raise RuntimeError("Source PDF SHA256 mismatch; ingest blocked")
            print(f"PASS: original MinIO PDF SHA-256 and size | {actual_bytes} bytes", flush=True)

            items, methods = parse_pages(parser, path)
            validate_against_baseline(items)
            records = build_records(items, methods, row, parser_hash, run_id)

        # No longer need the temporary PDF; all downstream data comes from verified parse output.
        import pyarrow as pa
        schema = pa.schema([
            ("record_id", pa.string()),
            ("document_id", pa.string()),
            ("manifest_id", pa.string()),
            ("file_name", pa.string()),
            ("source_version", pa.string()),
            ("source_object_key", pa.string()),
            ("source_sha256", pa.string()),
            ("parser_sha256", pa.string()),
            ("page_number", pa.int32()),
            ("page_or_section", pa.string()),
            ("segment_index", pa.int32()),
            ("extraction_method", pa.string()),
            ("raw_text", pa.string()),
            ("raw_text_sha256", pa.string()),
            ("ingest_timestamp", pa.string()),
            ("ingestion_run_id", pa.string()),
        ])
        table = pa.Table.from_pylist(records, schema=schema)
        desired_hash = dataset_hash(records)
        table_uri = (
            f"s3://{BUCKET_DEST}/bronze/ingestion_trials/"
            f"src01_{row['file_hash_sha256'][:12].lower()}_{parser_hash[:12]}"
        )
        print("Target DEV Delta:", table_uri, flush=True)

        try:
            current = DeltaTable(table_uri, storage_options=options)
        except TableNotFoundError:
            current = None

        if current is None:
            write_deltalake(table_uri, table, mode="error", storage_options=options)
            outcome = "CREATED"
        else:
            outcome = "IDEMPOTENT_SKIP"
            print("Existing Delta detected; verifying content. No new write.", flush=True)

        readback = DeltaTable(table_uri, storage_options=options)
        obtained = readback.to_pyarrow_table()
        if obtained.num_rows != len(records):
            raise RuntimeError(f"Readback rows {obtained.num_rows} != {len(records)}")
        if any(col not in obtained.column_names for col in STABLE_FIELDS):
            raise RuntimeError("Readback missing stable schema columns")
        obtained_hash = dataset_hash(obtained.to_pylist())
        if obtained_hash != desired_hash:
            raise RuntimeError("Readback content SHA-256 does not match; stop, do not promote")
        if readback.version() != 0:
            raise RuntimeError(f"Expected v0 dev trial, found v{readback.version()}; investigate changes")
        print(f"PASS: Delta readback | rows={obtained.num_rows} | v{readback.version()} | SHA-256 matched", flush=True)
        print(f"PASS: {outcome}", flush=True)

        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        report_path = EVIDENCE_DIR / f"bronze_v2_ingest_src01_{run_id}.json"
        report = {
            "status": "PASS", "run_id": run_id, "outcome": outcome,
            "source_uri": f"s3://{BUCKET_SOURCE}/{object_key}",
            "source_bytes": actual_bytes, "source_sha256": actual_sha,
            "manifest_id": MANIFEST_ID, "document_id": DOCUMENT_ID,
            "parser_path": str(parser_path), "parser_sha256": parser_hash,
            "legacy_bronze_version": BASELINE_BRONZE_VERSION,
            "legacy_bronze_record_count": BASELINE_PAGES,
            "dev_delta_uri": table_uri, "dev_delta_version": readback.version(),
            "dev_record_count": obtained.num_rows,
            "content_fingerprint_sha256": obtained_hash,
            "extraction_method_counts": dict(Counter(r["extraction_method"] for r in records)),
            "notes": "Isolated source-backed trial; not a canonical ingestion pipeline or concurrency test",
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("=" * 75)
        print("BRONZE V2 SRC-01 SOURCE INGESTION: PASS")
        print("Evidence:", report_path)
        print("For idempotency, run the SAME command again; expect IDEMPOTENT_SKIP.")
        return 0
    except Exception:
        print("=" * 75)
        print("BRONZE V2 SRC-01 SOURCE INGESTION: FAIL")
        print("Existing Bronze/MinIO source/Gold data were not overwritten.")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
