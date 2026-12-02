from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from api.config import MANIFEST_PATH


EXPECTED_COLUMNS = [
    "manifest_id",
    "file_name",
    "source_id",
    "source_url",
    "license_status",
    "file_hash_sha256",
    "file_size_bytes",
    "download_date",
    "downloaded_by",
    "storage_path",
    "dataset_group",
    "version",
    "status",
]


def load_manifest() -> pd.DataFrame:
    """
    Đọc manifest hiện tại và kiểm tra schema.
    """

    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            f"Không tìm thấy manifest: {MANIFEST_PATH}"
        )

    df = pd.read_csv(
        MANIFEST_PATH,
        dtype=str,
        keep_default_na=False,
    )

    missing = [
        col
        for col in EXPECTED_COLUMNS
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Manifest thiếu cột: {missing}"
        )

    return df


def find_by_hash(
    file_hash_sha256: str,
) -> list[dict]:
    """
    Tìm mọi row có cùng SHA-256.
    """

    df = load_manifest()

    matched = df[
        df["file_hash_sha256"]
        == file_hash_sha256
    ]

    return matched.to_dict(
        orient="records"
    )


def retired_source_ids() -> tuple[str, ...]:
    manifest = load_manifest()
    return tuple(sorted(set(manifest.loc[manifest["status"] == "retired", "source_id"])))


def baseline_source_ids() -> tuple[str, ...]:
    manifest = load_manifest()
    baseline = manifest["dataset_group"].eq("yhct-corpus") & manifest["manifest_id"].str.startswith("MF-")
    retired = set(manifest.loc[manifest["status"] == "retired", "source_id"])
    return tuple(sorted(set(manifest.loc[baseline, "source_id"]) - retired))


def find_by_source_id(
    source_id: str,
) -> list[dict]:
    """
    Lấy toàn bộ version của một source_id.
    """

    df = load_manifest()

    matched = df[
        df["source_id"]
        == source_id
    ]
    if matched["status"].eq("retired").any():
        return []

    return matched.to_dict(
        orient="records"
    )


def next_manifest_id(
    df: pd.DataFrame,
) -> str:
    """
    Sinh manifest_id tiếp theo.

    Hỗ trợ các dạng như:
      MAN-001
      MAN-0001

    Dựa trên số lớn nhất đang có.
    """

    max_number = 0

    for value in df[
        "manifest_id"
    ].tolist():

        value = str(
            value
        ).strip()

        if not value:
            continue

        digits = "".join(
            ch
            for ch in value
            if ch.isdigit()
        )

        if not digits:
            continue

        max_number = max(
            max_number,
            int(digits),
        )

    return (
        f"MAN-{max_number + 1:04d}"
    )

def remove_manifest_row(
    manifest_id: str,
) -> bool:
    """
    Xóa đúng 1 row theo manifest_id.

    Chỉ dùng để rollback nếu:
    - MinIO đã upload
    - manifest đã append
    - nhưng PostgreSQL insert thất bại
    """

    df = load_manifest()

    before = len(df)

    df = df[
        df["manifest_id"]
        != manifest_id
    ].copy()

    after = len(df)

    if before == after:
        return False

    df.to_csv(
        MANIFEST_PATH,
        index=False,
        encoding="utf-8-sig",
    )

    return True


def append_manifest_row(
    *,
    file_name: str,
    source_id: str,
    source_url: str,
    license_status: str,
    file_hash_sha256: str,
    file_size_bytes: int,
    storage_path: str,
    version: str,
    status: str = "uploaded",
    downloaded_by: str = "api",
    dataset_group: str = "yhct-corpus",
) -> dict:
    """
    Append đúng 1 row vào manifest.

    Không overwrite row cũ.
    Không tự deduplicate.
    Logic NEW/DUPLICATE/NEW_VERSION nằm ở version_service.
    """

    df = load_manifest()

    manifest_id = next_manifest_id(
        df
    )

    new_row = {
        "manifest_id":
            manifest_id,

        "file_name":
            file_name,

        "source_id":
            source_id,

        "source_url":
            source_url,

        "license_status":
            license_status,

        "file_hash_sha256":
            file_hash_sha256,

        "file_size_bytes":
            str(file_size_bytes),

        "download_date":
            date.today().isoformat(),

        "downloaded_by":
            downloaded_by,

        "storage_path":
            storage_path,

        "dataset_group":
            dataset_group,

        "version":
            version,

        "status":
            status,
    }

    new_df = pd.concat(
        [
            df,
            pd.DataFrame(
                [new_row]
            ),
        ],
        ignore_index=True,
    )

    # Giữ đúng thứ tự cột hiện tại.
    new_df = new_df[
        EXPECTED_COLUMNS
    ]

    new_df.to_csv(
        MANIFEST_PATH,
        index=False,
        encoding="utf-8-sig",
    )

    return new_row
