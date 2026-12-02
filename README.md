# Data Lakehouse tài liệu Y học cổ truyền

Dự án lưu PDF gốc trong bucket MinIO `data-raw`, xử lý dữ liệu qua Bronze, Silver và Gold Delta, và hỗ trợ hỏi đáp có trích dẫn qua RAG.

Bronze Delta của Spark nằm dưới `lakehouse-v2-dev/bronze/`. Manifest và hồ sơ phiên bản dùng đường dẫn nguồn `bronze/...` tương ứng với thư mục trong kho mã. Khi mở URI lịch sử `s3://bronze/...` trong MinIO, dùng bucket `data-raw` với cùng khóa object. FastAPI và các công cụ nạp lại PDF dùng `data-raw` mặc định. Có thể đặt biến môi trường `YHCT_MINIO_BUCKET` trước khi khởi động để chỉ định bucket khác.

## Bắt đầu

| Việc cần làm | Tài liệu hoặc lệnh chạy từ thư mục gốc |
| --- | --- |
| Trình diễn Spark ETL và xem Graph | [Hướng dẫn Airflow](docs/demo_airflow_spark_etl.md) · [Ảnh lượt chạy trước khi thu gọn nguồn](reports/evidence/02_lakehouse/airflow_spark_etl_graph.png) |
| Trình bày kiến trúc | [Sơ đồ pipeline](#phạm-vi-nguồn-và-kiến-trúc) |
| Mở API nạp PDF và hỏi đáp | Chạy `python -m uvicorn api.main:app --env-file .env --host 127.0.0.1 --port 8000`, sau đó mở [Swagger](http://127.0.0.1:8000/docs) |
| Mở giao diện chatbot | Chạy `python -m streamlit run chatbot/app.py` trong cửa sổ khác |
| Đối chiếu API và trạng thái xử lý | [Hợp đồng API](docs/04_api_contract.md) |
| Chạy ví dụ LangGraph với reranking và bộ nhớ SQLite | [Hướng dẫn CLI LangGraph](docs/05_rag_langgraph.md) |

DAG Airflow chạy thủ công trên bộ Bronze đã nghiệm thu. Luồng FastAPI nạp và xử lý từng tài liệu mới đến `rag_ready`, sau đó bộ lập chỉ mục RAG tạo embedding và đưa dữ liệu sang Qdrant.

## Phạm vi nguồn và kiến trúc

Sáu nguồn YHCT đang dùng là **SRC-03, SRC-05, SRC-06, SRC-07, SRC-08 và SRC-09**. Ba nguồn SRC-01, SRC-02 và SRC-04 có trạng thái `retired` trong manifest để giữ định danh đối chiếu lịch sử. API và chatbot áp dụng phạm vi mới khi được khởi động lại. Danh mục nguồn hoạt động nằm trong [source_registry_v1.csv](source_registry/source_registry_v1.csv).

RAG dùng Qdrant collection `yhct_rag_chunks_active_v2`. Nếu dựng lại Qdrant từ đầu, sau khi mở FastAPI hãy khởi tạo collection và lập chỉ mục từ danh sách bàn giao đang hoạt động.

```powershell
python -c "from rag.qdrant_collection import create_collection; from rag.qdrant_indexes import create_payload_indexes; create_collection(); create_payload_indexes()"
python -c "from rag.indexing import index_all_rag_ready; index_all_rag_ready()"
```

```mermaid
flowchart LR
    snapshot["Bronze MinIO phiên bản 0"] --> scope["Lọc sáu nguồn hoạt động"]
    scope --> spark["Airflow điều phối Spark"]
    spark --> delta["Silver và Gold Delta · spark_etl"]
    upload["FastAPI nhận PDF mới"] --> local["Bronze và Silver cục bộ"]
    local --> index["Lập chỉ mục Qdrant"]
    manifest["Manifest trạng thái nguồn"] --> scope
    manifest --> api["FastAPI tra cứu"]
    index --> api
    api --> chatbot["Chatbot Streamlit"]
```

[Sơ đồ thời điểm dùng chín nguồn](docs/so-do-tong-quat-pipeline-yhct-v3.png) dùng để đối chiếu kiến trúc trước khi thu gọn tập tài liệu.

## Cấu trúc thư mục

| Đường dẫn | Nội dung |
| --- | --- |
| `airflow/`, `spark/` | DAG điều phối, Spark jobs và cấu hình ảnh Docker. Các tệp Compose và runner PowerShell nằm ở thư mục gốc. |
| `api/`, `pipeline/` | FastAPI và mã nạp PDF, xử lý Bronze, Silver, Gold nghiệp vụ. |
| `rag/`, `chatbot/` | Lập chỉ mục, truy xuất, sinh câu trả lời và giao diện Streamlit. |
| `bronze/`, `source_registry/` | PDF nguồn, manifest và hồ sơ đăng ký tài liệu. |
| `schema/` | DDL và từ điển dữ liệu PostgreSQL. |
| `tools/`, `test/`, `test-data/` | Công cụ kiểm tra, các phép thử và dữ liệu thử. |
| `tools/lakehouse/` | Script tái lập và kiểm tra baseline Lakehouse V2 của bộ nguồn ban đầu. Luồng trình diễn hiện hành dùng `run_spark_etl.ps1` và DAG Airflow. |
| `docs/`, `reports/evidence/` | Sơ đồ, hướng dẫn và bằng chứng chạy. |
| `data/`, `delta-tables/`, `checkpoints/` | Dữ liệu Docker, bảng Delta cục bộ và các bản sao lưu phục hồi. |
| `archive/` | Bản vá, mã nguồn cũ, cấu hình cũ và tài liệu lịch sử để đối chiếu. |

Tạo `.env` từ `.env.example` và điền thông tin đăng nhập cục bộ. Compose đọc tệp này tự động. Cài `python-dotenv` trong môi trường Python của API để Uvicorn đọc cùng tệp qua `--env-file .env`. Các script Python chạy trực tiếp đọc thông tin đăng nhập từ biến môi trường của phiên PowerShell.

Khi clone để chạy demo, khôi phục dữ liệu MinIO, PostgreSQL, Qdrant và `delta-tables/` từ gói dữ liệu bàn giao. Nếu tên thư mục clone khác thư mục gốc, dùng `docker compose -p tiulunchuynngnh up -d` để tạo đúng mạng Docker dùng chung với Spark và Airflow.
