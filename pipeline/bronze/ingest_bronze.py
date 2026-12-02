import os
from datetime import datetime, timezone

import pandas as pd
from deltalake import DeltaTable, write_deltalake

from pipeline.bronze.parsers import parse_file


MANIFEST_PATH = "bronze/_manifest/data_manifest_v1.csv"

DELTA_PATH = "delta-tables/bronze_raw_text"


# ============================================================
# HELPER: KIỂM TRA MANIFEST ĐÃ INGEST CHƯA
# ============================================================

def manifest_already_ingested(
    manifest_id: str,
    delta_path: str = DELTA_PATH,
) -> bool:
    """
    Kiểm tra một manifest_id đã tồn tại
    trong Bronze Delta hay chưa.

    manifest_id đại diện cho một file/version cụ thể.
    """

    if not os.path.exists(delta_path):

        return False

    try:

        df = DeltaTable(
            delta_path
        ).to_pandas(
            columns=[
                "manifest_id"
            ]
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
# INGEST ĐÚNG 1 DOCUMENT / VERSION
# ============================================================

def ingest_single_document(
    *,
    document_id: str,
    manifest_id: str,
    file_name: str,
    local_file_path: str,
    delta_path: str = DELTA_PATH,
):
    """
    Parse đúng một tài liệu và append vào Bronze Delta.

    Parameters
    ----------
    document_id:
        Ví dụ SRC-10.

    manifest_id:
        ID của đúng version trong manifest.

    file_name:
        Tên file gốc.

    local_file_path:
        Đường dẫn local thực tế để parser đọc.

    Returns
    -------
    dict
        Thông tin kết quả ingestion.
    """

    # --------------------------------------------------------
    # 1. Kiểm tra file local
    # --------------------------------------------------------

    if not os.path.exists(
        local_file_path
    ):

        raise FileNotFoundError(
            "Không tìm thấy file local: "
            f"{local_file_path}"
        )

    # --------------------------------------------------------
    # 2. Idempotency
    # --------------------------------------------------------

    if manifest_already_ingested(
        manifest_id,
        delta_path,
    ):

        return {
            "document_id":
                document_id,

            "manifest_id":
                manifest_id,

            "status":
                "already_ingested",

            "records":
                0,
        }

    # --------------------------------------------------------
    # 3. Parse file
    # --------------------------------------------------------

    parsed = parse_file(
        local_file_path
    )

    if not parsed:

        raise RuntimeError(
            f"Parser không tạo được dữ liệu: "
            f"{file_name}"
        )

    # --------------------------------------------------------
    # 4. Chuyển thành Bronze records
    # --------------------------------------------------------

    ingest_timestamp = (
        datetime.now(
            timezone.utc
        ).isoformat()
    )

    records = []

    for item in parsed:

        records.append({
            "document_id":
                document_id,

            "manifest_id":
                manifest_id,

            "file_name":
                file_name,

            "page_or_section":
                item["page_or_section"],

            "raw_text":
                item["raw_text"],

            "ingest_timestamp":
                ingest_timestamp,
        })

    bronze_df = pd.DataFrame(
        records
    )

    # Giữ đúng schema Bronze hiện tại.
    bronze_df = bronze_df[
        [
            "document_id",
            "manifest_id",
            "file_name",
            "page_or_section",
            "raw_text",
            "ingest_timestamp",
        ]
    ]

    # --------------------------------------------------------
    # 5. Append, KHÔNG overwrite
    # --------------------------------------------------------

    write_deltalake(
        delta_path,
        bronze_df,
        mode="append",
    )

    return {
        "document_id":
            document_id,

        "manifest_id":
            manifest_id,

        "status":
            "ingested",

        "records":
            len(bronze_df),
    }


# ============================================================
# BULK INGESTION CŨ
# ============================================================

def run_bulk_ingestion():
    """
    Giữ lại cách chạy bulk cũ.

    Dùng khi cần rebuild toàn bộ Bronze từ manifest.

    Chú ý:
    - Hàm này dùng mode=overwrite.
    - Không dùng cho incremental API.
    """

    manifest_df = pd.read_csv(
        MANIFEST_PATH
    )

    records = []

    for _, row in (
        manifest_df.iterrows()
    ):
        if row["status"] == "retired":
            continue

        file_name = row[
            "file_name"
        ]

        manifest_id = row[
            "manifest_id"
        ]

        storage_path = row[
            "storage_path"
        ]

        # MIRAGE benchmark riêng
        if (
            row["dataset_group"]
            != "yhct-corpus"
        ):

            print(
                f"⏭️ Bỏ qua benchmark: "
                f"{file_name}"
            )

            continue

        # ----------------------------------------------------
        # Bulk mode hiện tại vẫn yêu cầu file local
        # ----------------------------------------------------

        if not os.path.exists(
            storage_path
        ):

            print(
                f"❌ Không tìm thấy file: "
                f"{storage_path}"
            )

            continue

        try:

            parsed = parse_file(
                storage_path
            )

            ingest_timestamp = (
                datetime.now(
                    timezone.utc
                ).isoformat()
            )

            for item in parsed:

                records.append({
                    "document_id":
                        row["source_id"],

                    "manifest_id":
                        manifest_id,

                    "file_name":
                        file_name,

                    "page_or_section":
                        item[
                            "page_or_section"
                        ],

                    "raw_text":
                        item[
                            "raw_text"
                        ],

                    "ingest_timestamp":
                        ingest_timestamp,
                })

            print(
                f"✅ Đã xử lý: "
                f"{file_name} "
                f"({len(parsed)} đoạn)"
            )

        except Exception as exc:

            print(
                f"❌ Lỗi khi xử lý "
                f"{file_name}: "
                f"{exc}"
            )

    if not records:

        raise RuntimeError(
            "Không có dữ liệu Bronze để ghi. "
            "Kiểm tra storage_path và parser."
        )

    bronze_df = pd.DataFrame(
        records
    )

    bronze_df = bronze_df[
        [
            "document_id",
            "manifest_id",
            "file_name",
            "page_or_section",
            "raw_text",
            "ingest_timestamp",
        ]
    ]

    print()

    print(
        "========================================"
    )

    print(
        "Bronze bulk ingestion hoàn tất"
    )

    print(
        "Số records:",
        len(bronze_df)
    )

    print(
        "Số documents:",
        bronze_df[
            "document_id"
        ].nunique()
    )

    print(
        "========================================"
    )

    write_deltalake(
        DELTA_PATH,
        bronze_df,
        mode="overwrite",
    )

    print(
        f"✅ Delta Table đã ghi tại: "
        f"{DELTA_PATH}"
    )


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":

    run_bulk_ingestion()
