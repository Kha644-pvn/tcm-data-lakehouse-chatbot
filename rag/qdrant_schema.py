REQUIRED_PAYLOAD_FIELDS = [
    "chunk_id",
    "passage_id",
    "document_id",
    "version",
    "manifest_id",
    "file_name",
    "page_or_section",
    "chunk_index",
    "chunk_text",
]


def build_qdrant_payload(
    chunk: dict,
) -> dict:
    """
    Chuyển RAG chunk thành payload chuẩn
    dùng cho Qdrant.
    """

    payload = {
        "chunk_id":
            chunk.get("chunk_id"),

        "passage_id":
            chunk.get("passage_id"),

        "document_id":
            chunk.get("document_id"),

        "version":
            chunk.get("version"),

        "manifest_id":
            chunk.get("manifest_id"),

        "file_name":
            chunk.get("file_name"),

        "page_or_section":
            chunk.get("page_or_section"),

        "chunk_index":
            chunk.get("chunk_index"),

        "chunk_text":
            chunk.get("chunk_text"),
    }

    validate_qdrant_payload(
        payload
    )

    return payload


def validate_qdrant_payload(
    payload: dict,
):
    """
    Kiểm tra metadata tối thiểu trước
    khi payload được phép đưa vào Qdrant.
    """

    for field in REQUIRED_PAYLOAD_FIELDS:

        if field == "chunk_index":

            if payload.get(field) is None:
                raise ValueError(
                    f"Payload thiếu {field}"
                )

            continue

        value = payload.get(field)

        if value is None:

            raise ValueError(
                f"Payload thiếu {field}"
            )

        if (
            isinstance(value, str)
            and not value.strip()
        ):

            raise ValueError(
                f"Payload có {field} rỗng"
            )

    if not isinstance(
        payload["chunk_index"],
        int,
    ):

        raise ValueError(
            "chunk_index phải là int."
        )

    if payload["chunk_index"] < 0:

        raise ValueError(
            "chunk_index không được âm."
        )

    return True