from api.database import open_connection


def append_processing_log(
    *,
    document_id: str,
    run_id: str,
    version: str,
    stage: str,
    status_detail: str | None = None,
    processed_by: str = "pipeline",
):
    """
    Append một event mới vào processing log.

    Không UPDATE event cũ.
    """

    with open_connection() as conn:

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
                    %s, %s, %s,
                    %s, %s, %s
                )
                """,
                (
                    document_id,
                    run_id,
                    version,
                    stage,
                    status_detail,
                    processed_by,
                ),
            )

        conn.commit()


def get_processing_history(
    document_id: str,
):
    """
    Lấy toàn bộ lịch sử xử lý
    của một document.
    """

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    run_id,
                    version,
                    stage,
                    status_detail,
                    processed_by,
                    created_at
                FROM
                    yhct_ops.document_processing_log
                WHERE
                    document_id = %s
                ORDER BY
                    created_at ASC,
                    log_id ASC
                """,
                (
                    document_id,
                ),
            )

            rows = cur.fetchall()

    return [
        {
            "run_id": row[0],
            "version": row[1],
            "stage": row[2],
            "status_detail": row[3],
            "processed_by": row[4],
            "created_at": row[5],
        }
        for row in rows
    ]


def get_current_processing_status(
    document_id: str,
):
    """
    Lấy event mới nhất của document.
    """

    history = get_processing_history(
        document_id
    )

    if not history:
        return None

    return history[-1]