"""Stage a non-destructive copy of the audited Bronze Delta dataset on MinIO.

Reads local Delta v7 (2,188 records), separates authentic YHCT corpus
(SRC-01..09, 1,986 rows) from SRC-10/11 tests (202 rows), and writes
TWO uniquely named Delta tables to the lakehouse-v2-dev MinIO bucket.
Validates schema, per-document counts and order-independent SHA-256
fingerprints against the newly stored Delta tables.

Never overwrites/deletes legacy Delta tables, raw PDFs, or MinIO objects.
Does not migrate the source table's previous Delta transaction history;
source v7 is preserved separately in the user's checkpoint backup.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import traceback
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

SOURCE_PATH = Path('delta-tables/bronze_raw_text')
SOURCE_VERSION = 7
EXPECTED_COUNTS = {
    'SRC-01': 162, 'SRC-02': 179, 'SRC-03': 88,
    'SRC-04': 259, 'SRC-05': 481, 'SRC-06': 340,
    'SRC-07': 127, 'SRC-08': 184, 'SRC-09': 166,
    'SRC-10': 101, 'SRC-11': 101,
}
REAL_IDS = frozenset(f'SRC-{i:02}' for i in range(1, 10))
TEST_IDS = frozenset({'SRC-10', 'SRC-11'})
EXPECTED_COLUMNS = [
    'document_id', 'manifest_id', 'file_name',
    'page_or_section', 'raw_text', 'ingest_timestamp',
]


def row_counts(table):
    return dict(sorted(Counter(table.column('document_id').to_pylist()).items()))


def dataset_fingerprint(table):
    """Order-independent SHA-256 over ALL columns and ALL rows, including duplicates."""
    record_hashes = []
    for record in table.to_pylist():
        blob = json.dumps(record, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'), default=str).encode('utf-8')
        record_hashes.append(hashlib.sha256(blob).hexdigest())
    combined = '\n'.join(sorted(record_hashes)).encode('ascii')
    return hashlib.sha256(combined).hexdigest()


def main():
    try:
        import pyarrow as pa
        import pyarrow.compute as pc
        from deltalake import DeltaTable, write_deltalake
    except ImportError as exc:
        print('FAIL: Missing deltalake or pyarrow:', exc)
        return 2

    access = os.environ.get('MINIO_ACCESS_KEY', '').strip()
    secret = os.environ.get('MINIO_SECRET_KEY', '').strip()
    if not access or not secret:
        print('FAIL: MINIO_ACCESS_KEY / MINIO_SECRET_KEY are not set.')
        return 2

    if not (SOURCE_PATH / '_delta_log').is_dir():
        print('FAIL: Local Bronze Delta table not found:', SOURCE_PATH)
        return 2

    endpoint = os.environ.get('MINIO_ENDPOINT', 'http://127.0.0.1:9000').rstrip('/')
    opts = {
        'AWS_ACCESS_KEY_ID': access,
        'AWS_SECRET_ACCESS_KEY': secret,
        'AWS_ENDPOINT_URL': endpoint,
        'AWS_REGION': 'us-east-1',
        'AWS_ALLOW_HTTP': 'true',
        'conditional_put': 'etag',
    }
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8]
    base = 's3://lakehouse-v2-dev/bronze/staging'
    destinations = {
        'yhct_main': f'{base}/yhct_raw_text_{run_id}',
        'test_only': f'{base}/test_raw_text_{run_id}',
    }

    print('=' * 74)
    print('YHCT LAKEHOUSE V2 | BRONZE STAGING MIGRATION', flush=True)
    print('Source:', SOURCE_PATH, '| expected version:', SOURCE_VERSION)
    print('Target bucket: lakehouse-v2-dev | new unique Delta tables')
    print('Safety: no overwrite; no delete; original Bronze/MinIO untouched')
    print('=' * 74, flush=True)
    try:
        with urlopen(endpoint + '/minio/health/live', timeout=8) as response:
            if response.status != 200:
                raise RuntimeError(f'MinIO health returned HTTP {response.status}')
        print('PASS: MinIO health', flush=True)

        source = DeltaTable(str(SOURCE_PATH))
        if source.version() != SOURCE_VERSION:
            raise RuntimeError(f'Bronze source version changed: {source.version()} != {SOURCE_VERSION}. Re-audit before copying.')
        table = source.to_pyarrow_table()
        if table.num_rows != 2188:
            raise RuntimeError(f'Source row count changed: {table.num_rows} != 2188')
        if table.column_names != EXPECTED_COLUMNS:
            raise RuntimeError(f'Source schema changed: {table.column_names}')
        if row_counts(table) != EXPECTED_COUNTS:
            raise RuntimeError(f'Source document distribution differs: {row_counts(table)}')
        if table.column('document_id').null_count:
            raise RuntimeError('Source has null document_id; aborting')
        print('PASS: Bronze source baseline | v7 | 2,188 records | 11 documents', flush=True)

        doc_ids = table.column('document_id')
        test_mask = pc.is_in(doc_ids, value_set=pa.array(sorted(TEST_IDS)))
        main = table.filter(pc.invert(test_mask))
        tests = table.filter(test_mask)
        if main.num_rows != 1986 or tests.num_rows != 202:
            raise RuntimeError(f'Unexpected split: main={main.num_rows}, tests={tests.num_rows}')
        if set(row_counts(main)) != REAL_IDS or set(row_counts(tests)) != TEST_IDS:
            raise RuntimeError('Wrong document identifiers in one of the splits')
        print('PASS: Split source | real corpus: 1,986 | tests: 202', flush=True)

        output = {}
        for label, input_table in (('yhct_main', main), ('test_only', tests)):
            uri = destinations[label]
            print('WRITE:', label, '=>', uri, flush=True)
            write_deltalake(uri, input_table, mode='error', storage_options=opts)
            stored_dt = DeltaTable(uri, storage_options=opts)
            stored = stored_dt.to_pyarrow_table()
            assert stored_dt.version() == 0, f'{label}: new table version is not 0'
            assert stored.schema.equals(input_table.schema), f'{label}: schema mismatch'
            assert stored.num_rows == input_table.num_rows, f'{label}: record count mismatch'
            assert row_counts(stored) == row_counts(input_table), f'{label}: per-document counts mismatch'
            original_sha = dataset_fingerprint(input_table)
            stored_sha = dataset_fingerprint(stored)
            if original_sha != stored_sha:
                raise RuntimeError(f'{label}: SHA-256 data fingerprint mismatch. Do not promote.')
            output[label] = {
                'uri': uri, 'delta_version': stored_dt.version(),
                'row_count': stored.num_rows, 'per_document': row_counts(stored),
                'data_fingerprint_sha256': stored_sha,
            }
            print(f'PASS: {label} | rows={stored.num_rows} | v0 | SHA-256 match', flush=True)

        assert output['yhct_main']['row_count'] + output['test_only']['row_count'] == table.num_rows
        evidence_dir = Path('reports/evidence/02_lakehouse')
        evidence_dir.mkdir(parents=True, exist_ok=True)
        evidence_file = evidence_dir / f'bronze_v2_staging_{run_id}.json'
        evidence_file.write_text(json.dumps({
            'status': 'PASS', 'timestamp_utc': datetime.now(timezone.utc).isoformat(),
            'source_path': str(SOURCE_PATH), 'source_version': source.version(),
            'source_rows': table.num_rows, 'source_counts': row_counts(table),
            'source_schema': str(table.schema), 'targets': output,
            'notes': [
                'Staging data only, not yet promoted to canonical production paths.',
                'Migration creates new v0 tables; source v7 transaction history is not copied.',
                'Existing Bronze Delta, source PDFs and original MinIO bucket are unmodified.',
                'No production writer concurrency tested yet.',
            ],
        }, ensure_ascii=False, indent=2), encoding='utf-8')
        print('=' * 74)
        print('BRONZE V2 STAGING MIGRATION: PASS')
        print('Evidence:', evidence_file)
        print('Open MinIO console -> lakehouse-v2-dev -> bronze/staging')
        return 0
    except Exception:
        print('=' * 74)
        print('BRONZE V2 STAGING MIGRATION: FAIL')
        print('Some new staging objects may exist, but existing tables were not overwritten.')
        print('Do not retry by deleting data or enabling unsafe rename.')
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
