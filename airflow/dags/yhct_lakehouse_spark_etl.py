from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

SPARK_SUBMIT = r"""
set -euo pipefail
package_dir=/opt/spark-ivy/jars
dependencies=(
    com.amazonaws_aws-java-sdk-bundle-1.12.262.jar
    io.delta_delta-spark_2.12-3.3.2.jar
    io.delta_delta-storage-3.3.2.jar
    org.antlr_antlr4-runtime-4.9.3.jar
    org.apache.hadoop_hadoop-aws-3.3.4.jar
    org.wildfly.openssl_wildfly-openssl-1.0.7.Final.jar
)
jars=()
for dependency in "${dependencies[@]}"; do
    jar="$package_dir/$dependency"
    if [[ ! -r "$jar" ]]; then
        echo "Missing Spark dependency: $jar. Run the Spark ETL check on spark-master first."
        exit 1
    fi
    jars+=("$jar")
done
jar_list=$(IFS=,; echo "${jars[*]}")
exec /opt/spark/bin/spark-submit \
    --master spark://spark-master:7077 \
    --deploy-mode client \
    --conf spark.driver.host=airflow \
    --conf spark.driver.bindAddress=0.0.0.0 \
    --conf spark.cores.max=2 \
    --conf spark.executor.cores=1 \
    --conf spark.executor.memory=1g \
    --jars "$jar_list" \
    --py-files /opt/spark/project/cleaning.py \
    /opt/spark/jobs/etl_silver_gold_spark.py --mode "$YHCT_ETL_MODE"
"""


def spark_task(task_id, mode, description):
    return BashOperator(
        task_id=task_id,
        bash_command=SPARK_SUBMIT,
        env={"YHCT_ETL_MODE": mode},
        append_env=True,
        do_xcom_push=False,
        doc_md=description,
    )


with DAG(
    dag_id="yhct_lakehouse_spark_etl",
    description="Spark Delta ETL: Bronze → Silver → Gold",
    start_date=pendulum.datetime(2026, 1, 1, tz="Asia/Ho_Chi_Minh"),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 1,
        "retry_delay": timedelta(minutes=1),
        "execution_timeout": timedelta(minutes=20),
    },
    tags=["yhct", "spark", "delta"],
) as dag:
    check = spark_task(
        "check_inputs_and_baselines",
        "check",
        "Kiểm tra sáu nguồn Bronze đang sử dụng và đối chiếu với Silver và Gold V2 trong cùng phạm vi.",
    )
    silver = spark_task(
        "bronze_to_silver",
        "silver",
        "Làm sạch và loại bản trùng. Bronze có 1.386 đoạn, Silver giữ 1.378 đoạn.",
    )
    gold = spark_task(
        "silver_to_gold",
        "gold",
        "Đọc Silver Delta, tạo ba bảng Gold về tài liệu, đoạn văn và chất lượng dữ liệu.",
    )
    verify = spark_task(
        "verify_delta_outputs",
        "verify",
        "Đọc lại bốn bảng Delta và ghi số dòng, phiên bản và vị trí MinIO vào log.",
    )
    check >> silver >> gold >> verify
