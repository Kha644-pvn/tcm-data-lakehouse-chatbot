from pathlib import Path

from deltalake import DeltaTable


ROOT = Path("delta-tables")

TARGETS = {
    "SRC-05",
    "SRC-06",
}


def check_table(table_path: Path):

    try:
        table = DeltaTable(
            str(table_path)
        )

        df = table.to_pandas()

    except Exception:
        return

    print()
    print("=" * 70)
    print("TABLE:", table_path)
    print("=" * 70)

    print("Rows:", len(df))

    print(
        "Columns:",
        list(df.columns),
    )

    # -----------------------------------------
    # Tìm cột nhận diện source/document
    # -----------------------------------------

    candidate_columns = [
        "document_id",
        "source_id",
    ]

    id_column = None

    for column in candidate_columns:

        if column in df.columns:
            id_column = column
            break

    if id_column is None:

        print(
            "Không có document_id/source_id."
        )
        return

    for target in TARGETS:

        rows = df[
            df[id_column]
            .astype(str)
            .str.upper()
            == target
        ]

        print()
        print(
            target,
            "rows:",
            len(rows),
        )

        if len(rows) > 0:

            useful_columns = [
                col
                for col in [
                    id_column,
                    "manifest_id",
                    "file_name",
                    "page_or_section",
                    "raw_text",
                    "cleaned_text",
                ]
                if col in rows.columns
            ]

            print(
                rows[
                    useful_columns
                ].head(3).to_string(
                    index=False
                )
            )


def main():

    if not ROOT.exists():

        raise RuntimeError(
            "Không tìm thấy delta-tables."
        )

    for path in ROOT.iterdir():

        if path.is_dir():

            check_table(path)


if __name__ == "__main__":
    main()