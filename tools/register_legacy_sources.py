
import csv
import re
from pathlib import Path

from psycopg.rows import dict_row
from api.database import open_connection

MANIFEST_PATH = Path(
    "bronze/_manifest/data_manifest_v1.csv"
)

TARGET_DOCUMENTS = {
    "SRC-05": "MF-0006",
    "SRC-06": "MF-0007",
}


def load_legacy_metadata():
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            f"Không tìm thấy {MANIFEST_PATH}"
        )

    with MANIFEST_PATH.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as f:
        rows = list(csv.DictReader(f))

    metadata = {}

    for document_id, expected_manifest in (
        TARGET_DOCUMENTS.items()
    ):
        matches = [
            row for row in rows
            if row["source_id"].strip() == document_id
        ]

        if len(matches) != 1:
            raise RuntimeError(
                f"{document_id}: cần đúng 1 "
                f"manifest row, tìm thấy {len(matches)}"
            )

        row = matches[0]

        if row["manifest_id"] != expected_manifest:
            raise RuntimeError(
                f"{document_id}: manifest_id không khớp"
            )

        if row["version"] != "v1.0":
            raise RuntimeError(
                f"{document_id}: version không phải v1.0"
            )

        sha = row["file_hash_sha256"].strip().lower()

        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise RuntimeError(
                f"{document_id}: SHA-256 không hợp lệ"
            )

        metadata[document_id] = {
            "document_id": document_id,
            "version": row["version"],
            "file_name": row["file_name"],
            "file_hash_sha256": sha,
            "file_size_bytes": int(
                row["file_size_bytes"]
            ),
            "storage_path": row["storage_path"],
            "changed_note": (
                "Legacy Silver registration; "
                f"original manifest={expected_manifest}; "
                "no OCR or Silver reprocessing"
            ),
        }

    return metadata



def register_legacy_sources():
    metadata = load_legacy_metadata()

    # psycopg quản lý transaction bằng context manager.
    # Nếu xảy ra exception, transaction sẽ rollback.
    with open_connection() as conn:

        with conn.cursor(row_factory=dict_row) as cur:

            for document_id, values in metadata.items():

                print()
                print("=" * 60)
                print("Document:", document_id)

                # 1. Kiểm tra Gold document
                cur.execute(
                    """
                    SELECT document_id, source_id, version
                    FROM yhct_gold.document
                    WHERE document_id = %s
                    FOR UPDATE
                    """,
                    (document_id,),
                )

                document = cur.fetchone()

                if document is None:
                    raise RuntimeError(
                        f"{document_id}: chưa có Gold document"
                    )

                if document["source_id"] != document_id:
                    raise RuntimeError(
                        f"{document_id}: source_id không khớp"
                    )

                if document["version"] != values["version"]:
                    raise RuntimeError(
                        f"{document_id}: Gold version không khớp"
                    )

                # 2. Kiểm tra version hoặc hash đã tồn tại
                cur.execute(
                    """
                    SELECT
                        version,
                        file_name,
                        file_hash_sha256,
                        file_size_bytes,
                        storage_path
                    FROM yhct_ops.document_version_history
                    WHERE document_id = %s
                      AND (
                          version = %s
                          OR file_hash_sha256 = %s
                      )
                    """,
                    (
                        document_id,
                        values["version"],
                        values["file_hash_sha256"],
                    ),
                )

                existing = cur.fetchall()

                if existing:
                    if len(existing) != 1 or any(
                        existing[0][key] != values[key]
                        for key in (
                            "version",
                            "file_name",
                            "file_hash_sha256",
                            "file_size_bytes",
                            "storage_path",
                        )
                    ):
                        raise RuntimeError(
                            f"{document_id}: version/hash conflict"
                        )

                    print("Status: ALREADY_REGISTERED")
                    continue

                # 3. Đăng ký phiên bản
                cur.execute(
                    """
                    INSERT INTO
                        yhct_ops.document_version_history
                    (
                        document_id,
                        version,
                        file_name,
                        file_hash_sha256,
                        file_size_bytes,
                        storage_path,
                        changed_note
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s
                    )
                    """,
                    (
                        values["document_id"],
                        values["version"],
                        values["file_name"],
                        values["file_hash_sha256"],
                        values["file_size_bytes"],
                        values["storage_path"],
                        values["changed_note"],
                    ),
                )

                print("Version:", values["version"])
                print("Status: REGISTERED")

    print()
    print("=" * 60)
    print("LEGACY VERSION REGISTRATION: PASS")
    print("=" * 60)

if __name__ == "__main__":
    register_legacy_sources()
