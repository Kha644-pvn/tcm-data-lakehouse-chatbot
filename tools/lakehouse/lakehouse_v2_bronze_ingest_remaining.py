"""YHCT Lakehouse V2 | controlled independent source-backed Bronze ingestion.

Process exactly ONE requested PDF from SRC-02..SRC-09 per invocation.
The input is the immutable original PDF in MinIO, not the legacy Delta table.
The legacy Bronze Delta v7 is used ONLY as a strict reconciliation baseline.

Safety properties:
- No modifications to original MinIO bucket, local Bronze/Silver, PostgreSQL,
  existing staging tables, or completed SRC-01 trial.
- Writes to one deterministic per-source/per-parser NEW Delta table in DEV.
- Rerun checks v0 and exact stable content fingerprint, then skips.
- No write if manifest SHA/size or parse output differs from legacy baseline.
- No unsafe rename, no overwrite/delete, and single-writer trial only.
- Writes evidence JSON for both PASS and REVIEW/FAIL outcomes.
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
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

BUCKET_SOURCE = os.getenv("YHCT_MINIO_BUCKET", "data-raw")
BUCKET_DEST = "lakehouse-v2-dev"
BASELINE_BRONZE_PATH = Path("delta-tables/bronze_raw_text")
BASELINE_BRONZE_VERSION = 7
MANIFEST_PATH = Path("bronze/_manifest/data_manifest_v1.csv")
EVIDENCE_DIR = Path("reports/evidence/02_lakehouse")
EXPECTED = {
    "SRC-02": ("MF-0003", 179),
    "SRC-03": ("MF-0004", 88),
    "SRC-04": ("MF-0005", 259),
    "SRC-05": ("MF-0006", 481),
    "SRC-06": ("MF-0007", 340),
    "SRC-07": ("MF-0008", 127),
    "SRC-08": ("MF-0009", 184),
    "SRC-09": ("MF-0010", 166),
}
STABLE_FIELDS = (
    "record_id", "document_id", "manifest_id", "file_name",
    "source_version", "source_object_key", "source_sha256",
    "parser_sha256", "page_number", "page_or_section", "segment_index",
    "extraction_method", "raw_text", "raw_text_sha256",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dataset_hash(rows: list[dict]) -> str:
    digests = []
    for record in rows:
        stable = {field: record[field] for field in STABLE_FIELDS}
        data = json.dumps(
            stable, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), default=str,
        ).encode("utf-8")
        digests.append(hashlib.sha256(data).hexdigest())
    return hashlib.sha256("\n".join(sorted(digests)).encode("ascii")).hexdigest()


def get_parser(path_input: str | None):
    if path_input:
        candidates = [Path(path_input)]
    else:
        common = [
            Path("parsers.py"), Path("scripts/parsers.py"),
            Path("src/parsers.py"), Path("src/ingestion/parsers.py"),
            Path("pipelines/parsers.py"),
        ]
        candidates = [p for p in common if p.is_file()]
        if not candidates:
            candidates = [
                p for p in Path(".").rglob("parsers.py")
                if not any(part.lower().startswith((
                    "venv", ".venv", "checkpoints", "reports", "data", ".git"
                )) for part in p.parts)
            ]
    candidates = sorted(set(p.resolve() for p in candidates if p.is_file()))
    if len(candidates) != 1:
        raise RuntimeError(
            f"Expected exactly one parsers.py, found {len(candidates)}: {candidates}. "
            "Pass --parser PATH explicitly."
        )
    parser_path = candidates[0]
    spec = importlib.util.spec_from_file_location("yhct_v2_parser_multi", str(parser_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import parser module: {parser_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "parse_pdf", None)):
        raise RuntimeError("parsers.py must expose parse_pdf(filepath)")
    return parser_path, sha256_file(parser_path), module


def manifest_row(document_id: str) -> dict:
    manifest_id, _ = EXPECTED[document_id]
    with MANIFEST_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        entries = list(csv.DictReader(f))
    match = [
        r for r in entries
        if r.get("manifest_id", "").strip() == manifest_id
        and r.get("source_id", "").strip() == document_id
    ]
    if len(match) != 1:
        raise RuntimeError(f"Manifest expected one {document_id}/{manifest_id}, found {len(match)}")
    row = match[0]
    if not re.fullmatch(r"[0-9a-fA-F]{64}", row.get("file_hash_sha256", "").strip()):
        raise RuntimeError("Invalid/missing manifest SHA-256")
    if not row.get("file_size_bytes", "").strip().isdigit():
        raise RuntimeError("Invalid/missing manifest file_size_bytes")
    key = row["storage_path"].strip().replace("\\", "/").lstrip("/")
    if not key.startswith("bronze/") or not key.lower().endswith(".pdf"):
        raise RuntimeError("Invalid manifest storage_path; expected bronze/...pdf")
    if Path(key).name != row["file_name"]:
        raise RuntimeError("Manifest storage_path filename differs from file_name")
    row["object_key"] = key[len("bronze/"):]
    return row


def check_baseline(document_id: str, manifest_id: str):
    from deltalake import DeltaTable
    latest = DeltaTable(str(BASELINE_BRONZE_PATH))
    if latest.version() != BASELINE_BRONZE_VERSION:
        raise RuntimeError(
            f"Local Bronze is now v{latest.version()}, expected v{BASELINE_BRONZE_VERSION}; "
            "stop, do not silently use a different baseline"
        )
    import pyarrow.compute as pc
    table = latest.to_pyarrow_table()
    selected = table.filter(pc.equal(table.column("document_id"), document_id))
    if selected.num_rows != EXPECTED[document_id][1]:
        raise RuntimeError(
            f"Baseline count for {document_id}: {selected.num_rows} "
            f"!= {EXPECTED[document_id][1]}"
        )
    if set(selected.column("manifest_id").to_pylist()) != {manifest_id}:
        raise RuntimeError(f"Unexpected manifest IDs in baseline for {document_id}")
    return selected.to_pylist()


def page_no(page_label: str) -> int:
    match = re.fullmatch(r"trang\s+(\d+)", str(page_label).strip(), flags=re.IGNORECASE)
    if not match:
        raise RuntimeError(f"Unexpected parser page label: {page_label!r}")
    return int(match.group(1))


def parse_and_reconcile(parser, pdf_path: Path, document_id: str,
                        legacy: list[dict], report: dict):
    import pymupdf
    with pymupdf.open(str(pdf_path)) as pdf:
        total_pdf_pages = len(pdf)
        # This matches the SRC-01 trial's coarse extraction-method metadata.
        # It is NOT a claim that an OCR engine definitely ran on each page.
        method_map = {
            i + 1: ("text_layer" if pg.get_text().strip() else "ocr")
            for i, pg in enumerate(pdf)
        }
    report["pdf_page_count"] = total_pdf_pages
    print(f"PARSING: {document_id} | PDF pages={total_pdf_pages}", flush=True)
    items = parser.parse_pdf(str(pdf_path))
    if not isinstance(items, list):
        raise RuntimeError("parse_pdf must return a list")
    if any(not isinstance(x, dict) or not isinstance(x.get("raw_text"), str)
           or not x["raw_text"].strip() for x in items):
        raise RuntimeError("Parser produced a blank or malformed record")
    observed = [page_no(x.get("page_or_section", "")) for x in items]
    if any(p < 1 or p > total_pdf_pages for p in observed):
        raise RuntimeError("Parser produced page number outside actual PDF")
    if len(observed) != len(set(observed)):
        raise RuntimeError("Parser returned multiple passages for one page; trial requires one per page")
    report["parsed_records"] = len(items)
    report["expected_records"] = EXPECTED[document_id][1]

    old = Counter((str(x["page_or_section"]), str(x["raw_text"])) for x in legacy)
    new = Counter((str(x["page_or_section"]), str(x["raw_text"])) for x in items)
    if old != new or len(items) != EXPECTED[document_id][1]:
        legacy_by_page = {str(x["page_or_section"]): str(x["raw_text"]) for x in legacy}
        new_by_page = {str(x["page_or_section"]): str(x["raw_text"]) for x in items}
        keys = sorted(set(legacy_by_page) | set(new_by_page), key=lambda k: page_no(k))
        mismatch_pages = [k for k in keys if legacy_by_page.get(k) != new_by_page.get(k)]
        report["mismatch_pages"] = mismatch_pages[:100]
        report["legacy_count"] = len(legacy)
        report["new_count"] = len(items)
        print("REVIEW: Exact text differs from baseline; first pages:", mismatch_pages[:20], flush=True)
        raise RuntimeError("STRICT RECONCILIATION FAILED: no Delta write was attempted")
    print(f"PASS: parser output exactly matches Bronze v7 | rows={len(items)}", flush=True)
    return items, method_map


def to_records(document_id: str, items: list[dict], method_map: dict[int, str],
               row: dict, parser_hash: str, run_id: str):
    result = []
    source_sha = row["file_hash_sha256"].lower()
    timestamp = datetime.now(timezone.utc).isoformat()
    page_counts = Counter()
    for entry in items:
        pn = page_no(entry["page_or_section"])
        page_counts[pn] += 1
        segment_index = page_counts[pn]
        raw_text = entry["raw_text"]
        text_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        record_key = f"{row['manifest_id']}|{source_sha}|{pn}|{segment_index}|{text_sha}"
        record_id = hashlib.sha256(record_key.encode("utf-8")).hexdigest()
        result.append({
            "record_id": record_id,
            "document_id": document_id,
            "manifest_id": row["manifest_id"],
            "file_name": row["file_name"],
            "source_version": row["version"],
            "source_object_key": row["object_key"],
            "source_sha256": source_sha,
            "parser_sha256": parser_hash,
            "page_number": pn,
            "page_or_section": str(entry["page_or_section"]).strip(),
            "segment_index": segment_index,
            "extraction_method": method_map[pn],
            "raw_text": raw_text,
            "raw_text_sha256": text_sha,
            "ingest_timestamp": timestamp,
            "ingestion_run_id": run_id,
        })
    if len({x["record_id"] for x in result}) != len(result):
        raise RuntimeError("Duplicate stable record_id")
    return result


def main() -> int:
    p = argparse.ArgumentParser(description="Read a PDF from MinIO, reconcile against v7, ingest DEV Bronze")
    p.add_argument("--document", required=True, choices=tuple(EXPECTED))
    p.add_argument("--parser", help="Explicit path to existing parsers.py")
    args = p.parse_args()

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    report = {
        "status": "STARTED", "run_id": run_id,
        "document_id": args.document, "baseline_delta_version": BASELINE_BRONZE_VERSION,
        "mode": "controlled_single_document_dev_trial",
    }
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report_file = EVIDENCE_DIR / f"bronze_v2_ingest_{args.document.lower().replace('-', '')}_{run_id}.json"

    print("=" * 78)
    print(f"YHCT LAKEHOUSE V2 | PDF MINIO -> BRONZE DELTA | {args.document}")
    print("Read-only baseline; exact reconciliation; write only to DEV new table")
    print("=" * 78, flush=True)

    try:
        access = os.environ.get("MINIO_ACCESS_KEY", "").strip()
        secret = os.environ.get("MINIO_SECRET_KEY", "").strip()
        if not access or not secret:
            raise RuntimeError("MINIO_ACCESS_KEY/MINIO_SECRET_KEY missing in current PowerShell session")
        import pyarrow as pa
        from deltalake import DeltaTable, write_deltalake
        from deltalake.exceptions import TableNotFoundError
        from minio import Minio

        endpoint = os.environ.get("MINIO_ENDPOINT", "http://127.0.0.1:9000").rstrip("/")
        u = urlparse(endpoint)
        if u.scheme not in ("http", "https") or not u.hostname or not u.port:
            raise RuntimeError("MINIO_ENDPOINT must be e.g. http://127.0.0.1:9000")
        with urlopen(endpoint + "/minio/health/live", timeout=8) as resp:
            if resp.status != 200:
                raise RuntimeError("MinIO health is not HTTP 200")
        print("PASS: MinIO health", flush=True)
        parser_path, parser_sha, parser = get_parser(args.parser)
        report.update({"parser_path": str(parser_path), "parser_sha256": parser_sha})
        print(f"Parser: {parser_path} | sha256={parser_sha[:12]}", flush=True)

        row = manifest_row(args.document)
        report.update({
            "manifest_id": row["manifest_id"], "source_version": row["version"],
            "source_sha256": row["file_hash_sha256"].lower(),
            "source_uri": f"s3://{BUCKET_SOURCE}/{row['object_key']}",
            "license_status": row.get("license_status", ""),
            "source_registry_status": row.get("status", ""),
        })
        legacy = check_baseline(args.document, row["manifest_id"])
        print(f"PASS: legacy Bronze v7 baseline | {len(legacy)} rows", flush=True)
        opts = {
            "AWS_ACCESS_KEY_ID": access,
            "AWS_SECRET_ACCESS_KEY": secret,
            "AWS_ENDPOINT_URL": endpoint,
            "AWS_REGION": "us-east-1",
            "AWS_ALLOW_HTTP": "true" if u.scheme == "http" else "false",
            "conditional_put": "etag",
        }
        client = Minio(f"{u.hostname}:{u.port}", access_key=access, secret_key=secret,
                       secure=u.scheme == "https")
        with tempfile.TemporaryDirectory(prefix=f"yhct_lhv2_{args.document.lower()}_") as tmp:
            filepath = Path(tmp) / row["file_name"]
            response = client.get_object(BUCKET_SOURCE, row["object_key"])
            try:
                with filepath.open("wb") as handle:
                    for chunk in response.stream(1024 * 1024):
                        handle.write(chunk)
            finally:
                response.close()
                response.release_conn()
            actual_sha = sha256_file(filepath)
            actual_size = filepath.stat().st_size
            report["source_bytes"] = actual_size
            if actual_sha != row["file_hash_sha256"].lower():
                raise RuntimeError("MinIO original PDF SHA-256 != manifest. No write")
            if actual_size != int(row["file_size_bytes"]):
                raise RuntimeError("MinIO original PDF size != manifest. No write")
            print(f"PASS: MinIO PDF verified | bytes={actual_size}", flush=True)
            items, method_map = parse_and_reconcile(
                parser, filepath, args.document, legacy, report)
            records = to_records(args.document, items, method_map, row, parser_sha, run_id)
        # PDF temp file is now gone; the Delta sink is written from verified records only.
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
        expected_hash = dataset_hash(records)
        table_uri = (
            f"s3://{BUCKET_DEST}/bronze/ingestion_trials/"
            f"{args.document.lower().replace('-', '')}_"
            f"{row['file_hash_sha256'][:12].lower()}_{parser_sha[:12]}"
        )
        report["dev_delta_uri"] = table_uri
        print("Target DEV Delta:", table_uri, flush=True)
        try:
            existing = DeltaTable(table_uri, storage_options=opts)
        except TableNotFoundError:
            existing = None
        if existing is None:
            write_deltalake(table_uri, table, mode="error", storage_options=opts)
            outcome = "CREATED"
        else:
            outcome = "IDEMPOTENT_SKIP"
            print("Existing table detected; will verify without writing", flush=True)
        stored = DeltaTable(table_uri, storage_options=opts)
        stored_rows = stored.to_pyarrow_table()
        if stored.version() != 0:
            raise RuntimeError(f"DEV table version is {stored.version()} (expected 0); investigate")
        if not stored_rows.schema.equals(table.schema):
            raise RuntimeError("DEV table schema differs from expected schema")
        if stored_rows.num_rows != len(records):
            raise RuntimeError(f"Readback rows {stored_rows.num_rows} != {len(records)}")
        observed_hash = dataset_hash(stored_rows.to_pylist())
        if observed_hash != expected_hash:
            raise RuntimeError("DEV Delta data fingerprint differs; do not promote")
        report.update({
            "status": "PASS", "outcome": outcome,
            "dev_delta_version": stored.version(),
            "record_count": stored_rows.num_rows,
            "content_fingerprint_sha256": observed_hash,
            "extraction_method_counts": dict(Counter(
                r["extraction_method"] for r in records)),
            "notes": [
                "Controlled one-document trial; no canonical V2 table changed",
                "An exact match against local Bronze v7 was required",
                "Not a concurrency or production ingestion test",
            ],
        })
        print(f"PASS: Delta readback | rows={stored_rows.num_rows} | v0 | SHA-256 matched")
        print(f"PASS: {outcome}")
        print(f"BRONZE V2 {args.document} SOURCE INGESTION: PASS")
        return 0
    except Exception as exc:
        report["status"] = "REVIEW_OR_FAIL"
        report["error_type"] = type(exc).__name__
        report["error_message"] = str(exc)
        print(f"BRONZE V2 {args.document} SOURCE INGESTION: NEEDS REVIEW")
        traceback.print_exc()
        return 1
    finally:
        report["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
        report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Evidence:", report_file, flush=True)


if __name__ == "__main__":
    sys.exit(main())
