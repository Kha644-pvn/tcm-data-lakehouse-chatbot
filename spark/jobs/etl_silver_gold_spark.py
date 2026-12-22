"""YHCT Lakehouse V2 - Spark batch ETL candidate, NO changes to existing tables.

Read:  Delta V2 tables on MinIO and the audited source registry.
Transform: existing cleaning.py executed as distributed Spark Python UDF;
           Spark DataFrame window dedup; Spark SQL/DataFrame Gold mart.
Write: optional NEW Spark candidate tables under lakehouse-v2-dev only.

--mode check: NO WRITES. --mode commit: create-or-semantic-verify only.
--mode bronze-check: read and validate only the Bronze snapshot and its manifest.
Airflow uses silver, gold and verify to report separate stages.
One Spark driver at a time. Do not use as concurrent/multi-writer production ETL.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
from pathlib import Path
from pyspark.sql import SparkSession, functions as F, Window
from pyspark.sql.types import StringType, BooleanType

BRONZE = "s3a://lakehouse-v2-dev/bronze/staging/yhct_raw_text_20261119T072644Z_a30beb97"
REFERENCE_SILVER = "s3a://lakehouse-v2-dev/silver/yhct_cleaned_v2"
MANIFEST = "/opt/spark/source-registry/data_manifest_v1.csv"
BASE = "s3a://lakehouse-v2-dev/spark_etl"
TARGETS = {
    "silver": f"{BASE}/silver/yhct_cleaned",
    "dim_document": f"{BASE}/gold/dim_document",
    "fact_cleaned_passage": f"{BASE}/gold/fact_cleaned_passage",
    "fact_document_quality": f"{BASE}/gold/fact_document_quality",
}
EXPECTED_BRONZE = {
    "SRC-03": 88, "SRC-05": 481, "SRC-06": 340,
    "SRC-07": 127, "SRC-08": 184, "SRC-09": 166,
}
EXPECTED_SILVER = {
    "SRC-03": 88, "SRC-05": 481, "SRC-06": 340,
    "SRC-07": 119, "SRC-08": 184, "SRC-09": 166,
}
BRONZE_ROWS = sum(EXPECTED_BRONZE.values())
SILVER_ROWS = sum(EXPECTED_SILVER.values())
EXCLUDED_ROWS = BRONZE_ROWS - SILVER_ROWS
DOCUMENT_COUNTS = dict.fromkeys(EXPECTED_BRONZE, 1)
CORE = ["document_id", "manifest_id", "file_name", "page_or_section", "raw_text", "cleaned_text"]


def spark_session():
    if not (os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY")):
        raise RuntimeError("MinIO variables AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY not set")
    spark = (
        SparkSession.builder
        .appName("YHCT-Spark-ETL-Bronze-Silver-Gold-DEV")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.hadoop.fs.s3a.endpoint", "http://minio:9000")
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config("spark.hadoop.fs.s3a.aws.credentials.provider", "com.amazonaws.auth.EnvironmentVariableCredentialsProvider")
        .config("spark.delta.logStore.s3a.impl", "io.delta.storage.S3SingleDriverLogStore")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    return spark


def source_clean(text):
    # Worker imports the *user's existing cleaning.py* distributed via --py-files.
    from cleaning import clean_text
    return clean_text(text)


def source_is_valid(text):
    from cleaning import is_valid_passage
    return bool(is_valid_passage(text))


def doc_counts(df):
    return {str(r["document_id"]): int(r["n"]) for r in
            df.groupBy("document_id").agg(F.count(F.lit(1)).alias("n")).collect()}


def assert_equal_bag(left, right, cols, description):
    """Duplicate-sensitive compare, independent of physical row order."""
    l = left.select(*cols)
    r = right.select(*cols)
    missing = l.exceptAll(r)
    extra = r.exceptAll(l)
    bad_l = missing.limit(1).count()
    bad_r = extra.limit(1).count()
    if bad_l or bad_r:
        print(f"FAIL: {description} missing_from_right={bad_l} extra_in_right={bad_r}", flush=True)
        print("Left-only examples:", flush=True)
        missing.select(*cols[:min(4, len(cols))]).show(3, truncate=60)
        print("Right-only examples:", flush=True)
        extra.select(*cols[:min(4, len(cols))]).show(3, truncate=60)
        raise AssertionError(f"{description}: Spark data differs from audited baseline")
    print(f"PASS: {description}", flush=True)


def existing_delta(spark, path):
    """Return whether a path has a delta log; reject non-table contents."""
    fs_path = spark._jvm.org.apache.hadoop.fs.Path(path)
    fs = fs_path.getFileSystem(spark._jsc.hadoopConfiguration())
    if not fs.exists(fs_path):
        return False
    children = fs.listStatus(fs_path)
    if not children:
        return False
    delta_log = spark._jvm.org.apache.hadoop.fs.Path(path.rstrip("/") + "/_delta_log")
    if not fs.exists(delta_log):
        raise RuntimeError(f"Target prefix exists but has no _delta_log; refusing to overwrite: {path}")
    return True


def save_once(spark, df, path, name):
    """One-driver single-writer create-only; rerun verifies semantic equality."""
    # Immutable output; even retries must not generate versions or row duplicates.
    if existing_delta(spark, path):
        stored = spark.read.format("delta").load(path)
        if set(stored.columns) != set(df.columns):
            raise RuntimeError(f"{name}: existing schema differs: {stored.columns} vs {df.columns}")
        if stored.count() != df.count():
            raise RuntimeError(f"{name}: existing row count differs")
        assert_equal_bag(df, stored, sorted(df.columns), f"{name} target idempotency")
        print(f"PASS: {name} IDEMPOTENT_SKIP | rows={df.count()} | {path}", flush=True)
    else:
        print(f"WRITE: {name} -> {path}", flush=True)
        df.coalesce(1).write.format("delta").mode("errorifexists").save(path)
        stored = spark.read.format("delta").load(path)
        if stored.count() != df.count():
            raise RuntimeError(f"{name}: readback count differs")
        assert_equal_bag(df, stored, sorted(df.columns), f"{name} Delta readback")
        print(f"PASS: {name} CREATED | rows={df.count()}", flush=True)


def read_bronze(spark):
    # Lineage in the Silver output refers to the audited Bronze snapshot.
    bronze = spark.read.format("delta").option("versionAsOf", 0).load(BRONZE)
    bronze = bronze.filter(F.col("document_id").isin(*EXPECTED_BRONZE))
    counts = doc_counts(bronze)
    if counts != EXPECTED_BRONZE:
        raise AssertionError(f"Bronze document counts changed: {counts}")
    print(f"PASS: Bronze Delta version 0 | {BRONZE_ROWS} rows | {len(counts)} active documents", flush=True)
    return bronze


def read_main_registry(spark, bronze):
    # The small registry is mounted on the driver. Distribute its rows to Spark.
    columns = ["source_id", "manifest_id", "file_name", "storage_path", "version",
               "file_hash_sha256", "file_size_bytes", "license_status"]
    with Path(MANIFEST).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        missing_columns = (set(columns) | {"status"}) - set(reader.fieldnames or [])
        if missing_columns:
            raise ValueError(f"Source registry columns missing: {sorted(missing_columns)}")
        records = list(reader)
    counts = {}
    rows = []
    for record in records:
        source = record["source_id"]
        if source in EXPECTED_BRONZE and record["status"] != "retired":
            if None in record or any(not record[column] for column in columns):
                raise ValueError(f"Incomplete source registry record for {source}")
            counts[source] = counts.get(source, 0) + 1
            rows.append(tuple(record[column] for column in columns))
    missing = sorted(set(EXPECTED_BRONZE) - counts.keys())
    duplicates = sorted(source for source, count in counts.items() if count > 1)
    print(f"Source registry: total={len(records)} main={len(rows)} "
          f"missing={missing} duplicates={duplicates}", flush=True)
    if missing or duplicates:
        raise AssertionError("Source registry requires one record per main source")
    main = spark.createDataFrame(rows, columns)

    keys = bronze.select(F.col("document_id").alias("source_id"),
                         "manifest_id", "file_name").distinct()
    if keys.count() != len(EXPECTED_BRONZE):
        raise AssertionError("More than one manifest/version per main document")
    if keys.join(main, ["source_id", "manifest_id", "file_name"], "left_anti").take(1):
        raise AssertionError("Bronze manifest mapping does not match source registry")
    print(f"PASS: Source registry matches {len(counts)} Bronze document/manifest/file keys", flush=True)
    return main


def build_silver(spark, bronze):
    # Check module on driver before attempting the distributed UDF.
    import cleaning
    cleaner_path = Path(cleaning.__file__)
    print("Cleaning module:", str(cleaner_path), flush=True)
    print("Cleaning SHA256:", hashlib.sha256(cleaner_path.read_bytes()).hexdigest(), flush=True)
    assert callable(cleaning.clean_text) and callable(cleaning.is_valid_passage)

    baseline = spark.read.format("delta").load(REFERENCE_SILVER)
    baseline = baseline.filter(F.col("document_id").isin(*EXPECTED_SILVER))
    if doc_counts(baseline) != EXPECTED_SILVER:
        raise AssertionError(f"Reference Silver counts changed: {doc_counts(baseline)}")
    print(f"PASS: Audited Silver reference {SILVER_ROWS} rows in scope", flush=True)

    # Distributed Spark UDF: reuse the same exact project cleaning rules.
    clean_udf = F.udf(source_clean, StringType())
    valid_udf = F.udf(source_is_valid, BooleanType())
    cleaned = bronze.withColumn("cleaned_text", clean_udf(F.col("raw_text")))
    cleaned = cleaned.filter(valid_udf(F.col("cleaned_text")))
    # Deduplicate globally by cleaned_text, using deterministic lineage order.
    order = [F.col(x).asc_nulls_last() for x in
             ["document_id", "manifest_id", "page_or_section", "raw_text"]]
    win = Window.partitionBy("cleaned_text").orderBy(*order)
    silver = cleaned.withColumn("_dedup_rn", F.row_number().over(win))
    silver = silver.filter(F.col("_dedup_rn") == F.lit(1)).drop("_dedup_rn")
    silver = silver.drop("__index_level_0__")
    silver = silver.withColumn("bronze_source_uri", F.lit(BRONZE))
    silver = silver.withColumn("bronze_source_version", F.lit(0).cast("long"))
    # Select only well-defined deterministic fields (avoid timestamps changing on retries).
    silver = silver.select("document_id", "manifest_id", "file_name", "page_or_section",
                           "raw_text", "cleaned_text", "ingest_timestamp",
                           "bronze_source_uri", "bronze_source_version")
    silver.cache()
    if doc_counts(silver) != EXPECTED_SILVER:
        raise AssertionError(f"Spark Silver counts differ: {doc_counts(silver)}")
    if silver.filter(F.col("cleaned_text").isNull() |
                     (F.length(F.trim(F.col("cleaned_text"))) == 0)).count() > 0:
        raise AssertionError("Spark Silver has empty cleaned text")
    assert_equal_bag(baseline, silver, CORE, "Spark Silver vs audited Silver V2 exact text")
    print(f"PASS: Spark Bronze -> Silver | {SILVER_ROWS} rows | {EXCLUDED_ROWS} pages excluded", flush=True)
    return silver


def build_gold(spark, bronze, silver):
    main = read_main_registry(spark, bronze)
    bcounts = bronze.groupBy("document_id").agg(F.count(F.lit(1)).cast("long").alias("bronze_passages"))
    scounts = silver.groupBy("document_id").agg(F.count(F.lit(1)).cast("long").alias("silver_passages"))
    meta = (main.select(F.col("source_id").alias("document_id"),
                        "manifest_id", "file_name", "storage_path", "version",
                        "file_hash_sha256", "file_size_bytes", "license_status")
            .join(bcounts, "document_id").join(scounts, "document_id"))
    dim = meta.select("document_id", "manifest_id", "file_name",
                      F.concat(F.lit("s3://"), F.col("storage_path")).alias("source_uri"),
                      F.col("version").alias("source_version"),
                      F.lower(F.col("file_hash_sha256")).alias("source_sha256"),
                      F.col("file_size_bytes").cast("long").alias("source_size_bytes"),
                      "license_status", "bronze_passages", "silver_passages",
                      (F.col("bronze_passages")-F.col("silver_passages")).alias("excluded_passages"))

    # Spark SQL generates a normalized fact table with reproducible IDs.
    silver.createOrReplaceTempView("silver_current")
    fact = spark.sql("""
        SELECT sha2(concat_ws('\u001f', document_id, manifest_id, page_or_section, raw_text), 256)
                   AS passage_id,
               document_id, manifest_id, page_or_section, cleaned_text,
               CAST(length(cleaned_text) AS BIGINT) AS character_count
          FROM silver_current
    """).withColumn(
        "token_count", F.size(F.split(F.trim(F.col("cleaned_text")), r"\s+")).cast("long")
    )
    if fact.select("passage_id").distinct().count() != SILVER_ROWS:
        raise AssertionError("Gold fact contains duplicate passage_id")
    quality = (silver.groupBy("document_id")
               .agg(F.count(F.lit(1)).cast("long").alias("silver_passages"),
                    F.sum(F.length("cleaned_text")).cast("long").alias("silver_total_characters"),
                    F.round(F.avg(F.length("cleaned_text")), 4).alias("silver_avg_characters"),
                    F.sum(F.when(F.length("cleaned_text") < 20, 1).otherwise(0))
                     .cast("long").alias("silver_short_passages_lt20"),
                    F.sum(F.size(F.split(F.trim("cleaned_text"), r"\s+")))
                     .cast("long").alias("token_count"))
               .join(bcounts, "document_id")
               .withColumn("excluded_passages", F.col("bronze_passages")-F.col("silver_passages"))
               .withColumn("retention_pct", F.round(F.lit(100.0)*F.col("silver_passages") /
                                                        F.col("bronze_passages"), 4)))
    if doc_counts(dim) != DOCUMENT_COUNTS or doc_counts(quality) != DOCUMENT_COUNTS or doc_counts(fact) != EXPECTED_SILVER:
        raise AssertionError("Spark Gold output counts are incorrect")
    if quality.agg(F.sum("excluded_passages").alias("n")).first()["n"] != EXCLUDED_ROWS:
        raise AssertionError(f"Gold excluded count != {EXCLUDED_ROWS}")
    if fact.join(dim.select("document_id"), "document_id", "left_anti").count() != 0:
        raise AssertionError("Gold fact foreign key missing")
    # Reconcile the Spark-created Gold business metrics with audited Gold V2.
    old_dim = spark.read.format("delta").load(
        "s3a://lakehouse-v2-dev/gold/dim_document_v2")
    old_fact = spark.read.format("delta").load(
        "s3a://lakehouse-v2-dev/gold/fact_cleaned_passage_v2")
    old_quality = spark.read.format("delta").load(
        "s3a://lakehouse-v2-dev/gold/fact_document_quality_v2")
    def active(df):
        return df.filter(F.col("document_id").isin(*EXPECTED_BRONZE))

    assert_equal_bag(dim, active(old_dim),
                     ["document_id", "manifest_id", "file_name", "source_sha256",
                      "bronze_passages", "silver_passages"],
                     "Spark dim_document vs Gold V2 source lineage")
    assert_equal_bag(fact, active(old_fact),
                     ["document_id", "manifest_id", "page_or_section", "cleaned_text"],
                     "Spark fact_cleaned_passage vs Gold V2 text")
    assert_equal_bag(quality, active(old_quality),
                     ["document_id", "bronze_passages", "silver_passages",
                      "excluded_passages", "silver_total_characters",
                      "silver_short_passages_lt20"],
                     "Spark fact_document_quality vs Gold V2 metrics")
    print(f"PASS: Spark SQL Gold | documents={len(DOCUMENT_COUNTS)} | passages={SILVER_ROWS}", flush=True)
    print(f"PASS: Spark SQL Gold quality | excluded={EXCLUDED_ROWS}", flush=True)
    return {"dim_document": dim, "fact_cleaned_passage": fact, "fact_document_quality": quality}


def verify_targets(spark):
    """Confirm all outputs are readable and retain the expected counts."""
    for name, uri in TARGETS.items():
        version = spark.sql(f"DESCRIBE HISTORY delta.`{uri}` LIMIT 1").first()["version"]
        counts = doc_counts(spark.read.format("delta").option("versionAsOf", version).load(uri))
        expected = EXPECTED_SILVER if name in ("silver", "fact_cleaned_passage") else DOCUMENT_COUNTS
        if counts != expected:
            raise AssertionError(f"{name}: expected {expected}, found {counts}")
        print(f"PASS: {name} | {sum(counts.values())} rows | Delta version {version} | {uri}", flush=True)


def main(mode):
    print("=" * 75)
    print("YHCT | SPARK ETL BRONZE -> SILVER -> GOLD |", mode.upper(), flush=True)
    print("Spark output target:", BASE, flush=True)
    print("Original Bronze/Silver/Gold tables are READ ONLY", flush=True)
    print("=" * 75)
    spark = spark_session()
    try:
        if mode == "verify":
            verify_targets(spark)
        elif mode == "bronze-check":
            bronze = read_bronze(spark)
            read_main_registry(spark, bronze)
            print(", ".join(sorted(EXPECTED_BRONZE)), flush=True)
        else:
            bronze = read_bronze(spark)
            if mode == "gold":
                silver = spark.read.format("delta").load(TARGETS["silver"])
                if doc_counts(silver) != EXPECTED_SILVER:
                    raise AssertionError("Candidate Silver counts are incorrect")
            else:
                silver = build_silver(spark, bronze)

            if mode == "silver":
                save_once(spark, silver, TARGETS["silver"], "silver")
            else:
                gold = build_gold(spark, bronze, silver)
                if mode == "commit":
                    save_once(spark, silver, TARGETS["silver"], "silver")
                if mode in ("commit", "gold"):
                    for name, df in gold.items():
                        save_once(spark, df, TARGETS[name], name)
        print(f"SPARK ETL {mode.upper()}: PASS", flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=("check", "bronze-check", "commit", "silver", "gold", "verify"),
        default="check",
    )
    args = parser.parse_args()
    main(args.mode)
