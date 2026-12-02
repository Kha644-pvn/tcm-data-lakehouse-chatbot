FROM apache/spark:3.5.7-scala2.12-java17-python3-ubuntu AS spark
FROM apache/airflow:3.1.8-python3.10

COPY --from=spark /opt/java/openjdk /opt/java/openjdk
COPY --from=spark /opt/spark /opt/spark
ENV JAVA_HOME=/opt/java/openjdk \
    SPARK_HOME=/opt/spark
