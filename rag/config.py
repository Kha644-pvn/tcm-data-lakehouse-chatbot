import json
import os


API_BASE_URL = os.getenv(
    "YHCT_API_BASE_URL",
    "http://127.0.0.1:8000",
)

QDRANT_URL = os.getenv(
    "YHCT_QDRANT_URL",
    "http://localhost:6333",
)

QDRANT_COLLECTION_NAME = (
    "yhct_rag_chunks_active_v2"
)

QDRANT_UPSERT_BATCH_SIZE = 64

EMBEDDING_MODEL_NAME = (
    "intfloat/multilingual-e5-small"
)

EMBEDDING_DIMENSION = 384

EMBEDDING_BATCH_SIZE = 16

MAX_HISTORY_MESSAGES = 12
MAX_HISTORY_CHARS = 8000
MAX_HISTORY_MESSAGE_CHARS = 1600
MAX_HISTORY_SOURCES = 10


def history_size(messages: list[dict]) -> int:
    return len(json.dumps(messages, ensure_ascii=False, separators=(",", ":")))
