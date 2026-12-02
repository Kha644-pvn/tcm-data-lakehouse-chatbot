from fastapi import APIRouter

from deltalake import DeltaTable

from api.database import open_connection

from api.services.manifest_service import (
    find_by_source_id,
)


router = APIRouter(
    prefix="/handoff",
    tags=["handoff"],
)


SILVER_PATH = (
    r".\delta-tables\silver_cleaned"
)


@router.get("/rag-ready")
def get_rag_ready_documents():
    """
    Trả về tất cả document/version
    đã từng đạt stage = rag_ready.

    Dùng làm contract bàn giao
    từ Data Lakehouse sang RAG pipeline.
    """

    # ========================================================
    # 1. GET UNIQUE RAG-READY DOCUMENT/VERSION
    # ========================================================

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT DISTINCT ON (
                    l.document_id,
                    l.version
                )
                    l.document_id,
                    d.title,
                    l.version,
                    l.run_id,
                    l.created_at AS rag_ready_at

                FROM
                    yhct_ops.document_processing_log l

                JOIN
                    yhct_gold.document d
                    ON d.document_id = l.document_id

                WHERE
                    l.stage = 'rag_ready'

                ORDER BY
                    l.document_id,
                    l.version,
                    l.created_at DESC,
                    l.log_id DESC
                """
            )

            rows = cur.fetchall()

    # ========================================================
    # 2. LOAD SILVER ONCE
    # ========================================================

    silver = DeltaTable(
        SILVER_PATH
    ).to_pandas(
        columns=[
            "document_id",
            "manifest_id",
        ]
    )

    results = []

    # ========================================================
    # 3. ENRICH EACH RAG-READY VERSION
    # ========================================================

    for row in rows:

        document_id = row[0]
        title = row[1]
        version = row[2]
        run_id = row[3]
        rag_ready_at = row[4]

        # ----------------------------------------------------
        # Manifest của đúng version
        # ----------------------------------------------------

        manifest_rows = (
            find_by_source_id(
                document_id
            )
        )

        matches = [
            item
            for item in manifest_rows
            if item["version"] == version
        ]

        # Nếu metadata không xác định duy nhất,
        # không đưa version lỗi vào handoff.
        if len(matches) != 1:
            continue

        manifest = matches[0]

        manifest_id = (
            manifest["manifest_id"]
        )

        # ----------------------------------------------------
        # Đếm Silver passages
        # ----------------------------------------------------

        silver_batch = silver[
            (
                silver["document_id"]
                .astype(str)
                == str(document_id)
            )
            &
            (
                silver["manifest_id"]
                .astype(str)
                == str(manifest_id)
            )
        ]

        passage_count = len(
            silver_batch
        )

        # rag_ready mà không có Silver
        # là trạng thái không hợp lệ để handoff.
        if passage_count == 0:
            continue

        results.append(
            {
                "document_id":
                    document_id,

                "title":
                    title,

                "version":
                    version,

                "manifest_id":
                    manifest_id,

                "file_name":
                    manifest["file_name"],

                "license_status":
                    manifest[
                        "license_status"
                    ],

                "run_id":
                    run_id,

                "rag_ready_at":
                    rag_ready_at,

                "silver_passage_count":
                    passage_count,

                "silver_passages_endpoint":
                    (
                        f"/sources/"
                        f"{document_id}/"
                        f"silver-passages"
                        f"?version={version}"
                    ),
            }
        )

    return {
        "rag_ready_count":
            len(results),

        "documents":
            results,
    }