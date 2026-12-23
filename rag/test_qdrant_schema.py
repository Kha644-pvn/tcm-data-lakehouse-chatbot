from rag.clients.handoff_client import (
    get_all_rag_ready_passages,
)

from rag.chunking import (
    chunk_passages,
)

from rag.qdrant_schema import (
    build_qdrant_payload,
)


def main():

    print("=" * 70)
    print("QDRANT PAYLOAD SCHEMA TEST")
    print("=" * 70)

    passages = (
        get_all_rag_ready_passages()
    )

    chunks = chunk_passages(
        passages
    )

    payloads = []

    for chunk in chunks:

        payload = (
            build_qdrant_payload(
                chunk
            )
        )

        payloads.append(
            payload
        )

    print()
    print(
        "Chunks   :",
        len(chunks),
    )

    print(
        "Payloads :",
        len(payloads),
    )

    if len(chunks) != len(payloads):

        raise RuntimeError(
            "Số payload không khớp số chunk."
        )

    chunk_ids = [
        payload["chunk_id"]
        for payload in payloads
    ]

    duplicates = (
        len(chunk_ids)
        - len(set(chunk_ids))
    )

    print(
        "Duplicate chunk_id:",
        duplicates,
    )

    if duplicates != 0:

        raise RuntimeError(
            "Payload có duplicate chunk_id."
        )

    print()
    print("=" * 70)
    print("SAMPLE PAYLOAD")
    print("=" * 70)

    sample = payloads[0]

    for key, value in sample.items():

        if key == "chunk_text":

            print(
                key,
                ":",
                value[:300],
            )

        else:

            print(
                key,
                ":",
                value,
            )

    print()
    print("=" * 70)
    print(
        "QDRANT PAYLOAD SCHEMA: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()