from pathlib import Path
import re
import uuid

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    UploadFile,
)

from api.database import open_connection
from api.routers.source_scope import require_active_source

from api.services.manifest_service import (
    append_manifest_row,
    find_by_hash,
    remove_manifest_row,
    retired_source_ids,
)

from api.services.minio_service import (
    remove_object,
    upload_bytes,
)

from api.services.version_service import (
    classify_upload,
    sha256_bytes,
)


router = APIRouter(
    prefix="/documents",
    tags=["documents"],
)


# ============================================================
# DATABASE HELPERS
# ============================================================

def document_exists(
    conn,
    document_id: str,
) -> bool:

    with conn.cursor() as cur:

        cur.execute(
            """
            SELECT 1
            FROM yhct_gold.document
            WHERE document_id = %s
            LIMIT 1
            """,
            (document_id,),
        )

        return (
            cur.fetchone()
            is not None
        )


def insert_processing_log(
    conn,
    *,
    document_id: str,
    run_id: str,
    version: str,
    stage: str,
    detail: str,
):

    with conn.cursor() as cur:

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
            VALUES (
                %s,
                %s,
                %s,
                %s,
                %s,
                'api'
            )
            """,
            (
                document_id,
                run_id,
                version,
                stage,
                detail,
            ),
        )


# ============================================================
# UPLOAD ENDPOINT
# ============================================================

@router.post("/upload")
async def upload_document(

    file: UploadFile = File(...),

    document_id: str = Form(...),

    title: str = Form(...),

    author_org: str = Form(...),

    publish_year: int | None = Form(None),

    doc_type: str = Form(...),

    license: str = Form(...),

    license_status: str = Form(
        "pending_license_review"
    ),

    source_url: str = Form(""),

):

    # --------------------------------------------------------
    # 1. Validate document_id
    # --------------------------------------------------------

    document_id = require_active_source(document_id)

    if not re.fullmatch(
        r"SRC-\d{2,}",
        document_id,
    ):

        raise HTTPException(
            status_code=400,
            detail=(
                "document_id phải có dạng "
                "SRC-10, SRC-11, ..."
            ),
        )

    # --------------------------------------------------------
    # 2. Validate file name / extension
    # --------------------------------------------------------

    file_name = Path(
        file.filename or ""
    ).name

    if not file_name:

        raise HTTPException(
            status_code=400,
            detail="Tên file không hợp lệ.",
        )

    if (
        Path(file_name)
        .suffix
        .lower()
        != ".pdf"
    ):

        raise HTTPException(
            status_code=400,
            detail=(
                "API v1 hiện chỉ hỗ trợ PDF."
            ),
        )

    # --------------------------------------------------------
    # 3. Read file
    # --------------------------------------------------------

    content = await file.read()

    if not content:

        raise HTTPException(
            status_code=400,
            detail="File rỗng.",
        )

    # --------------------------------------------------------
    # 4. SHA-256
    # --------------------------------------------------------

    file_hash = sha256_bytes(
        content
    )
    if any(row["status"] == "retired" for row in find_by_hash(file_hash)):
        raise HTTPException(status_code=409, detail="PDF thuộc một nguồn đã được rút khỏi tập tài liệu.")

    # --------------------------------------------------------
    # 5. Classify:
    #    NEW / DUPLICATE / NEW_VERSION
    # --------------------------------------------------------

    with open_connection() as conn:

        classification = classify_upload(
            conn,
            document_id,
            file_hash,
        )

        exists = document_exists(
            conn,
            document_id,
        )

    action = classification[
        "action"
    ]

    version = classification[
        "version"
    ]

    # --------------------------------------------------------
    # Guard:
    # document có trong Gold nhưng chưa có version history.
    #
    # Trường hợp này có thể xảy ra với SRC-01 -> SRC-09
    # vì chúng được tạo trước khi API tuần 4 ra đời.
    # --------------------------------------------------------

    if (
        action == "NEW"
        and exists
    ):

        raise HTTPException(
            status_code=409,
            detail=(
                f"{document_id} đã tồn tại "
                "trong yhct_gold.document "
                "nhưng chưa có version history. "
                "Không upload đè."
            ),
        )

    # --------------------------------------------------------
    # DUPLICATE
    # --------------------------------------------------------

    if action == "DUPLICATE":

        return {
            "document_id":
                document_id,

            "action":
                "DUPLICATE",

            "version":
                version,

            "sha256":
                file_hash,

            "message":
                (
                    "File giống hệt version "
                    "gần nhất. Không upload lại."
                ),
        }

    # --------------------------------------------------------
    # 6. Build MinIO path
    # --------------------------------------------------------

    object_name = (
        f"yhct-corpus/api/"
        f"{document_id}/"
        f"{version}/"
        f"{file_name}"
    )

    # Đây là đường dẫn nguồn trong manifest và kho mã.
    manifest_storage_path = (
        f"bronze/"
        f"{object_name}"
    )

    run_id = str(
        uuid.uuid4()
    )

    manifest_id = None

    # ========================================================
    # 7. Upload MinIO
    # ========================================================

    try:

        upload_bytes(
            object_name,
            content,
            "application/pdf",
        )

    except Exception as exc:

        raise HTTPException(
            status_code=500,
            detail=(
                "Upload MinIO thất bại: "
                f"{exc}"
            ),
        )

    # ========================================================
    # 8. Append manifest
    # ========================================================

    try:

        manifest_row = (
            append_manifest_row(
                file_name=file_name,

                source_id=document_id,

                source_url=source_url,

                license_status=
                    license_status,

                file_hash_sha256=
                    file_hash,

                file_size_bytes=
                    len(content),

                storage_path=
                    manifest_storage_path,

                version=version,

                status="uploaded",

                downloaded_by="api",

                dataset_group=
                    "yhct-corpus",
            )
        )

        manifest_id = manifest_row[
            "manifest_id"
        ]

    except Exception as exc:

        # rollback MinIO
        try:

            remove_object(
                object_name
            )

        except Exception:

            pass

        raise HTTPException(
            status_code=500,
            detail=(
                "Ghi manifest thất bại: "
                f"{exc}"
            ),
        )

    # ========================================================
    # 9. PostgreSQL transaction
    # ========================================================

    try:

        with open_connection() as conn:

            with conn.cursor() as cur:

                # --------------------------------------------
                # NEW document
                # --------------------------------------------

                if action == "NEW":

                    cur.execute(
                        """
                        INSERT INTO
                            yhct_gold.document
                        (
                            document_id,
                            title,
                            source_id,
                            author_org,
                            publish_year,
                            doc_type,
                            license,
                            version,
                            created_at,
                            updated_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s,
                            NOW(), NOW()
                        )
                        """,
                        (
                            document_id,
                            title,
                            document_id,
                            author_org,
                            publish_year,
                            doc_type,
                            license,
                            version,
                        ),
                    )

                # --------------------------------------------
                # NEW VERSION
                # --------------------------------------------

                elif action == "NEW_VERSION":

                    cur.execute(
                        """
                        UPDATE yhct_gold.document
                        SET
                            title = %s,
                            author_org = %s,
                            publish_year = %s,
                            doc_type = %s,
                            license = %s,
                            version = %s,
                            updated_at = NOW()
                        WHERE document_id = %s
                        """,
                        (
                            title,
                            author_org,
                            publish_year,
                            doc_type,
                            license,
                            version,
                            document_id,
                        ),
                    )

                # --------------------------------------------
                # VERSION HISTORY
                # --------------------------------------------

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
                        %s, %s, %s, %s,
                        %s, %s, %s
                    )
                    """,
                    (
                        document_id,
                        version,
                        file_name,
                        file_hash,
                        len(content),
                        manifest_storage_path,
                        (
                            "Initial API upload"
                            if action == "NEW"
                            else
                            "New version uploaded via API"
                        ),
                    ),
                )

            # --------------------------------------------
            # PROCESSING LOG
            # --------------------------------------------

            insert_processing_log(
                conn,

                document_id=
                    document_id,

                run_id=
                    run_id,

                version=
                    version,

                stage=
                    "uploaded",

                detail=(
                    "File đã lưu vào "
                    "MinIO Bronze và manifest."
                ),
            )

            conn.commit()

    except Exception as exc:

        # ----------------------------------------------------
        # Rollback external artifacts
        # ----------------------------------------------------

        if manifest_id:

            try:

                remove_manifest_row(
                    manifest_id
                )

            except Exception:

                pass

        try:

            remove_object(
                object_name
            )

        except Exception:

            pass

        raise HTTPException(
            status_code=500,
            detail=(
                "Ghi PostgreSQL thất bại: "
                f"{exc}"
            ),
        )

    # ========================================================
    # 10. SUCCESS
    # ========================================================

    return {
        "document_id":
            document_id,

        "action":
            action,

        "version":
            version,

        "run_id":
            run_id,

        "file_name":
            file_name,

        "sha256":
            file_hash,

        "size_bytes":
            len(content),

        "storage_path":
            manifest_storage_path,

        "manifest_id":
            manifest_id,

        "stage":
            "uploaded",
    }
@router.get("")
def list_documents(
    stage: str | None = None,
):
    """
    Danh sách tài liệu và trạng thái xử lý
    hiện tại của version mới nhất.
    """

    query = """
        SELECT
            d.document_id,
            d.title,
            d.source_id,
            d.author_org,
            d.publish_year,
            d.doc_type,
            d.license,
            d.version,

            latest.stage
                AS current_stage,

            latest.run_id
                AS current_run_id,

            latest.status_detail
                AS current_status_detail,

            latest.created_at
                AS current_stage_at

        FROM yhct_gold.document d

        LEFT JOIN LATERAL (

            SELECT
                l.stage,
                l.run_id,
                l.status_detail,
                l.created_at,
                l.log_id

            FROM
                yhct_ops.document_processing_log l

            WHERE
                l.document_id
                    = d.document_id

                AND l.version
                    = d.version

            ORDER BY
                l.created_at DESC,
                l.log_id DESC

            LIMIT 1

        ) latest ON TRUE
    """

    params = []

    if stage:

        query += """
            WHERE latest.stage = %s
        """

        params.append(
            stage
        )

    query += """
        ORDER BY d.document_id
    """

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                query,
                tuple(params),
            )

            rows = cur.fetchall()

    retired = retired_source_ids()
    return [
        {
            "document_id":
                row[0],

            "title":
                row[1],

            "source_id":
                row[2],

            "author_org":
                row[3],

            "publish_year":
                row[4],

            "doc_type":
                row[5],

            "license":
                row[6],

            "version":
                row[7],

            "current_stage":
                row[8],

            "current_run_id":
                row[9],

            "current_status_detail":
                row[10],

            "current_stage_at":
                row[11],
        }
        for row in rows
        if row[0] not in retired and row[2] not in retired
    ]

@router.get("/{document_id}/versions")
def get_document_versions(
    document_id: str,
):
    """
    Trả về toàn bộ lịch sử version
    của một document.
    """

    document_id = require_active_source(document_id)

    with open_connection() as conn:

        with conn.cursor() as cur:

            # --------------------------------------------
            # Kiểm tra document tồn tại
            # --------------------------------------------

            cur.execute(
                """
                SELECT
                    document_id,
                    title,
                    version
                FROM yhct_gold.document
                WHERE document_id = %s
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

            # --------------------------------------------
            # Version history
            # --------------------------------------------

            cur.execute(
                """
                SELECT
                    version_id,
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
                ORDER BY
                    version_id ASC
                """,
                (
                    document_id,
                ),
            )

            rows = cur.fetchall()

    return {
        "document_id":
            document[0],

        "title":
            document[1],

        "current_version":
            document[2],

        "version_count":
            len(rows),

        "versions": [
            {
                "version_id":
                    row[0],

                "version":
                    row[1],

                "file_name":
                    row[2],

                "file_hash_sha256":
                    row[3],

                "file_size_bytes":
                    row[4],

                "storage_path":
                    row[5],

                "changed_note":
                    row[6],

                "created_at":
                    row[7],
            }
            for row in rows
        ],
    }
