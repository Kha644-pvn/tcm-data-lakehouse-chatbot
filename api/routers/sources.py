from fastapi import (
    APIRouter,
    HTTPException,
    Query,
)

from deltalake import DeltaTable

import hashlib

from api.database import open_connection
from api.routers.source_scope import require_active_source

from api.services.manifest_service import (
    find_by_source_id,
)


router = APIRouter(
    prefix="/sources",
    tags=["sources"],
)


SILVER_PATH = (
    r".\delta-tables\silver_cleaned"
)

def build_passage_id(
    *,
    manifest_id: str,
    page_or_section: str,
    cleaned_text: str,
) -> str:
    """
    Sinh ID ổn định cho một Silver passage
    mà không cần thay đổi schema Delta.
    """

    payload = (
        f"{manifest_id}|"
        f"{page_or_section}|"
        f"{cleaned_text}"
    )

    digest = hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()

    return (
        "PSG-"
        + digest[:24]
    )


# ============================================================
# SILVER PASSAGES FOR RAG
# ============================================================

@router.get(
    "/{document_id}/silver-passages"
)
def get_silver_passages(
    document_id: str,

    version: str | None = Query(
        default=None,
        description=(
            "Version cần lấy. "
            "Nếu bỏ trống sẽ dùng version hiện tại."
        ),
    ),
):
    """
    Trả về Silver passages của đúng
    document/version đã RAG ready.
    """

    document_id = require_active_source(document_id)

    # ========================================================
    # 1. GET CURRENT DOCUMENT
    # ========================================================

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    document_id,
                    title,
                    version
                FROM
                    yhct_gold.document
                WHERE
                    document_id = %s
                """,
                (
                    document_id,
                ),
            )

            document = cur.fetchone()

            if document is None:

                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Không tìm thấy "
                        f"{document_id}"
                    ),
                )

    current_version = (
        document[2]
    )

    target_version = (
        version.strip()
        if version
        else current_version
    )

    # ========================================================
    # 2. CHECK VERSION EXISTS
    # ========================================================

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    version
                FROM
                    yhct_ops.document_version_history
                WHERE
                    document_id = %s
                    AND version = %s
                LIMIT 1
                """,
                (
                    document_id,
                    target_version,
                ),
            )

            version_row = (
                cur.fetchone()
            )

    if version_row is None:

        raise HTTPException(
            status_code=404,
            detail=(
                f"Không tìm thấy version "
                f"{target_version} của "
                f"{document_id}"
            ),
        )

    # ========================================================
    # 3. CHECK RAG READY
    # ========================================================

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    run_id,
                    created_at
                FROM
                    yhct_ops.document_processing_log
                WHERE
                    document_id = %s
                    AND version = %s
                    AND stage = 'rag_ready'
                ORDER BY
                    created_at DESC,
                    log_id DESC
                LIMIT 1
                """,
                (
                    document_id,
                    target_version,
                ),
            )

            rag_ready_row = (
                cur.fetchone()
            )

    if rag_ready_row is None:

        raise HTTPException(
            status_code=409,
            detail=(
                f"{document_id} "
                f"{target_version} "
                "chưa đạt trạng thái rag_ready."
            ),
        )

    # ========================================================
    # 4. FIND MANIFEST
    # ========================================================

    manifest_rows = (
        find_by_source_id(
            document_id
        )
    )

    matches = [
        row
        for row in manifest_rows
        if row["version"]
        == target_version
    ]

    if len(matches) != 1:

        raise HTTPException(
            status_code=500,
            detail=(
                "Không xác định được duy nhất "
                f"manifest cho "
                f"{document_id} "
                f"{target_version}."
            ),
        )

    manifest = matches[0]

    manifest_id = (
        manifest["manifest_id"]
    )

    # ========================================================
    # 5. READ SILVER
    # ========================================================

    silver = DeltaTable(
        SILVER_PATH
    ).to_pandas()

    passages = silver[
        (
            silver["document_id"]
            .astype(str)
            == document_id
        )
        &
        (
            silver["manifest_id"]
            .astype(str)
            == str(manifest_id)
        )
    ].copy()

    if passages.empty:

        raise HTTPException(
            status_code=404,
            detail=(
                "Không tìm thấy Silver passages "
                f"cho {document_id} "
                f"{target_version}."
            ),
        )

    # Đảm bảo thứ tự response ổn định.
    passages = passages.reset_index(
        drop=True
    )

    # ========================================================
    # 6. RESPONSE
    # ========================================================

    return {
        "document_id":
            document_id,

        "title":
            document[1],

        "version":
            target_version,

        "manifest_id":
            manifest_id,

        "file_name":
            manifest["file_name"],

        "source_url":
            manifest["source_url"],

        "license_status":
            manifest["license_status"],

        "rag_ready":
            True,

        "rag_ready_run_id":
            rag_ready_row[0],

        "passage_count":
            len(passages),

        "passages": [
    {
        "passage_index":
            index + 1,

        "passage_id":
            build_passage_id(
                manifest_id=str(
                    row["manifest_id"]
                ),
                page_or_section=str(
                    row["page_or_section"]
                ),
                cleaned_text=str(
                    row["cleaned_text"]
                ),
            ),

        "document_id":
            row["document_id"],

        "manifest_id":
            row["manifest_id"],

        "file_name":
            row["file_name"],

        "page_or_section":
            row["page_or_section"],

        "cleaned_text":
            row["cleaned_text"],
    }
    for index, row
    in passages.iterrows()
],
    }

@router.get(
    "/{document_id}/traceability/{passage_id}"
)
def get_passage_traceability(
    document_id: str,
    passage_id: str,
    version: str | None = Query(
        default=None,
        description=(
            "Version cần truy vết. "
            "Nếu bỏ trống dùng version hiện tại."
        ),
    ),
):
    """
    Truy vết một Silver passage về:
    document -> version -> manifest ->
    file -> page/section -> hash -> MinIO.
    """

    document_id = require_active_source(document_id)

    passage_id = (
        passage_id
        .strip()
        .upper()
    )

    # ========================================================
    # 1. DOCUMENT + CURRENT VERSION
    # ========================================================

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    document_id,
                    title,
                    version
                FROM
                    yhct_gold.document
                WHERE
                    document_id = %s
                """,
                (
                    document_id,
                ),
            )

            document = (
                cur.fetchone()
            )

    if document is None:

        raise HTTPException(
            status_code=404,
            detail=(
                f"Không tìm thấy "
                f"{document_id}"
            ),
        )

    current_version = (
        document[2]
    )

    target_version = (
        version.strip()
        if version
        else current_version
    )

    # ========================================================
    # 2. VERSION HISTORY
    # ========================================================

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    version,
                    file_name,
                    file_hash_sha256,
                    file_size_bytes,
                    storage_path,
                    changed_note,
                    created_at
                FROM
                    yhct_ops.document_version_history
                WHERE
                    document_id = %s
                    AND version = %s
                LIMIT 1
                """,
                (
                    document_id,
                    target_version,
                ),
            )

            version_row = (
                cur.fetchone()
            )

    if version_row is None:

        raise HTTPException(
            status_code=404,
            detail=(
                f"Không tìm thấy version "
                f"{target_version} của "
                f"{document_id}"
            ),
        )

    # ========================================================
    # 3. MANIFEST
    # ========================================================

    manifest_rows = (
        find_by_source_id(
            document_id
        )
    )

    matches = [
        row
        for row in manifest_rows
        if row["version"]
        == target_version
    ]

    if len(matches) != 1:

        raise HTTPException(
            status_code=500,
            detail=(
                "Không xác định được duy nhất "
                f"manifest cho "
                f"{document_id} "
                f"{target_version}."
            ),
        )

    manifest = matches[0]

    manifest_id = (
        manifest["manifest_id"]
    )

    # ========================================================
    # 4. SILVER PASSAGES
    # ========================================================

    silver = DeltaTable(
        SILVER_PATH
    ).to_pandas()

    batch = silver[
        (
            silver["document_id"]
            .astype(str)
            == document_id
        )
        &
        (
            silver["manifest_id"]
            .astype(str)
            == str(manifest_id)
        )
    ].copy()

    if batch.empty:

        raise HTTPException(
            status_code=404,
            detail=(
                "Không tìm thấy Silver passages "
                f"cho {document_id} "
                f"{target_version}."
            ),
        )

    # ========================================================
    # 5. FIND PASSAGE BY DETERMINISTIC ID
    # ========================================================

    matched_passage = None

    for _, row in batch.iterrows():

        current_passage_id = (
            build_passage_id(
                manifest_id=str(
                    row["manifest_id"]
                ),
                page_or_section=str(
                    row["page_or_section"]
                ),
                cleaned_text=str(
                    row["cleaned_text"]
                ),
            )
        )

        if (
            current_passage_id.upper()
            == passage_id
        ):

            matched_passage = row
            break

    if matched_passage is None:

        raise HTTPException(
            status_code=404,
            detail=(
                f"Không tìm thấy passage "
                f"{passage_id} trong "
                f"{document_id} "
                f"{target_version}."
            ),
        )

    # ========================================================
    # 6. RESPONSE
    # ========================================================

    return {
        "passage": {
            "passage_id":
                passage_id,

            "document_id":
                document_id,

            "manifest_id":
                manifest_id,

            "version":
                target_version,

            "page_or_section":
                matched_passage[
                    "page_or_section"
                ],

            "cleaned_text":
                matched_passage[
                    "cleaned_text"
                ],
        },

        "document": {
            "document_id":
                document[0],

            "title":
                document[1],
        },

        "source": {
            "file_name":
                version_row[1],

            "source_url":
                manifest["source_url"],

            "license_status":
                manifest["license_status"],
        },

        "integrity": {
            "file_hash_sha256":
                version_row[2],

            "file_size_bytes":
                version_row[3],
        },

        "storage": {
            "storage_path":
                version_row[4],

            "bucket":
                "bronze",
        },

        "version_history": {
            "changed_note":
                version_row[5],

            "created_at":
                version_row[6],
        },
    }
