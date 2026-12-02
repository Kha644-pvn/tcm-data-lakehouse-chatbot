import hashlib
import re


MAX_CHARS = 1200
OVERLAP_CHARS = 200


def normalize_chunk_text(text: str) -> str:
    """
    Chuẩn hóa nhẹ trước khi chunk.
    Không thay đổi nội dung nghiệp vụ.
    """

    if text is None:
        return ""

    text = str(text)

    text = re.sub(
        r"\s+",
        " ",
        text,
    )

    return text.strip()


def build_chunk_id(
    passage_id: str,
    chunk_index: int,
    chunk_text: str,
) -> str:
    """
    Sinh chunk_id deterministic.

    Cùng passage + index + text
    => luôn sinh cùng một chunk_id.
    """

    payload = (
        f"{passage_id}|"
        f"{chunk_index}|"
        f"{chunk_text}"
    )

    digest = hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()

    return f"CHK-{digest[:24]}"


def split_text(
    text: str,
    max_chars: int = MAX_CHARS,
    overlap_chars: int = OVERLAP_CHARS,
):
    """
    Chia text thành các chunk theo kích thước ký tự.

    Ưu tiên cắt tại khoảng trắng để tránh
    cắt giữa một từ tiếng Việt.
    """

    text = normalize_chunk_text(text)

    if not text:
        return []

    if len(text) <= max_chars:
        return [text]

    chunks = []

    start = 0
    text_length = len(text)

    while start < text_length:

        end = min(
            start + max_chars,
            text_length,
        )

        # Nếu chưa tới cuối text,
        # ưu tiên lùi về khoảng trắng gần nhất.
        if end < text_length:

            split_position = text.rfind(
                " ",
                start,
                end,
            )

            # Chỉ dùng vị trí cắt nếu
            # không làm chunk quá ngắn.
            if (
                split_position
                > start + max_chars // 2
            ):
                end = split_position

        chunk = text[
            start:end
        ].strip()

        if chunk:
            chunks.append(chunk)

        if end >= text_length:
            break

        # overlap để không mất ngữ cảnh
        next_start = max(
            end - overlap_chars,
            start + 1,
        )

        # Không bắt đầu giữa một từ
        next_space = text.find(
            " ",
            next_start,
        )

        if (
            next_space != -1
            and next_space < end
        ):
            next_start = next_space + 1

        start = next_start

    return chunks


def chunk_passage(passage: dict):
    """
    Chuyển một Silver passage
    thành một hoặc nhiều RAG chunks.
    """

    passage_id = passage.get(
        "passage_id"
    )

    if not passage_id:
        raise ValueError(
            "Passage thiếu passage_id."
        )

    cleaned_text = passage.get(
        "cleaned_text",
        "",
    )

    parts = split_text(
        cleaned_text
    )

    chunks = []

    for index, chunk_text in enumerate(
        parts
    ):

        chunk_id = build_chunk_id(
            passage_id=passage_id,
            chunk_index=index,
            chunk_text=chunk_text,
        )

        chunks.append(
            {
                "chunk_id":
                    chunk_id,

                "passage_id":
                    passage_id,

                "document_id":
                    passage.get(
                        "document_id"
                    ),

                "version":
                    passage.get(
                        "version"
                    ),

                "manifest_id":
                    passage.get(
                        "manifest_id"
                    ),

                "file_name":
                    passage.get(
                        "file_name"
                    ),

                "page_or_section":
                    passage.get(
                        "page_or_section"
                    ),

                "chunk_index":
                    index,

                "chunk_text":
                    chunk_text,
            }
        )

    return chunks


def chunk_passages(passages: list):
    """
    Chunk toàn bộ passages.
    """

    all_chunks = []

    for passage in passages:

        chunks = chunk_passage(
            passage
        )

        all_chunks.extend(
            chunks
        )

    return all_chunks