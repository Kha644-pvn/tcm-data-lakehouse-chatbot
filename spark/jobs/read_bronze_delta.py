"""Stage 2 (READ ONLY): Spark + Delta + Hadoop S3A read existing YHCT Bronze on MinIO.

This script never writes, deletes, VACUUMs, or upgrades table protocols.
Credentials are read by the S3A provider from the master/worker container environment.
"""
import os
from pyspark.sql import SparkSession, functions as F

from etl_silver_gold_spark import BRONZE, EXPECTED_BRONZE


def main():
    if not os.environ.get("AWS_ACCESS_KEY_ID") or not os.environ.get("AWS_SECRET_ACCESS_KEY"):
        raise RuntimeError("MinIO credentials missing inside spark-master container")

    spark = (
        SparkSession.builder
        .appName("YHCT-Spark-Read-Bronze-V2")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.hadoop.fs.s3a.endpoint", "http://minio:9000")
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config("spark.hadoop.fs.s3a.aws.credentials.provider", "com.amazonaws.auth.EnvironmentVariableCredentialsProvider")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    try:
        print("SPARK_VERSION:", spark.version, flush=True)
        print("SOURCE:", BRONZE, flush=True)
        df = spark.read.format("delta").option("versionAsOf", 0).load(BRONZE)
        df = df.filter(F.col("document_id").isin(*EXPECTED_BRONZE))
        df.createOrReplaceTempView("bronze_yhct")

        summary = spark.sql("""
            SELECT document_id, COUNT(*) AS total_passages
            FROM bronze_yhct
            GROUP BY document_id
            ORDER BY document_id
        """).collect()
        observed = {r["document_id"]: r["total_passages"] for r in summary}

        print("\nSpark SQL result (document_id -> passages):", flush=True)
        for document, count in observed.items():
            print(f"  {document} -> {count}", flush=True)
        print("TOTAL:", sum(observed.values()), flush=True)

        if observed != EXPECTED_BRONZE:
            raise AssertionError(f"Bronze reconciliation failed. Actual={observed}; expected={EXPECTED_BRONZE}")
        print(f"\nPASS: Spark SQL read-only Bronze V2 | {len(observed)} documents | {sum(observed.values())} passages", flush=True)
        print("PASS: Existing MinIO Delta table NOT modified", flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
