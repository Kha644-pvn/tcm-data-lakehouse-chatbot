import numpy as np

from rag.embedding import (
    embed_passages,
    embed_query,
)

from rag.config import (
    EMBEDDING_DIMENSION,
)


def cosine_similarity(
    vector_a,
    vector_b,
):
    return float(
        np.dot(
            vector_a,
            vector_b,
        )
    )


def main():

    print("=" * 70)
    print("EMBEDDING MODEL TEST")
    print("=" * 70)

    passages = [
        (
            "Đau đầu, sốt, sợ lạnh, "
            "nghẹt mũi và ho."
        ),
        (
            "Bài thuốc sử dụng các vị "
            "thuốc để điều trị chứng "
            "cảm phong hàn."
        ),
        (
            "Người bệnh đau bụng, "
            "ăn uống khó tiêu."
        ),
    ]

    query = (
        "Triệu chứng của cảm phong hàn "
        "là gì?"
    )

    passage_vectors = (
        embed_passages(
            passages
        )
    )

    query_vector = embed_query(
        query
    )

    print()
    print(
        "Passage vectors shape:",
        passage_vectors.shape,
    )

    print(
        "Query vector shape:",
        query_vector.shape,
    )

    if (
        passage_vectors.shape[1]
        != EMBEDDING_DIMENSION
    ):

        raise RuntimeError(
            "Sai embedding dimension."
        )

    print()
    print("SIMILARITY")

    scores = []

    for index, vector in enumerate(
        passage_vectors
    ):

        score = cosine_similarity(
            query_vector,
            vector,
        )

        scores.append(
            score
        )

        print(
            f"Passage {index + 1}:",
            round(
                score,
                4,
            ),
        )

    best_index = int(
        np.argmax(scores)
    )

    print()
    print(
        "Best passage:",
        best_index + 1,
    )

    print(
        passages[
            best_index
        ]
    )

    print()
    print("=" * 70)
    print("EMBEDDING TEST: PASS")
    print("=" * 70)


if __name__ == "__main__":
    main()