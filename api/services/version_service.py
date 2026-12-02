import hashlib
import re
from pathlib import Path


# ============================================================
# HASH
# ============================================================

def sha256_bytes(content: bytes) -> str:
    """
    Tính SHA-256 từ bytes.
    Dùng cho file nhận từ FastAPI UploadFile.
    """

    return hashlib.sha256(content).hexdigest()


def sha256_file(file_path: str | Path) -> str:
    """
    Tính SHA-256 của file local theo từng chunk,
    tránh đọc cả file lớn vào RAM.
    """

    file_path = Path(file_path)

    sha256 = hashlib.sha256()

    with open(file_path, "rb") as f:

        while True:

            chunk = f.read(
                1024 * 1024
            )

            if not chunk:
                break

            sha256.update(chunk)

    return sha256.hexdigest()


# ============================================================
# VERSION
# ============================================================

def next_version(
    current_version: str | None
) -> str:
    """
    Quy ước đơn giản cho đồ án:

    None   -> v1.0
    v1.0   -> v2.0
    v2.0   -> v3.0
    """

    if not current_version:
        return "v1.0"

    match = re.fullmatch(
        r"v(\d+)\.0",
        current_version.strip()
    )

    if not match:

        raise ValueError(
            f"Version không đúng format vN.0: "
            f"{current_version}"
        )

    major = int(
        match.group(1)
    )

    return f"v{major + 1}.0"


# ============================================================
# DATABASE LOOKUP
# ============================================================

def get_latest_version_record(
    conn,
    document_id: str,
):
    """
    Lấy version gần nhất đã được ghi nhận
    trong yhct_ops.document_version_history.
    """

    with conn.cursor() as cur:

        cur.execute(
            """
            SELECT
                document_id,
                version,
                file_hash_sha256,
                file_name,
                storage_path,
                created_at
            FROM yhct_ops.document_version_history
            WHERE document_id = %s
            ORDER BY created_at DESC, version_id DESC
            LIMIT 1
            """,
            (
                document_id,
            )
        )

        row = cur.fetchone()

    if row is None:
        return None

    return {
        "document_id": row[0],
        "version": row[1],
        "file_hash_sha256": row[2],
        "file_name": row[3],
        "storage_path": row[4],
        "created_at": row[5],
    }


# ============================================================
# CLASSIFY UPLOAD
# ============================================================

def classify_upload(
    conn,
    document_id: str,
    file_hash_sha256: str,
):
    """
    Phân loại file upload.

    Trả về một trong:

    NEW
    DUPLICATE
    NEW_VERSION
    """

    latest = get_latest_version_record(
        conn,
        document_id
    )

    # --------------------------------------------------------
    # Chưa từng có version nào
    # --------------------------------------------------------

    if latest is None:

        return {
            "action": "NEW",
            "version": "v1.0",
            "previous_version": None,
            "previous_hash": None,
        }

    # --------------------------------------------------------
    # File giống hệt version gần nhất
    # --------------------------------------------------------

    if (
        latest["file_hash_sha256"]
        == file_hash_sha256
    ):

        return {
            "action": "DUPLICATE",
            "version": latest["version"],
            "previous_version":
                latest["version"],
            "previous_hash":
                latest["file_hash_sha256"],
        }

    # --------------------------------------------------------
    # File thay đổi
    # --------------------------------------------------------

    return {
        "action": "NEW_VERSION",
        "version": next_version(
            latest["version"]
        ),
        "previous_version":
            latest["version"],
        "previous_hash":
            latest["file_hash_sha256"],
    }