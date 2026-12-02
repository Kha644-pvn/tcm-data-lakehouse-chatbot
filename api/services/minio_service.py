from io import BytesIO
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from minio import Minio
from minio.error import S3Error

from api.config import (
    MINIO_ACCESS_KEY,
    MINIO_BUCKET,
    MINIO_ENDPOINT,
    MINIO_SECRET_KEY,
)


# ============================================================
# MINIO CLIENT
# ============================================================

client = Minio(
    MINIO_ENDPOINT,
    access_key=MINIO_ACCESS_KEY,
    secret_key=MINIO_SECRET_KEY,
    secure=False,
)


# ============================================================
# CHECK BUCKET
# ============================================================

def ensure_bucket_exists():
    """
    Kiểm tra bucket chứa PDF nguồn có tồn tại không.

    Không tự tạo bucket mới để tránh che giấu lỗi cấu hình.
    """

    if not client.bucket_exists(
        MINIO_BUCKET
    ):
        raise RuntimeError(
            f"MinIO bucket không tồn tại: "
            f"{MINIO_BUCKET}"
        )


# ============================================================
# UPLOAD
# ============================================================

def upload_bytes(
    object_name: str,
    content: bytes,
    content_type: str = "application/octet-stream",
):
    """
    Upload bytes vào bucket chứa PDF nguồn.

    object_name ví dụ:
        yhct-corpus/api/SRC-10/v1.0/file.pdf

    Chú ý:
        object_name là khóa tương đối bên trong bucket.
    """

    ensure_bucket_exists()

    client.put_object(
        bucket_name=MINIO_BUCKET,
        object_name=object_name,
        data=BytesIO(content),
        length=len(content),
        content_type=content_type,
    )

    return {
        "bucket": MINIO_BUCKET,
        "object_name": object_name,
        "size_bytes": len(content),
    }


# ============================================================
# CHECK OBJECT
# ============================================================

def get_object_info(
    object_name: str,
):
    """
    Lấy metadata của object đã upload.
    """

    ensure_bucket_exists()

    stat = client.stat_object(
        MINIO_BUCKET,
        object_name,
    )

    return {
        "object_name": stat.object_name,
        "size": stat.size,
        "etag": stat.etag,
        "content_type": stat.content_type,
    }


# ============================================================
# DELETE TEST OBJECT
# ============================================================

def remove_object(
    object_name: str,
):
    """
    Chỉ dùng khi cần xóa object test do chính mình vừa tạo.
    """

    ensure_bucket_exists()

    client.remove_object(
        MINIO_BUCKET,
        object_name,
    )

def storage_path_to_object_name(
    storage_path: str,
) -> str:
    """
    Chuyển storage_path trong manifest/database
    thành object key thật trong MinIO.

    Ví dụ:

    bronze/yhct-corpus/api/SRC-10/v2.0/file.pdf

    ->

    yhct-corpus/api/SRC-10/v2.0/file.pdf
    """

    normalized = (
        storage_path
        .replace("\\", "/")
        .strip("/")
    )

    # Manifest và PostgreSQL dùng bronze/ làm tiền tố đường dẫn nguồn.
    for prefix in (f"{MINIO_BUCKET}/", "bronze/"):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
            break

    if not normalized:
        raise ValueError(
            "storage_path không hợp lệ."
        )

    return normalized


def download_to_temp(
    storage_path: str,
) -> str:
    """
    Download một object từ MinIO
    về thư mục tạm local.

    Trả về đường dẫn local để parser sử dụng.
    """

    ensure_bucket_exists()

    object_name = (
        storage_path_to_object_name(
            storage_path
        )
    )

    file_name = (
        PurePosixPath(
            object_name
        ).name
    )

    if not file_name:
        raise ValueError(
            "Không xác định được tên file "
            "từ storage_path."
        )

    # Tạo thư mục temp riêng cho lần download này.
    temp_dir = Path(
        tempfile.mkdtemp(
            prefix="yhct_"
        )
    )

    local_path = (
        temp_dir
        / file_name
    )

    try:

        client.fget_object(
            bucket_name=
                MINIO_BUCKET,

            object_name=
                object_name,

            file_path=
                str(local_path),
        )

    except Exception:

        # Nếu download lỗi,
        # xóa luôn thư mục temp.
        shutil.rmtree(
            temp_dir,
            ignore_errors=True,
        )

        raise

    return str(local_path)

def cleanup_temp_file(
    local_file_path: str,
):
    """
    Xóa file tạm và thư mục temp
    sau khi parser xử lý xong.
    """

    path = Path(
        local_file_path
    )

    parent = path.parent

    if path.exists():
        path.unlink()

    # Chỉ xóa folder temp do service tạo.
    if (
        parent.exists()
        and parent.name.startswith(
            "yhct_"
        )
    ):

        shutil.rmtree(
            parent,
            ignore_errors=True,
        )