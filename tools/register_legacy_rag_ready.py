
from deltalake import DeltaTable
from psycopg.rows import dict_row

from api.database import open_connection
from api.routers.sources import find_by_source_id

from tools.register_legacy_processing import (
    get_legacy_run_id,
)
from tools.validate_legacy_silver import (
    TABLE_PATH,
    TARGETS,
    validate_document,
)


VERSION = "v1.0"

STAGES = [
    (
        "silver_qa_passed",
        "Legacy Silver structural QA PASS. "
        "OCR and medical correctness not fully verified. "
        "Restricted to internal research prototype.",
    ),
    (
        "rag_ready",
        "Legacy source ready for internal RAG indexing. "
        "Manifest license review still pending. "
        "Not approved for public deployment.",
    ),
]


def main():

    print("=" * 65)
    print("LEGACY RAG READY REGISTRATION")
    print("=" * 65)

    # 1. Verify existing Silver
    df = DeltaTable(TABLE_PATH).to_pandas()

    for document_id, config in TARGETS.items():

        if not validate_document(
            df, document_id, config
        ):
            raise RuntimeError(
                f"{document_id}: Silver QA FAILED"
            )

        # Verify manifest registry
        matches = [
            row
            for row in find_by_source_id(document_id)
            if row["version"] == VERSION
        ]

        if len(matches) != 1:
            raise RuntimeError(
                f"{document_id}: invalid manifest lookup"
            )

        manifest = matches[0]

        if (
            manifest["manifest_id"]
            != config["manifest_id"]
        ):
            raise RuntimeError(
                f"{document_id}: manifest mismatch"
            )

        # Restrict this migration to reviewed metadata
        if manifest.get("status") not in (
            "pending_license_review",
            "verified",
        ):
            raise RuntimeError(
                f"{document_id}: unexpected source status"
            )

    # 2. Register operational stages
    with open_connection() as conn:

        with conn.cursor(row_factory=dict_row) as cur:

            for document_id, config in TARGETS.items():

                run_id = get_legacy_run_id(
                    document_id, VERSION
                )

                print()
                print("-" * 65)
                print("Document:", document_id)
                print("Version:", VERSION)
                print("Run ID:", run_id)

                # Lock document to serialize migration
                cur.execute(
                    """
                    SELECT document_id
                    FROM yhct_gold.document
                    WHERE document_id = %s
                    FOR UPDATE
                    """,
                    (document_id,),
                )

                if cur.fetchone() is None:
                    raise RuntimeError(
                        f"{document_id}: document missing"
                    )

                # Verify earlier migration stages
                cur.execute(
                    """
                    SELECT DISTINCT stage
                    FROM yhct_ops.document_processing_log
                    WHERE document_id = %s
                      AND version = %s
                      AND run_id = %s
                    """,
                    (document_id, VERSION, run_id),
                )

                existing_stages = {
                    row["stage"]
                    for row in cur.fetchall()
                }

                required = {
                    "bronze_ingested",
                    "silver_cleaned",
                    "quality_checked",
                }

                if not required.issubset(existing_stages):
                    raise RuntimeError(
                        f"{document_id}: missing previous "
                        f"stages {required - existing_stages}"
                    )

                # Verify registered file/version
                cur.execute(
                    """
                    SELECT v.file_name, v.file_hash_sha256
                    FROM yhct_ops.document_version_history v
                    WHERE v.document_id = %s
                      AND v.version = %s
                    """,
                    (document_id, VERSION),
                )

                version_row = cur.fetchone()

                if version_row is None:
                    raise RuntimeError(
                        f"{document_id}: version missing"
                    )

                manifest = [
                    r for r in find_by_source_id(document_id)
                    if r["version"] == VERSION
                ][0]

                if (
                    version_row["file_name"]
                    != manifest["file_name"]
                    or
                    version_row["file_hash_sha256"].lower()
                    != manifest["file_hash_sha256"].lower()
                ):
                    raise RuntimeError(
                        f"{document_id}: version/manifest mismatch"
                    )

                for stage, detail in STAGES:

                    if stage in existing_stages:
                        print(stage, "-> ALREADY_EXISTS")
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
                            VERSION,
                            stage,
                            detail,
                            "legacy_migration",
                        ),
                    )

                    existing_stages.add(stage)

                    print(stage, "-> REGISTERED")

    print()
    print("=" * 65)
    print("LEGACY RAG REGISTRATION: PASS")
    print("=" * 65)


if __name__ == "__main__":
    main()
