from deltalake import DeltaTable

TABLE_PATH = "delta-tables/silver_cleaned"

TARGET_PAGES = {
    "SRC-05": [440, 441, 451, 456],
    "SRC-06": [266, 268],
}


def main():

    df = DeltaTable(
        TABLE_PATH
    ).to_pandas()

    print("=" * 70)
    print("REAL YHCT EVALUATION PAGES")
    print("=" * 70)

    for document_id, pages in TARGET_PAGES.items():

        for page in pages:

            page_label = f"trang {page}"

            rows = df[
                (df["document_id"] == document_id)
                &
                (df["page_or_section"] == page_label)
            ]

            print()
            print("=" * 70)
            print(f"{document_id} - {page_label}")
            print("=" * 70)

            if rows.empty:
                print("NOT FOUND")
                continue

            for _, row in rows.iterrows():

                text = str(
                    row.get("cleaned_text") or ""
                )

                print("FOUND")
                print("Text length:", len(text))
                print()
                print(text[:3000])


if __name__ == "__main__":
    main()