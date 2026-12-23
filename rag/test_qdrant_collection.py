from rag.qdrant_collection import (
    create_collection,
    collection_exists,
    get_collection_info,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
    EMBEDDING_DIMENSION,
)


def main():
    print("=" * 70)
    print("QDRANT COLLECTION TEST")
    print("=" * 70)

    result = create_collection()

    print()
    print("Status:", result["status"])
    print("Collection:", result["collection"])

    exists = collection_exists()
    print("Exists:", exists)

    if not exists:
        raise RuntimeError("Collection chưa tồn tại.")

    info = get_collection_info()

    print()
    print("Points count:", info.points_count)

    # An toàn cho mọi phiên bản qdrant-client
    vectors_count = getattr(info, 'indexed_vectors_count', getattr(info, 'vectors_count', 0))
    print("Vectors count:", vectors_count)

    vector_config = info.config.params.vectors

    if hasattr(vector_config, 'size'):
        vector_size = vector_config.size
        vector_distance = vector_config.distance
    elif isinstance(vector_config, dict):
        first_params = list(vector_config.values())[0]
        vector_size = first_params.size
        vector_distance = first_params.distance
    else:
        vector_size = None
        vector_distance = None

    print("Vector size:", vector_size)
    print("Distance:", vector_distance)

    if vector_size != EMBEDDING_DIMENSION:
        raise RuntimeError("Sai vector dimension.")

    print()
    print("=" * 70)
    print("QDRANT COLLECTION: PASS")
    print("=" * 70)


if __name__ == "__main__":
    main()