# Structured Knowledge Layer cho chatbot YHCT

Phạm vi đợt này là khảo sát chỉ đọc và đề xuất thiết kế để duyệt. Báo cáo đặt cơ sở cho migration, extraction, tích hợp và đánh giá sau khi thống nhất thiết kế.

Các số liệu bên dưới ghi nhận hệ thống tại thời điểm khảo sát với bộ chín nguồn. Xem [phạm vi và kết quả ETL hiện hành](demo_airflow_spark_etl.md) cho bộ sáu nguồn.

## Khảo sát hệ thống

| Thành phần | Quan sát thực tế | Điểm có thể tái sử dụng |
|---|---|---|
| Compose và PostgreSQL | Compose có MinIO, PostgreSQL và Qdrant. CSDL `yhct_db` chạy PostgreSQL 15.19. Runtime Airflow và Spark cũng đang hoạt động. | Kết nối qua `api/database.py`, dùng cấu hình cục bộ. |
| `yhct_gold` | Có 11 tài liệu, 2 dòng `disease_syndrome`, 4 bài thuốc, 30 vị, 4 quan hệ bài thuốc–bệnh, 34 bài thuốc–vị, 13 triệu chứng, 18 bệnh–triệu chứng và 0 chống chỉ định. Hai thuật ngữ bệnh/thể đang lưu là Can thận âm hư và Phong đàm. Cả bốn bài thuốc có tài liệu gốc `SRC-09`. | Tái sử dụng định danh đã có khi tên và nghĩa khớp sau rà soát. |
| Ràng buộc nghiệp vụ | `formula_disease`, `formula_herb` và `disease_symptom` có PK kép và FK tới thực thể. `herbal_formula.origin_document_id` là FK tới tài liệu. Kiểu phân loại và thể bệnh đang nằm chung trong `disease_syndrome`; bảng quan hệ hiện tại thiếu khóa tới đoạn, trạng thái duyệt từng evidence và đường dẫn phân loại. | FK hiện có giúp giữ danh mục. Cần evidence riêng trước khi một quan hệ được dùng để trả lời. |
| `yhct_ops` và Silver API | `document_version_history` có `UNIQUE(document_id, version)` và `UNIQUE(document_id, file_hash_sha256)`. Có 12 version và 69 dòng nhật ký. `manifest_id` lấy qua hồ sơ manifest và Silver. `SRC-05 v1.0` có 481 passage thuộc `MF-0006`; nhật ký có cả `rag_ready` và `rag_indexed`. | Lấy passage theo `/sources/{document_id}/silver-passages?version=...` và kiểm tra qua API traceability. |
| Gold Delta | Đọc trực tiếp trên MinIO. Baseline ở `gold/*_v2` có 9 dòng tài liệu, 1.976 passage, 9 dòng chất lượng, đều ở Delta version 0. Bảng Silver đối chiếu `silver/yhct_cleaned_v2` có 1.976 dòng. Bộ Spark hiện hành ở `spark_etl/` dùng sáu nguồn. | Dùng cho phân tích và đối soát corpus. |
| Extraction và RAG | `pipeline/gold` có trích xuất ứng viên, chuẩn hóa, ghép quan hệ và quy trình rà soát. Loader mặc định dry-run, chỉ ghi với `--commit`, dùng transaction. Streamlit qua FastAPI đang lấy chứng cứ từ Qdrant. Bản mẫu LangGraph có BM25, dense và rerank; cả hai luồng trả lời dùng `rag/answer_service.py`. | Dùng lại chuẩn hóa, hợp đồng phiên, retrieval, traceability và kiểm tra đầu ra; bổ sung trạng thái và truy vết dưới cấp quan hệ. |

**Rủi ro lineage.** API sinh `passage_id` dạng `PSG-…` từ manifest, trang/mục và văn bản làm sạch. Spark Gold tính hash trên cả document ID và raw text với quy tắc khác. Cùng số dòng hoặc cùng trang chưa đủ để nối hai ID. Thiết kế dưới đây dùng ID của Silver API. Cần bảng đối chiếu riêng nếu về sau dùng Spark làm nguồn extraction.

## Ca hồi quy SRC-05

Đã đọc ảnh PDF gốc và kiểm tra SHA-256 qua API truy vết cho cả ba trang. Trong bảng này, số trang PDF là số mà Silver dùng.

| PDF / số in | Đối chiếu | Vai trò trong bộ kiểm thử |
|---|---|---|
| 438 / 436 | Phần chính về mất ngủ. | Đối chứng khác bệnh. |
| 442 / 440 | Chương ho nêu nội thương và phế âm hư ở phần nguyên nhân. Mục thuốc trên trang thuộc các thể ngoại cảm. | Bằng chứng cho phân loại, đối chứng âm cho thuốc của thể phế âm hư. |
| 443 / 441 | Có `2. Ho do nội thương → 2.1. Phế âm hư → b) Điều trị → Thuốc`. Mục thuốc liệt kê các vị theo hai cột, không in tên riêng hoặc tên pháp trị trong tiểu mục đó. Dưới đó là thể Tỳ dương hư với mục thuốc riêng. | Bằng chứng cho danh sách thuốc dưới đúng thể và tài liệu. Câu hỏi đòi tên riêng hoặc pháp trị cần nêu giới hạn nguồn. |

Trang 443 có `passage_id=PSG-a9bc906e061a56304dbda777`, `SRC-05 v1.0`, `MF-0006`. Ví dụ sai khác giữa Silver OCR và bản in là “Phé âm hư”/“Phế âm hư” và “Võ rễ dâu”/“Vỏ rễ dâu”. Bố cục hai cột cần kiểm tra trên ảnh trước khi duyệt thành phần. Bất kỳ chỉnh OCR nào dùng làm chứng cứ đều cần lưu nguyên văn OCR và bản đối chiếu như hai trường riêng.

Với câu “Thuốc điều trị ho phế âm hư do nội thương?”, `POST /rag/context` ở `hybrid, top_k=5` xếp `SRC-05` trang 442 hạng 2 và trang 443 hạng 5. Ba ứng viên còn lại là `SRC-04` trang 114, 116, 121. Trang 438 vắng trong lần chạy này. Với chuẩn tham chiếu là đúng passage trang 443, lượt này trượt ở top 3 và đạt ở top 5. `POST /rag/answer` trả HTTP 200, `answered`, lần sinh đầu, `labels_valid_only`. Kiểm tra nhãn hiện tại chỉ xác nhận nhãn thuộc lượt truy xuất, kèm một số quy tắc đầu ra. Lần chạy lại thứ hai cũng trả HTTP 200, `answered`, sau hai lần sinh, với nguồn duy nhất là `SRC-05 v1.0` trang PDF 443. Kết quả đó chưa xác nhận từng nhận định được đúng tiểu mục hỗ trợ và chưa tái hiện trạng thái `needs_review` đã báo.

## Thiết kế đề xuất

Đề xuất schema bổ sung `yhct_knowledge` trong PostgreSQL hiện tại. So với mở rộng ngay các bảng nghiệp vụ, schema bổ sung giữ được grain riêng cho chứng cứ và giảm tác động vào loader hiện hành. Các danh mục hiện có được nối bằng FK có kiểu và chỉ gắn khi đã đối chiếu nghĩa. Phương án thay thế là thêm cột version và trạng thái trực tiếp vào các bảng nối cũ. Phương án đó ít bảng hơn nhưng làm một bản ghi quan hệ phải gánh nhiều nguồn, nhiều phiên bản và thông tin rà soát.

```mermaid
erDiagram
    ENTITY ||--o{ ENTITY_ALIAS : resolves
    ENTITY ||--o{ RELATION : subject
    ENTITY ||--o{ RELATION : object
    RELATION ||--o{ RELATION_EVIDENCE : supported_by
    SOURCE_PASSAGE ||--o{ RELATION_EVIDENCE : anchors
    DOCUMENT_VERSION ||--o{ SOURCE_PASSAGE : contains
    SOURCE_PASSAGE ||--o{ EXTRACTION_CHECKPOINT : processed_by
    RELATION_EVIDENCE ||--o{ REVIEW_EVENT : reviewed_in
```

| Nhóm bảng | Grain và khóa đề xuất |
|---|---|
| `entity`, `entity_alias` | Một thực thể có kiểu disease, pattern, principle, formula hoặc herb. Bảng nối có FK riêng tới các danh mục phù hợp trong `yhct_gold`. Alias mang kiểu và phạm vi sử dụng, có nguồn và trạng thái duyệt. Index theo kiểu và dạng chuẩn hóa. Một tên khớp nhiều thực thể phải giữ trạng thái mơ hồ. |
| `relation` | Bản ghi có ID, FK chủ thể/đối tượng, loại quan hệ, phạm vi, trạng thái và timestamp. Khóa duy nhất theo chủ thể, loại, đối tượng và phạm vi chuẩn. Kiểm tra cặp loại thực thể được phép. Dùng các cạnh riêng cho bệnh–nhánh, nhánh–thể, thể–pháp trị, pháp trị–bài thuốc, thể–mục thuốc được ghi trực tiếp và bài thuốc/mục thuốc–vị. Mục thuốc chưa đặt tên có ID theo nguồn và đường dẫn tiểu mục, không tự đặt tên riêng. |
| `source_passage`, `relation_evidence` | FK kép tới version trong `yhct_ops`. Lưu document ID, version, manifest, passage, trang PDF, đường dẫn tiểu mục, hash PDF và digest văn bản Silver. Mỗi evidence có trích đoạn, tọa độ hoặc offset kiểm tra được, phương pháp/phiên bản extractor, trạng thái và timestamps. Khóa duy nhất theo cạnh, passage và span. Nếu PDF khác OCR, lưu bản chép đã duyệt kèm vị trí ảnh để đối chiếu. |
| `review_event`, `extraction_checkpoint` | Lưu lịch sử duyệt/reject và lý do. Checkpoint duy nhất theo passage, digest nội dung và phiên bản extractor. Ghi ứng viên và checkpoint trong cùng transaction. Chạy lại một đầu vào hoàn tất cho cùng khóa bỏ qua hoặc cập nhật idempotent. |

**Xuất bản và cập nhật phiên bản.** Extractor tạo `candidate`. Duyệt thủ công đối chiếu cả nội dung và đường dẫn tiểu mục với PDF. Truy vấn phục vụ chỉ đọc view có quan hệ được duyệt và có evidence được duyệt, truy vết được và còn đúng phiên bản. Khi có version mới, tạo evidence và checkpoint mới. Trạng thái duyệt của version cũ được giữ để truy vết lịch sử. View mặc định dùng version hiện hành, còn yêu cầu phiên bản cụ thể dùng đúng version đó. Nếu hai nguồn khác nhau, lưu cả hai phạm vi và đánh dấu xung đột khi trình bày. Kiểm tra phép nối giữa các cạnh để tránh trộn thuốc của hai thể hoặc hai bản in vào một câu trả lời.

**Migration sau duyệt.** Chuẩn bị tệp preflight chỉ đọc, migration trong transaction và hướng dẫn rollback. Chạy backup schema/metadata và thử ở namespace kiểm thử trước. Việc bật tích hợp dùng feature flag và quyền chỉ đọc cho chatbot. Khi cần phục hồi, tắt flag trước. Rollback triển khai mới bằng transaction hoặc script chỉ gỡ đối tượng của migration sau khi kiểm tra phụ thuộc và sao lưu dữ liệu mới.

**Tích hợp chatbot.** Thêm một giao diện lookup nhận câu đã diễn giải và bộ lọc tài liệu. Nó trả nhánh bệnh/thể, các quan hệ đủ evidence và mã lý do khi thiếu hoặc xung đột. FastAPI dùng giao diện sau bước diễn giải hội thoại. Tìm Qdrant song song và đối chiếu đúng document, version, manifest, passage và tiểu mục. Passage được duyệt nhưng vắng trong top K có thể được nạp chính xác từ Silver và ghi nhận rằng vector retrieval đã bỏ sót. Câu trả lời ưu tiên diễn đạt theo tài liệu, áp dụng guard và nhãn trích dẫn hiện có. Trường hợp có passage nhưng chỉ có ứng viên, evidence hỏng hoặc câu hỏi cá nhân yêu cầu kê đơn sẽ theo nhánh giới hạn tương ứng.

## Kiểm thử và đánh giá dự kiến

- Bắt đầu với ca trang 443, sau đó xây 40 câu hỏi được người rà soát đánh dấu tay. Bao gồm hỏi trực tiếp, hội thoại nối tiếp, alias, nhầm thể bệnh, bằng chứng thiếu/mâu thuẫn, OCR lỗi, câu hỏi cá nhân và nhiều phiên bản. Đối chứng 438 và 442 để phát hiện trộn chương hoặc thể. Chạy extractor hai lần và kiểm tra số quan hệ/evidence không tăng.
- Đóng băng corpus, version, Qdrant collection, bộ lọc, phương pháp, model và tập câu hỏi. Chạy trước/sau cùng điều kiện. Tính entity/relation precision và recall trên danh sách gán tay; Recall@K trên passage đúng; citation support và unsupported-claim rate theo từng nhận định; correct-answer và abstention theo nhóm câu hỏi tương ứng. Ghi tỷ lệ hỏi lại thừa và độ trễ theo p50/p95.
- Hiện có một ca được đối chiếu trực tiếp, chưa đủ để tính các tỷ lệ tổng hợp hoặc kết luận hệ thống đã cải thiện. Điểm cần xác nhận trước khi xuất bản là người rà soát nội dung và tiêu chí duyệt alias/sửa OCR.

## Kiểm tra đã dùng

- `docker compose -f docker-compose.yml config --quiet` và `docker compose config --services`.
- `docker exec -i yhct-postgres psql -X -U postgres -d yhct_db -v ON_ERROR_STOP=1`, truy vấn catalog và đếm dòng trong transaction chỉ đọc. Truy vấn thử lấy `manifest_id` từ bảng version báo cột không tồn tại; đã kiểm tra lại qua API Silver/traceability.
- Đọc version và số dòng trực tiếp qua `deltalake.DeltaTable`; kiểm tra `/health`, `/openapi.json`, Silver, traceability, `/rag/context` và `/rag/answer`.

- `python -X utf8 -B -m unittest rag.test_answer_view_offline rag.test_answer_citation_offline rag.test_answer_guard_offline rag.test_answer_output_guard rag.test_conversation_offline rag.test_session_dialogue_offline` đạt 60/60 ca.
