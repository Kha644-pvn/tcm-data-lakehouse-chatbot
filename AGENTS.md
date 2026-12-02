# Hướng dẫn cho agent trong dự án YHCT

Áp dụng cho kho mã Data Lakehouse tài liệu Y học cổ truyền. Đọc [README và sơ đồ hai luồng](README.md) để tìm lệnh khởi chạy và xem kiến trúc. Kiểm tra mã thực tế trước khi sửa.

## Kiến trúc đang chạy

- **Tài liệu có sẵn.** PDF nguồn đi qua trích xuất văn bản hoặc OCR trước khi vào Bronze. DAG `yhct_lakehouse_spark_etl` đọc bản Bronze cố định trên MinIO và lọc sáu nguồn đang dùng. Airflow điều phối các bước kiểm tra đầu vào, Bronze → Silver, Silver → Gold và đọc lại Delta. Spark ghi các bảng trình diễn vào `s3a://lakehouse-v2-dev/spark_etl/`.
- **Tài liệu mới.** `POST /documents/upload` lưu PDF gốc vào MinIO và đăng ký phiên bản. `POST /processing/{document_id}/run-pipeline` xử lý Bronze và Silver Delta cục bộ đến `rag_ready`. Bước lập chỉ mục dùng `rag.indexing.index_single_document(document_id, version)` để chia đoạn, tạo embedding và ghi Qdrant. Chatbot Streamlit gọi `POST /rag/answer`.
- **Trích dẫn.** Câu trả lời hiện lấy đoạn và metadata từ Qdrant. API truy vết tra Silver và hồ sơ nguồn, phiên bản. Gold Delta có dữ liệu để đối chiếu nhưng chưa nối với chatbot. Gold Delta phân tích và schema nghiệp vụ `yhct_gold` trong PostgreSQL phục vụ các mục đích riêng. Nếu nối Gold vào luồng trích dẫn, kiểm tra sự khác nhau giữa cách sinh `passage_id` của API và Spark.

## Tìm mã theo nhiệm vụ

| Nhiệm vụ | Điểm bắt đầu |
| --- | --- |
| Nạp PDF, trạng thái, phiên bản và truy vết | `api/routers/`, `api/services/ingestion_service.py`, `api/config.py`, `pipeline/bronze/`, `pipeline/silver/`, [hợp đồng API](docs/04_api_contract.md) |
| Spark ETL và DAG | `spark/jobs/etl_silver_gold_spark.py`, `airflow/dags/yhct_lakehouse_spark_etl.py`, [hướng dẫn Airflow](docs/demo_airflow_spark_etl.md) |
| Lập chỉ mục, truy xuất và trả lời | `rag/indexing.py`, `rag/retrieval.py`, `rag/context_builder.py`, `rag/answer_service.py`, `chatbot/app.py` |
| Schema, metadata và nguồn | `schema/`, `source_registry/`, `bronze/_manifest/data_manifest_v1.csv` |
| Tái lập baseline và xem kết quả | `tools/lakehouse/`, `reports/evidence/`. Dùng `archive/` để đối chiếu lịch sử khi cần. |

## Khi thay đổi pipeline

- Giữ hai luồng tách biệt trừ khi yêu cầu là tích hợp chúng. Kiểm tra đường dẫn Delta, phiên bản và manifest mà từng luồng đọc trước khi chẩn đoán thiếu dữ liệu. `rag_ready` và đã lập chỉ mục là hai mốc khác nhau.
- Giữ khả năng truy vết tới PDF gốc bằng mã tài liệu, phiên bản, manifest và trang hoặc mục. Kiểm tra cả nội dung và khóa nguồn khi sửa quy tắc làm sạch, dedup hoặc trích dẫn.
- Dùng chế độ `check` trước khi ghi Spark. Khi thử thay đổi đầu ra, dùng namespace thử nghiệm và tránh chạy hai tiến trình ghi vào cùng bảng Delta. Chỉ thay đổi dữ liệu gốc, bảng đã nghiệm thu, volume hoặc checkpoint khi nhiệm vụ yêu cầu.
- Để bí mật trong cấu hình cục bộ hoặc biến môi trường. Dùng `.env.example` khi cần mô tả cấu hình và tránh đưa thông tin đăng nhập vào log, báo cáo hoặc Git.
- Tôn trọng thay đổi sẵn có trong working tree. Sửa đúng phạm vi và ưu tiên các module, runner, phép thử đang có.

## Kiểm tra theo phạm vi

Chạy các lệnh từ thư mục gốc trong PowerShell. Dùng môi trường Python có thư viện của thành phần đang kiểm tra.

| Phạm vi | Kiểm tra |
| --- | --- |
| Cấu hình Compose | `docker compose -f <tệp-compose.yml> config --quiet` |
| Cụm Spark | `./run_phase1.ps1 -Test cluster` |
| Đối chiếu nội dung Spark với baseline, chỉ đọc | `./run_spark_etl.ps1 -Mode check` |
| FastAPI | Kiểm tra `/health`, `/openapi.json` và endpoint được sửa. Dùng nguồn thử cho các endpoint ghi. |
| RAG ngoại tuyến | `python -B -m unittest rag.test_answer_view_offline rag.test_answer_citation_offline` |

Khi báo kết quả, nêu lệnh đã chạy và kết quả quan sát được. Với demo, nêu rõ dữ liệu đầu vào, trạng thái DAG hoặc API, và phiên bản hoặc trích dẫn đã đối chiếu.
