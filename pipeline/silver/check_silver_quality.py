from deltalake import DeltaTable
import pandas as pd


BRONZE_PATH = r".\delta-tables\bronze_raw_text"
SILVER_PATH = r".\delta-tables\silver_cleaned"


# ============================================================
# QA CHO ĐÚNG 1 DOCUMENT / VERSION
# ============================================================

def check_single_document_quality(
    *,
    document_id: str,
    manifest_id: str,
    bronze_path: str = BRONZE_PATH,
    silver_path: str = SILVER_PATH,
):
    """
    Kiểm tra chất lượng Silver cho đúng
    một document/version.

    Không QA lại toàn bộ corpus.
    """

    bronze = DeltaTable(
        bronze_path
    ).to_pandas()

    silver = DeltaTable(
        silver_path
    ).to_pandas()

    # --------------------------------------------------------
    # 1. Filter đúng batch
    # --------------------------------------------------------

    bronze_batch = bronze[
        (
            bronze["document_id"]
            .astype(str)
            == str(document_id)
        )
        &
        (
            bronze["manifest_id"]
            .astype(str)
            == str(manifest_id)
        )
    ].copy()

    silver_batch = silver[
        (
            silver["document_id"]
            .astype(str)
            == str(document_id)
        )
        &
        (
            silver["manifest_id"]
            .astype(str)
            == str(manifest_id)
        )
    ].copy()

    bronze_count = len(
        bronze_batch
    )

    silver_count = len(
        silver_batch
    )

    # --------------------------------------------------------
    # 2. Các QA checks
    # --------------------------------------------------------

    checks = {}

    # Bronze phải tồn tại
    checks["bronze_exists"] = (
        bronze_count > 0
    )

    # Silver phải tồn tại
    checks["silver_exists"] = (
        silver_count > 0
    )

    # Silver không thể nhiều hơn Bronze
    checks["silver_not_greater_than_bronze"] = (
        silver_count <= bronze_count
    )

    # --------------------------------------------------------
    # 3. cleaned_text
    # --------------------------------------------------------

    if "cleaned_text" not in silver_batch.columns:

        empty_cleaned = silver_count

        short_passages = silver_count

        duplicate_cleaned = 0

    else:

        cleaned = (
            silver_batch["cleaned_text"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        empty_cleaned = int(
            cleaned.eq("").sum()
        )

        # cleaning.py hiện dùng
        # min_length = 5
        short_passages = int(
            cleaned.str.len()
            .lt(5)
            .sum()
        )

        duplicate_cleaned = int(
            cleaned.duplicated(
                keep=False
            ).sum()
        )

    checks["no_empty_cleaned"] = (
        empty_cleaned == 0
    )

    checks["min_length_valid"] = (
        short_passages == 0
    )

    checks["no_duplicate_cleaned"] = (
        duplicate_cleaned == 0
    )

    # --------------------------------------------------------
    # 4. Lineage metadata
    # --------------------------------------------------------

    required_columns = [
        "document_id",
        "manifest_id",
        "file_name",
        "page_or_section",
        "raw_text",
        "cleaned_text",
        "ingest_timestamp",
        "silver_processed_at",
    ]

    missing_columns = [
        col
        for col in required_columns
        if col not in silver_batch.columns
    ]

    checks["required_columns_present"] = (
        len(missing_columns) == 0
    )

    # --------------------------------------------------------
    # 5. Null / blank metadata
    # --------------------------------------------------------

    blank_metadata = {}

    for col in [
        "document_id",
        "manifest_id",
        "file_name",
        "page_or_section",
    ]:

        if col not in silver_batch.columns:

            blank_metadata[col] = (
                silver_count
            )

            continue

        values = (
            silver_batch[col]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        blank_metadata[col] = int(
            values.eq("").sum()
        )

    checks["metadata_complete"] = all(
        count == 0
        for count in blank_metadata.values()
    )

    # --------------------------------------------------------
    # 6. Đúng document / manifest
    # --------------------------------------------------------

    if silver_count > 0:

        wrong_document = int(
            (
                silver_batch[
                    "document_id"
                ]
                .astype(str)
                != str(document_id)
            ).sum()
        )

        wrong_manifest = int(
            (
                silver_batch[
                    "manifest_id"
                ]
                .astype(str)
                != str(manifest_id)
            ).sum()
        )

    else:

        wrong_document = 0
        wrong_manifest = 0

    checks["correct_document_id"] = (
        wrong_document == 0
    )

    checks["correct_manifest_id"] = (
        wrong_manifest == 0
    )

    # --------------------------------------------------------
    # 7. Final result
    # --------------------------------------------------------

    passed = all(
        checks.values()
    )

    return {
        "document_id":
            document_id,

        "manifest_id":
            manifest_id,

        "passed":
            passed,

        "bronze_count":
            bronze_count,

        "silver_count":
            silver_count,

        "removed_count":
            bronze_count
            - silver_count,

        "empty_cleaned":
            empty_cleaned,

        "short_passages":
            short_passages,

        "duplicate_cleaned":
            duplicate_cleaned,

        "missing_columns":
            missing_columns,

        "blank_metadata":
            blank_metadata,

        "wrong_document":
            wrong_document,

        "wrong_manifest":
            wrong_manifest,

        "checks":
            checks,
    }


# ============================================================
# BULK REPORT CŨ
# ============================================================

def run_bulk_quality_report():

    print("=" * 70)
    print("KIỂM TRA CHẤT LƯỢNG SILVER")
    print("=" * 70)

    bronze = DeltaTable(
        BRONZE_PATH
    ).to_pandas()

    silver = DeltaTable(
        SILVER_PATH
    ).to_pandas()

    print(
        f"\nBronze : {len(bronze)} dòng"
    )

    print(
        f"Silver : {len(silver)} dòng"
    )

    print()
    print("=" * 70)
    print("SO SÁNH THEO FILE")
    print("=" * 70)

    bronze_count = (
        bronze.groupby("file_name")
        .size()
        .rename("bronze_count")
    )

    silver_count = (
        silver.groupby("file_name")
        .size()
        .rename("silver_count")
    )

    comparison = pd.concat(
        [
            bronze_count,
            silver_count,
        ],
        axis=1,
    ).fillna(0)

    comparison["removed"] = (
        comparison["bronze_count"]
        - comparison["silver_count"]
    )

    print(
        comparison.to_string()
    )


if __name__ == "__main__":

    run_bulk_quality_report()