import os
from datetime import datetime, timezone

import pandas as pd
from deltalake import DeltaTable, write_deltalake

from pipeline.silver.cleaning import (
    clean_text,
    is_valid_passage,
    deduplicate,
)


BRONZE_PATH = r".\delta-tables\bronze_raw_text"
SILVER_PATH = r".\delta-tables\silver_cleaned"


SILVER_COLUMNS = [
    "document_id",
    "manifest_id",
    "file_name",
    "page_or_section",
    "raw_text",
    "cleaned_text",
    "ingest_timestamp",
    "silver_processed_at",
]


# ============================================================
# CHECK IDEMPOTENCY
# ============================================================

def manifest_already_in_silver(
    manifest_id: str,
    silver_path: str = SILVER_PATH,
) -> bool:
    """
    Kiểm tra manifest/version này đã có
    ít nhất một passage trong Silver hay chưa.
    """

    if not os.path.exists(silver_path):
        return False

    try:
        df = DeltaTable(
            silver_path
        ).to_pandas(
            columns=["manifest_id"]
        )

    except Exception:
        return False

    if df.empty:
        return False

    return (
        df["manifest_id"]
        .astype(str)
        .eq(str(manifest_id))
        .any()
    )


# ============================================================
# TRANSFORM 1 DOCUMENT / VERSION
# ============================================================

def transform_single_document(
    *,
    document_id: str,
    manifest_id: str,
    bronze_path: str = BRONZE_PATH,
    silver_path: str = SILVER_PATH,
):
    """
    Chỉ transform Bronze rows thuộc đúng:

        document_id + manifest_id

    Sau đó append vào Silver.

    Không clean lại toàn bộ corpus.
    """

    # --------------------------------------------------------
    # 1. Idempotency
    # --------------------------------------------------------

    if manifest_already_in_silver(
        manifest_id,
        silver_path,
    ):

        return {
            "document_id":
                document_id,

            "manifest_id":
                manifest_id,

            "status":
                "already_transformed",

            "bronze_input":
                0,

            "invalid_removed":
                0,

            "batch_duplicates_removed":
                0,

            "existing_duplicates_removed":
                0,

            "records":
                0,
        }

    # --------------------------------------------------------
    # 2. Read Bronze
    # --------------------------------------------------------

    bronze_df = DeltaTable(
        bronze_path
    ).to_pandas()

    batch_df = bronze_df[
        (
            bronze_df["document_id"]
            .astype(str)
            == str(document_id)
        )
        &
        (
            bronze_df["manifest_id"]
            .astype(str)
            == str(manifest_id)
        )
    ].copy()

    if batch_df.empty:

        raise RuntimeError(
            "Không tìm thấy Bronze rows cho "
            f"{document_id} / {manifest_id}"
        )

    bronze_input = len(
        batch_df
    )

    # --------------------------------------------------------
    # 3. Clean text
    # --------------------------------------------------------

    batch_df["cleaned_text"] = (
        batch_df["raw_text"]
        .apply(clean_text)
    )

    # --------------------------------------------------------
    # 4. Validate passage
    # --------------------------------------------------------

    batch_df["is_valid"] = (
        batch_df["cleaned_text"]
        .apply(is_valid_passage)
    )

    invalid_removed = int(
        (~batch_df["is_valid"])
        .sum()
    )

    batch_df = batch_df[
        batch_df["is_valid"]
    ].copy()

    batch_df.drop(
        columns=["is_valid"],
        inplace=True,
    )

    # --------------------------------------------------------
    # 5. Deduplicate trong chính batch mới
    # --------------------------------------------------------

    before_batch_dedup = len(
        batch_df
    )

    batch_df = deduplicate(
        batch_df,
        text_column="cleaned_text",
    )

    batch_duplicates_removed = (
        before_batch_dedup
        - len(batch_df)
    )

   # --------------------------------------------------------
# 6. Không deduplicate giữa các manifest khác nhau
#
# Một passage có nội dung giống nhau nhưng xuất hiện
# trong hai nguồn/version khác nhau vẫn phải được giữ
# để bảo toàn lineage:
#
#   manifest_id
#   document_id
#   file_name
#   page_or_section
#
# Deduplicate bên trong batch đã được thực hiện ở bước 5.
# --------------------------------------------------------

    existing_duplicates_removed = 0
    # --------------------------------------------------------
    # 7. Nếu không còn passage mới
    # --------------------------------------------------------

    if batch_df.empty:

        return {
            "document_id":
                document_id,

            "manifest_id":
                manifest_id,

            "status":
                "no_new_passages",

            "bronze_input":
                bronze_input,

            "invalid_removed":
                invalid_removed,

            "batch_duplicates_removed":
                batch_duplicates_removed,

            "existing_duplicates_removed":
                existing_duplicates_removed,

            "records":
                0,
        }

    # --------------------------------------------------------
    # 8. Silver metadata
    # --------------------------------------------------------

    batch_df[
        "silver_processed_at"
    ] = datetime.now(
        timezone.utc
    ).isoformat()

    # --------------------------------------------------------
    # 9. Chỉ giữ schema nghiệp vụ
    #
    # Không propagate __index_level_0__
    # --------------------------------------------------------

    batch_df = batch_df[
        SILVER_COLUMNS
    ].copy()

    # Tránh Pandas index trở thành
    # __index_level_0__ mới.
    batch_df.reset_index(
        drop=True,
        inplace=True,
    )

    # --------------------------------------------------------
    # 10. Append Silver
    # --------------------------------------------------------

    write_deltalake(
        silver_path,
        batch_df,
        mode="append",

        # Silver cũ đang có artifact
        # __index_level_0__.
        #
        # Row mới không tạo artifact đó.
        schema_mode="merge",
    )

    return {
        "document_id":
            document_id,

        "manifest_id":
            manifest_id,

        "status":
            "transformed",

        "bronze_input":
            bronze_input,

        "invalid_removed":
            invalid_removed,

        "batch_duplicates_removed":
            batch_duplicates_removed,

        "existing_duplicates_removed":
            existing_duplicates_removed,

        "records":
            len(batch_df),
    }


# ============================================================
# BULK TRANSFORM CŨ
# ============================================================

def run_bulk_transform():
    """
    Giữ lại khả năng rebuild Silver toàn bộ.

    KHÔNG dùng hàm này cho API incremental.
    """

    print("=" * 70)
    print("ĐỌC BRONZE")
    print("=" * 70)

    bronze_table = DeltaTable(
        BRONZE_PATH
    )

    from api.services.manifest_service import retired_source_ids

    df = bronze_table.to_pandas()
    df = df.loc[~df["document_id"].isin(retired_source_ids())].copy()

    print(
        f"Số dòng Bronze: {len(df)}"
    )

    print(
        f"Số document: "
        f"{df['document_id'].nunique()}"
    )

    print(
        f"Số file: "
        f"{df['file_name'].nunique()}"
    )

    # --------------------------------------------------------
    # Cleaning
    # --------------------------------------------------------

    print()
    print("=" * 70)
    print("CLEANING")
    print("=" * 70)

    df["cleaned_text"] = (
        df["raw_text"]
        .apply(clean_text)
    )

    df["is_valid"] = (
        df["cleaned_text"]
        .apply(is_valid_passage)
    )

    invalid_count = int(
        (~df["is_valid"])
        .sum()
    )

    print(
        f"Passage không hợp lệ: "
        f"{invalid_count}"
    )

    df = df[
        df["is_valid"]
    ].copy()

    df.drop(
        columns=["is_valid"],
        inplace=True,
    )

    # --------------------------------------------------------
    # Dedup global như pipeline cũ
    # --------------------------------------------------------

    print()
    print("=" * 70)
    print("DEDUPLICATION")
    print("=" * 70)

    before_dedup = len(df)

    df = df.drop_duplicates(
       subset=[
           "manifest_id",
           "cleaned_text",
       ],
       keep="first",
    ).copy()

    after_dedup = len(df)

    print(
        f"Đã loại "
        f"{before_dedup - after_dedup} "
        "dòng trùng trong cùng manifest."
    )

    # --------------------------------------------------------
    # Metadata
    # --------------------------------------------------------

    df[
        "silver_processed_at"
    ] = datetime.now(
        timezone.utc
    ).isoformat()

    df = df[
        SILVER_COLUMNS
    ].copy()

    df.reset_index(
        drop=True,
        inplace=True,
    )

    print()
    print("=" * 70)
    print("SILVER PREVIEW")
    print("=" * 70)

    print(
        f"Số dòng Silver: {len(df)}"
    )

    print(
        f"Số document: "
        f"{df['document_id'].nunique()}"
    )

    # --------------------------------------------------------
    # Rebuild toàn bộ
    # --------------------------------------------------------

    write_deltalake(
        SILVER_PATH,
        df,
        mode="overwrite",
        schema_mode="overwrite",
    )

    print(
        f"Đã ghi Silver Delta tại: "
        f"{SILVER_PATH}"
    )


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":

    run_bulk_transform()
