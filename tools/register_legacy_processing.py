
import uuid

from psycopg.rows import dict_row

from api.database import open_connection
from tools.validate_legacy_silver import (
    TARGETS,
    TABLE_PATH,
    validate_document,
)

from deltalake import DeltaTable


STAGES = [
    (
        "bronze_ingested",
        "Legacy migration: Bronze data previously ingested; "
        "confirmed against existing Silver data.",
    ),
    (
        "silver_cleaned",
        "Legacy migration: existing Silver Delta verified; "
        "no reprocessing performed.",
    ),
    (
        "quality_checked",
        "Legacy structural QA passed: non-empty passages, "
        "unique pages, correct manifest and evaluation pages. "
        "OCR/medical correctness not fully validated.",
    ),
]


def get_legacy_run_id(document_id, version):
    """
    Deterministic run_id để chạy lại
    không tạo một processing run mới.
    """
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"yhct:legacy:{document_id}:{version}",
        )
    )


def main():

    print("=" * 65)
    print("LEGACY PROCESSING REGISTRATION")
    print("=" * 65)

    # 1. Kiểm tra lại Silver trước khi ghi log
    df = DeltaTable(TABLE_PATH).to_pandas()

    for document_id, config in TARGETS.items():

        if not validate_document(
            df,
            document_id,
            config,
        ):
            raise RuntimeError(
                f"{document_id}: structural QA failed."
            )

    # 2. Ghi processing history trong transaction
    with open_connection() as conn:

        with conn.cursor(
            row_factory=dict_row
        ) as cur:

            for document_id in TARGETS:

                version = "v1.0"

                run_id = get_legacy_run_id(
                    document_id,
                    version,
                )

                print()
                print("-" * 65)
                print("Document:", document_id)
                print("Version:", version)
                print("Run ID:", run_id)

                # Bảo đảm document và version đã đăng ký
                cur.execute(
                    """
                    SELECT d.document_id
                    FROM yhct_gold.document d
                    JOIN yhct_ops.document_version_history v
                      ON v.document_id = d.document_id
                    WHERE d.document_id = %s
                      AND d.version = %s
                      AND v.version = %s
                    FOR UPDATE OF d
                    """,
                    (document_id, version, version),
                )

                if cur.fetchone() is None:
                    raise RuntimeError(
                        f"{document_id}: thiếu document/version."
                    )

                for stage, detail in STAGES:

                    cur.execute(
                        """
                        SELECT log_id
                        FROM yhct_ops.document_processing_log
                        WHERE document_id = %s
                          AND version = %s
                          AND run_id = %s
                          AND stage = %s
                        LIMIT 1
                        """,
                        (
                            document_id,
                            version,
                            run_id,
                            stage,
                        ),
                    )

                    if cur.fetchone():
                        print(stage, "→ ALREADY_EXISTS")
                        continue

                    cur.execute(
                        """
                        INSERT INTO
                            yhct_ops.document_processing_log
                        (
                            document_id,
                            run_id,
                            version,
                            stage,
                            status_detail,
                            processed_by
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (
                            document_id,
                            run_id,
                            version,
                            stage,
                            detail,
                            "legacy_migration",
                        ),
                    )

                    print(stage, "→ REGISTERED")

    print()
    print("=" * 65)
    print("LEGACY PROCESSING REGISTRATION: PASS")
    print("=" * 65)


if __name__ == "__main__":
    main()
