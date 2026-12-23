from rag.clients.handoff_client import (
    get_rag_ready_documents,
    get_all_rag_ready_passages,
)


def main():

    print("=" * 70)
    print("RAG HANDOFF CLIENT TEST")
    print("=" * 70)

    documents = get_rag_ready_documents()

    print()
    print(
        f"RAG-ready documents: "
        f"{len(documents)}"
    )

    for document in documents:

        print(
            document["document_id"],
            "|",
            document["version"],
            "|",
            document["manifest_id"],
            "| passages =",
            document["silver_passage_count"],
        )

    passages = (
        get_all_rag_ready_passages()
    )

    print()
    print(
        f"Total passages: "
        f"{len(passages)}"
    )

    print()
    print("=" * 70)
    print("SAMPLE PASSAGES")
    print("=" * 70)

    for passage in passages[:3]:

        print()
        print(
            "passage_id:",
            passage.get("passage_id"),
        )

        print(
            "document_id:",
            passage.get("document_id"),
        )

        print(
            "version:",
            passage.get("version"),
        )

        print(
            "manifest_id:",
            passage.get("manifest_id"),
        )

        print(
            "page:",
            passage.get("page_or_section"),
        )

        text = passage.get(
            "cleaned_text",
            "",
        )

        print(
            "text:",
            text[:300],
        )


if __name__ == "__main__":
    main()