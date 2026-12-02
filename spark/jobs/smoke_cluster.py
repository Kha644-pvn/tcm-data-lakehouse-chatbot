"""Stage 1: verify that Spark executes a real distributed job on Standalone."""
from pyspark.sql import SparkSession
from pyspark.sql import functions as F


def main():
    spark = SparkSession.builder.appName("YHCT-Spark-Cluster-Smoke").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    try:
        master = spark.sparkContext.master
        print(f"SPARK_VERSION: {spark.version}", flush=True)
        print(f"SPARK_MASTER: {master}", flush=True)
        if master != "spark://spark-master:7077":
            raise AssertionError(f"Not using Standalone Master: {master}")

        df = spark.range(0, 100000, 1, 4)
        result = df.agg(F.count("id").alias("n"), F.sum("id").alias("sum_id")).first()
        assert result["n"] == 100000, result
        assert result["sum_id"] == 4999950000, result
        print("PASS: Standalone cluster Spark SQL | rows=100000 | sum=4999950000", flush=True)
        print("Check http://localhost:8085 for registered worker(s).", flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
