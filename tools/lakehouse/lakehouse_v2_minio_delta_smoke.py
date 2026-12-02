
from __future__ import annotations

import json
import os
import sys
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


def main() -> int:
    try:
        from deltalake import DeltaTable, write_deltalake
        import pyarrow as pa
    except ImportError as exc:
        print("FAIL: Missing Python dependency. Install deltalake and pyarrow in venv-data.")
        print(repr(exc))
        return 2

    access = os.getenv("MINIO_ACCESS_KEY", "").strip()
    secret = os.getenv("MINIO_SECRET_KEY", "").strip()
    if not access or not secret:
        print("FAIL: Set MINIO_ACCESS_KEY and MINIO_SECRET_KEY in this PowerShell session first.")
        return 2

    endpoint = os.getenv("MINIO_ENDPOINT", "http://127.0.0.1:9000").rstrip("/")
    bucket = "lakehouse-v2-dev"
    probe_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    uri = f"s3://{bucket}/smoke/delta_probe_{probe_id}"

    print("=" * 72)
    print("YHCT LAKEHOUSE V2 | MINIO + DELTA STORAGE SMOKE TEST")
    print("Endpoint:", endpoint)
    print("New table:", uri)
    print("Mode: non-destructive; create unique new table then append")
    print("=" * 72, flush=True)

    try:
        with urlopen(endpoint + "/minio/health/live", timeout=8) as resp:
            if resp.status != 200:
                raise RuntimeError(f"MinIO health endpoint returned HTTP {resp.status}")
        print("PASS: MinIO HTTP health")
    except (URLError, TimeoutError, OSError, RuntimeError) as exc:
        print("FAIL: MinIO unreachable:", str(exc))
        return 3

    options = {
        "AWS_ACCESS_KEY_ID": access,
        "AWS_SECRET_ACCESS_KEY": secret,
        "AWS_ENDPOINT_URL": endpoint,
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true",
        # MinIO supports conditional PUT. Do not use unsafe rename on production.
        "conditional_put": "etag",
    }

    try:
        data_v0 = pa.table({
            "document_id": pa.array(["SRC-01", "SRC-02"], pa.string()),
            "stage": pa.array(["bronze", "bronze"], pa.string()),
            "record_count": pa.array([162, 179], pa.int64()),
        })
        write_deltalake(uri, data_v0, mode="error", storage_options=options)
        v0 = DeltaTable(uri, storage_options=options)
        n0 = len(v0.to_pandas())
        assert v0.version() == 0 and n0 == 2, (v0.version(), n0)
        print("PASS: Delta create, read and version 0 | rows:", n0, flush=True)

        data_v1 = pa.table({
            "document_id": pa.array(["SRC-03"], pa.string()),
            "stage": pa.array(["bronze"], pa.string()),
            "record_count": pa.array([88], pa.int64()),
        })
        write_deltalake(uri, data_v1, mode="append", storage_options=options)
        latest = DeltaTable(uri, storage_options=options)
        n1 = len(latest.to_pandas())
        assert latest.version() == 1 and n1 == 3, (latest.version(), n1)
        print("PASS: Delta append and version 1 | rows:", n1, flush=True)

        historic = DeltaTable(uri, version=0, storage_options=options)
        old_df = historic.to_pandas()
        assert historic.version() == 0 and len(old_df) == 2
        assert set(old_df["document_id"]) == {"SRC-01", "SRC-02"}
        print("PASS: Delta time travel to version 0 | rows: 2", flush=True)

        output_dir = Path("reports/evidence/02_lakehouse")
        output_dir.mkdir(parents=True, exist_ok=True)
        report = output_dir / "storage_v2_delta_minio_smoke.json"
        payload = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "result": "PASS",
            "endpoint": endpoint,
            "table_uri": uri,
            "version_0_rows": n0,
            "version_1_rows": n1,
            "time_travel_version_0_rows": len(old_df),
            "scope": "isolated development smoke test only; not production concurrency proof",
        }
        report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("=" * 72)
        print("STORAGE V2 SMOKE TEST: PASS")
        print("Evidence:", report)
        print("Inspect the bucket in the MinIO Console to see _delta_log and Parquet files.")
        return 0
    except Exception:
        print("=" * 72)
        print("STORAGE V2 SMOKE TEST: FAIL")
        print("The isolated table may be partially created at:", uri)
        print("Do NOT enable unsafe rename as an automatic workaround.")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
