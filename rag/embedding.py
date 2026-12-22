from threading import Lock

from sentence_transformers import (
    SentenceTransformer,
)

from rag.config import (
    EMBEDDING_MODEL_NAME,
    EMBEDDING_DIMENSION,
    EMBEDDING_BATCH_SIZE,
)


_model = None
_model_lock = Lock()


def get_embedding_model():
    """
    Load model một lần và tái sử dụng.
    """

    global _model

    with _model_lock:
        if _model is None:
            print("Loading embedding model:", EMBEDDING_MODEL_NAME)
            _model = SentenceTransformer(EMBEDDING_MODEL_NAME, device="cpu")
        return _model


def prepare_passage_text(
    text: str,
) -> str:
    """
    E5 yêu cầu prefix 'passage:'
    cho document/passages.
    """

    text = str(text).strip()

    return f"passage: {text}"


def prepare_query_text(
    text: str,
) -> str:
    """
    E5 yêu cầu prefix 'query:'
    cho câu truy vấn.
    """

    text = str(text).strip()

    return f"query: {text}"


def embed_passages(
    texts: list[str],
):
    """
    Embedding nhiều passage/chunk.
    """

    if not texts:
        return []

    model = get_embedding_model()

    prepared = [
        prepare_passage_text(text)
        for text in texts
    ]

    vectors = model.encode(
        prepared,
        batch_size=EMBEDDING_BATCH_SIZE,
        normalize_embeddings=True,
        show_progress_bar=True,
    )

    if vectors.shape[1] != EMBEDDING_DIMENSION:

        raise RuntimeError(
            "Embedding dimension không đúng. "
            f"Expected={EMBEDDING_DIMENSION}, "
            f"actual={vectors.shape[1]}"
        )

    return vectors


def embed_query(
    text: str,
):
    """
    Embedding một câu hỏi tìm kiếm.
    """

    model = get_embedding_model()

    prepared = prepare_query_text(
        text
    )

    vector = model.encode(
        prepared,
        normalize_embeddings=True,
    )

    if len(vector) != EMBEDDING_DIMENSION:

        raise RuntimeError(
            "Query embedding dimension "
            "không đúng."
        )

    return vector
