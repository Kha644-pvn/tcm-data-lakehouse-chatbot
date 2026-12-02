# Trình diễn Spark ETL YHCT trên Airflow

Mở [Apache Airflow](http://localhost:8088), chọn DAG `yhct_lakehouse_spark_etl`, bấm **Trigger DAG**, rồi mở lần chạy vừa tạo ở tab **Graph**. Bấm một task để xem trạng thái, số lần thử và **Logs**.

[Lượt chạy với sáu nguồn](http://localhost:8088/dags/yhct_lakehouse_spark_etl/runs/corpus_6_sources_20261123) dùng phạm vi hiện hành. [Lượt demo trước khi thu gọn nguồn](http://localhost:8088/dags/yhct_lakehouse_spark_etl/runs/demo_yhct_spark_etl) và [lượt chạy lại cũ](http://localhost:8088/dags/yhct_lakehouse_spark_etl/runs/demo_yhct_idempotency) ghi kết quả của bộ chín nguồn.

| Task | Nội dung có thể trình bày từ log |
| --- | --- |
| `check_inputs_and_baselines` | Đọc Bronze Delta version 0, lọc sáu nguồn hoạt động và đối chiếu Silver, lineage và chỉ số Gold V2 trong cùng phạm vi. |
| `bronze_to_silver` | Spark làm sạch và loại trùng. Bronze trong phạm vi có 1.386 đoạn, Silver giữ 1.378 đoạn. |
| `silver_to_gold` | Spark đọc bảng Silver đã lưu và tạo `dim_document` (6 dòng), `fact_cleaned_passage` (1.378 dòng), `fact_document_quality` (6 dòng). |
| `verify_delta_outputs` | Đọc lại bốn bảng Delta trên MinIO và in đường dẫn, số dòng và phiên bản. |

Airflow điều phối, ghi trạng thái và lưu log. Spark chạy các phép biến đổi trên cụm Spark Standalone. Bản trình diễn dùng Bronze đã nạp sẵn trên MinIO. Bản danh mục được gắn chỉ đọc từ `bronze/_manifest/data_manifest_v1.csv`, cùng nguồn đã dùng để xây Gold V2.

Task kiểm tra chạy trước khi ghi. Bảng Spark của bộ sáu nguồn nằm dưới `lakehouse-v2-dev/spark_etl`. Khi chạy lại với cùng dữ liệu, các task Silver và Gold đối chiếu nội dung đã lưu và ghi `IDEMPOTENT_SKIP` vào log. DAG được kích hoạt thủ công, mỗi lần một lượt. Tránh chạy PowerShell ở chế độ `commit` trong khi DAG đang chạy.

## Khởi động lại môi trường

Chạy từ thư mục dự án khi MinIO và mạng Docker của dự án đã hoạt động.

```powershell
docker compose -f compose.spark.yml up -d
.\run_spark_etl.ps1 -Mode check
docker compose -f compose.airflow.yml up --build -d
```

Lệnh Spark kiểm tra trước và khởi tạo cache JAR mà Airflow sử dụng. Hai Compose lấy thông tin MinIO từ `MINIO_ACCESS_KEY` và `MINIO_SECRET_KEY` trong phiên PowerShell, hoặc từ `MINIO_ROOT_USER` và `MINIO_ROOT_PASSWORD` của dự án.

Airflow dùng tài khoản `admin` với mật khẩu cục bộ được tạo tự động. Đọc mật khẩu trong PowerShell trên máy cá nhân trước khi chia sẻ màn hình.

```powershell
docker compose -f compose.airflow.yml exec -T airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated
```
