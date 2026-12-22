import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

DB_CONFIG = {
    "host": os.getenv("YHCT_DB_HOST", "localhost"),
    "port": int(os.getenv("YHCT_DB_PORT", "5432")),
    "dbname": os.getenv("YHCT_DB_NAME", os.getenv("POSTGRES_DB", "yhct_db")),
    "user": os.getenv("YHCT_DB_USER", os.getenv("POSTGRES_USER", "postgres")),
    "password": os.getenv("YHCT_DB_PASSWORD", os.getenv("POSTGRES_PASSWORD")),
}

MINIO_ENDPOINT = os.getenv("YHCT_MINIO_ENDPOINT", "localhost:9000")
MINIO_ACCESS_KEY = os.getenv("YHCT_MINIO_ACCESS_KEY", os.getenv("MINIO_ROOT_USER"))
MINIO_SECRET_KEY = os.getenv("YHCT_MINIO_SECRET_KEY", os.getenv("MINIO_ROOT_PASSWORD"))
MINIO_BUCKET = os.getenv("YHCT_MINIO_BUCKET", "data-raw")

MANIFEST_PATH = (
    PROJECT_ROOT
    / "bronze"
    / "_manifest"
    / "data_manifest_v1.csv"
)

BRONZE_DELTA_PATH = (
    PROJECT_ROOT
    / "delta-tables"
    / "bronze_raw_text"
)

SILVER_DELTA_PATH = (
    PROJECT_ROOT
    / "delta-tables"
    / "silver_cleaned"
)
