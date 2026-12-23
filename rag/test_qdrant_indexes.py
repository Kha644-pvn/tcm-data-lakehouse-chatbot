from rag.qdrant_indexes import (
    create_payload_indexes,
    KEYWORD_INDEX_FIELDS,
)


def main():

    print("=" * 70)
    print("QDRANT PAYLOAD INDEX TEST")
    print("=" * 70)

    schema = (
        create_payload_indexes()
    )

    print()
    print("PAYLOAD SCHEMA")
    print("-" * 70)

    for field_name, config in (
        schema.items()
    ):

        print(
            field_name,
            ":",
            config,
        )

    print()
    print("=" * 70)
    print("VALIDATION")
    print("=" * 70)

    for field_name in (
        KEYWORD_INDEX_FIELDS
    ):

        if field_name not in schema:

            raise RuntimeError(
                f"Thiếu payload index: "
                f"{field_name}"
            )

        print(
            field_name,
            ": PASS",
        )

    print()
    print("=" * 70)
    print(
        "QDRANT PAYLOAD INDEX: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()