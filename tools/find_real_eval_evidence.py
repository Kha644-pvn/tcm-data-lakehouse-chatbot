
import re
import unicodedata

from deltalake import DeltaTable


TABLE_PATH = "delta-tables/silver_cleaned"

CASES = [
    {
        "id": "EVAL-001",
        "document_id": "SRC-06",
        "pages": range(265, 269),
        "terms": [
            "so lanh",
            "hat hoi",
            "noi khan",
            "mui ngat",
            "cam mao",
        ],
    },
    {
        "id": "EVAL-002",
        "document_id": "SRC-06",
        "pages": range(265, 269),
        "terms": [
            "kinh gioi",
            "sinh khuong",
            "que chi",
            "tran bi",
            "tia to",
            "bach chi",
            "bac ha",
        ],
    },
    {
        "id": "EVAL-004",
        "document_id": "SRC-05",
        "pages": range(442, 449),
        "terms": [
            "phong benh",
            "phong ret",
            "giu am",
            "lao phoi",
        ],
    },
    {
        "id": "EVAL-006",
        "document_id": "SRC-05",
        "pages": range(457, 463),
        "terms": [
            "dau lung",
            "han thap",
            "reu luoi",
            "vung eo",
        ],
    },
]


def normalize_text(value):
    text = str(value or "").lower()

    text = text.replace("\u0111", "d")

    text = unicodedata.normalize(
        "NFKD", text
    )

    text = "".join(
        ch
        for ch in text
        if not unicodedata.combining(ch)
    )

    text = re.sub(
        r"\s+", " ", text
    )

    return text.strip()


def main():

    df = DeltaTable(
        TABLE_PATH
    ).to_pandas()

    for case in CASES:

        print("\n" + "=" * 70)
        print("CASE:", case["id"])
        print("DOCUMENT:", case["document_id"])
        print("=" * 70)

        rows = df[
            df["document_id"]
            == case["document_id"]
        ].copy()

        matches = []

        for _, row in rows.iterrows():

            page_label = str(
                row["page_or_section"]
            )

            normalized = normalize_text(
                row["cleaned_text"]
            )

            found_terms = [
                term
                for term in case["terms"]
                if term in normalized
            ]

            if not found_terms:
                continue

            page_number = -1

            try:
                page_number = int(
                    page_label.replace(
                        "trang ", ""
                    )
                )
            except ValueError:
                pass

            matches.append({
                "page": page_number,
                "page_label": page_label,
                "matched": found_terms,
                "score": len(found_terms),
                "text": normalized,
            })

        matches.sort(
            key=lambda x: (
                -x["score"],
                x["page"],
            )
        )

        nearby = [
            item
            for item in matches
            if item["page"] in case["pages"]
        ]

        print()
        print("MATCHES NEAR EXPECTED PAGES")

        if not nearby:
            print("No keyword matches nearby.")

        for item in nearby:

            print()
            print("Page:", item["page_label"])
            print("Matched:", item["matched"])

            first_term = item["matched"][0]
            pos = item["text"].find(first_term)

            print(
                "Snippet:",
                item["text"][
                    max(0, pos - 120):
                    pos + 350
                ],
            )

        print()
        print("TOP MATCHES IN ENTIRE DOCUMENT")

        for item in matches[:5]:

            print(
                item["page_label"],
                "| matched:",
                item["matched"]
            )

        if not matches:
            print(
                "No matching terms in entire document."
            )

    print()
    print("=" * 70)
    print("EVIDENCE LOCATION CHECK: COMPLETE")
    print("=" * 70)


if __name__ == "__main__":
    main()
