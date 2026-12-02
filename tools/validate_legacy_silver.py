
from deltalake import DeltaTable

TABLE_PATH = "delta-tables/silver_cleaned"

TARGETS = {
    "SRC-05": {
        "manifest_id": "MF-0006",
        "expected_rows": 481,
        "eval_pages": [440, 441, 451, 456],
    },
    "SRC-06": {
        "manifest_id": "MF-0007",
        "expected_rows": 340,
        "eval_pages": [266, 268],
    },
}


def validate_document(df, document_id, config):

    rows = df[
        df["document_id"] == document_id
    ].copy()

    texts = (
        rows["cleaned_text"]
        .fillna("")
        .astype(str)
        .str.strip()
    )

    pages = (
        rows["page_or_section"]
        .fillna("")
        .astype(str)
    )

    issues = []

    if len(rows) != config["expected_rows"]:
        issues.append("Row count không khớp baseline")

    if (texts == "").any():
        issues.append("Có cleaned_text rỗng")

    if pages.duplicated().any():
        issues.append("Có page_or_section trùng")

    manifests = set(
        rows["manifest_id"].dropna().astype(str)
    )

    if manifests != {config["manifest_id"]}:
        issues.append("Manifest ID không khớp")

    missing_pages = [
        page
        for page in config["eval_pages"]
        if f"trang {page}" not in set(pages)
    ]

    if missing_pages:
        issues.append(
            f"Thiếu evaluation pages: {missing_pages}"
        )

    short_count = int((texts.str.len() < 20).sum())

    print()
    print("=" * 65)
    print("Document:", document_id)
    print("=" * 65)

    print("Rows:", len(rows))
    print("Non-empty:", int((texts != "").sum()))
    print("Unique pages:", pages.nunique())
    print("Manifest:", sorted(manifests))
    print("Short passages (<20 chars):", short_count)
    print("Evaluation pages missing:", missing_pages)

    print()
    print("ISSUES:", issues if issues else "None")

    passed = len(issues) == 0

    print(
        "LEGACY STRUCTURAL QA:",
        "PASS" if passed else "FAIL"
    )

    return passed


def main():

    df = DeltaTable(TABLE_PATH).to_pandas()

    required_columns = {
        "document_id",
        "manifest_id",
        "page_or_section",
        "cleaned_text",
    }

    missing = required_columns - set(df.columns)

    if missing:
        raise RuntimeError(
            f"Silver thiếu columns: {sorted(missing)}"
        )

    results = {}

    for document_id, config in TARGETS.items():
        results[document_id] = validate_document(
            df, document_id, config
        )

    print()
    print("=" * 65)

    if all(results.values()):
        print("LEGACY SILVER STRUCTURAL QA: PASS")
    else:
        print("LEGACY SILVER STRUCTURAL QA: FAIL")
        raise RuntimeError("Legacy Silver QA failed")


if __name__ == "__main__":
    main()
