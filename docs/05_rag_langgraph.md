# Chatbot YHCT dùng LangGraph

Luồng chạy cục bộ dùng Qwen qua Ollama, embedding multilingual-e5-small 384 chiều, Qdrant, BM25, BGE Reranker và SQLite. Mô hình Qwen mặc định là `qwen2.5:3b`, đúng với mô hình đang cài trong môi trường repo. Có thể chọn một mô hình Qwen khác đã tải bằng `YHCT_OLLAMA_MODEL`. Collection của luồng mới có tiền tố `yhct_graph_`.

```mermaid
flowchart TD
    A[Silver qua API sources] --> B[Chia theo tiêu đề và câu]
    B --> C[E5 và Qdrant collection mới]
    U[Câu hỏi mới] --> D[Cửa sổ 6 lượt và hồ sơ SQLite]
    D --> E{LangGraph diễn giải câu hỏi}
    E -->|Mơ hồ| H[Hỏi làm rõ]
    E -->|Hỏi tên đã lưu| P[Trả lời từ hồ sơ]
    E -->|Tra cứu| F[Dense Qdrant và BM25]
    C --> F
    F --> G[RRF và BGE Reranker]
    G --> I[3–5 đoạn khi đủ ứng viên]
    I --> J[Qwen sinh trả lời và kiểm tra trích dẫn]
    J --> K[Trả lời và liên kết truy vết PDF]
    H --> L[Cập nhật cửa sổ phiên]
    P --> L
    K --> L
    L -->|Khi bật remember| M[Worker trích xuất từ lời người dùng]
    M --> N[(SQLite)]
    N --> D
```

## Cấu trúc

```text
rag_graph/
  main.py           CLI index, chat, profile
  graph.py          Điều phối và rẽ nhánh LangGraph
  rewrite.py        Diễn giải câu hỏi thành truy vấn độc lập
  chunking.py       Cắt theo tiêu đề, câu và giới hạn ký tự
  indexing.py       Đọc Silver theo tài liệu, phiên bản, trang
  retrieval.py     Qdrant, BM25, RRF, cross-encoder
  memory.py        Cửa sổ hội thoại, hồ sơ SQLite và worker
  test_offline.py  Kiểm thử với model giả và Qdrant trong bộ nhớ
  requirements.txt
```

**Truy xuất.** Cắt trong từng passage Silver, giữ tiêu đề khi có thể và chồng lấn câu hoàn chỉnh trong cùng mục. Chunk giữ `passage_id`, `manifest_id`, tài liệu, phiên bản và trang để API truy vết đọc lại được. BM25 chạy trên payload của collection mới. Kết quả dense và BM25 được gộp bằng RRF rồi chấm lại theo từng cặp câu hỏi–đoạn văn bằng cross-encoder. Những chunk cùng một passage chỉ chiếm một vị trí trong danh sách cuối. Sau rerank, hệ thống nối các chunk liền kề trong cùng passage vào đoạn được chọn trong giới hạn 1.800 ký tự để giữ phần giải thích quanh đoạn trúng. Điểm reranker dùng để xếp hạng. Độ chính xác cần đo trên bộ truy vấn đại diện.

**Hồ sơ.** Cửa sổ ngắn hạn giữ trong RAM của mỗi lệnh `chat`. Chỉ bật ghi hồ sơ bằng `--profile NAME --remember`. Worker đọc câu người dùng, lọc dữ liệu theo schema, xác minh cụm được lưu xuất hiện trong câu và ghi tối đa 20 mục cho mỗi hồ sơ. Hồ sơ gồm tên tự giới thiệu, sở thích trình bày, vai trò học tập tự nêu, nhu cầu học thuật và các chủ đề tra cứu. Khi quay lại dùng cùng `--profile`, CLI tự đọc hồ sơ. Trên máy dùng chung, tên hồ sơ chỉ là khóa lưu trữ, chưa phải tài khoản có xác thực. Hàng đợi nằm trong RAM và được xử lý hết khi thoát bình thường. Lượt đang chờ có thể mất nếu tiến trình bị dừng đột ngột. Chỉ dùng hồ sơ với mục đích học thuật và tránh nhập dữ liệu sức khỏe cá nhân vào chế độ ghi nhớ.

## Chạy từ PowerShell

Dùng môi trường Python của repo. Qdrant, Ollama và FastAPI cũ cần hoạt động. FastAPI cung cấp `/sources/{document_id}/silver-passages` và API truy vết.

```powershell
python -m pip install -r rag_graph/requirements.txt
python -m rag_graph.main index --document SRC-05 --version v1.0 --page "trang 438" --page "trang 442" --page "trang 443"
python -m rag_graph.main chat --show-query
```

Lần đầu chạy truy xuất sẽ tải trọng số `BAAI/bge-reranker-v2-m3`. Có thể chỉ định thư mục model đã tải qua `--reranker` hoặc biến `YHCT_GRAPH_RERANKER`. Ví dụ bên trên dùng ba trang để chạy thử. Khi lập chỉ mục toàn tài liệu, bỏ các cờ `--page` và chọn một tên collection mới với `--collection` ở cả hai lệnh. Lệnh index từ chối ghi đè collection và chỉ đánh dấu sẵn sàng sau khi hoàn thành mọi batch.

Thử một hội thoại nhiều lượt. `--show-query` in cả ứng viên truy xuất nếu kết quả cần kiểm tra hoặc thiếu bằng chứng.

```powershell
python -m rag_graph.main chat --show-query --ask "Triệu chứng ho do ngoại cảm thể phong nhiệt được mô tả thế nào?" --ask "Còn cách điều trị của thể đó trong tài liệu?"
```

Thử hồ sơ qua hai tiến trình riêng. Kết thúc lệnh đầu sẽ chờ worker ghi SQLite.

```powershell
python -m rag_graph.main chat --profile demo --remember --ask "Tôi tên An. Tôi đang tìm hiểu Y học cổ truyền để chuẩn bị bài thuyết trình."
python -m rag_graph.main chat --profile demo --ask "Bạn có nhớ tôi tên gì không?"
python -m rag_graph.main profile demo
python -m rag_graph.main profile demo --forget
```

SQLite mặc định ở `~/.yhct/graph_profiles.sqlite3`. Cờ `--memory-db` đứng trước subcommand để chọn tệp khác. Khi dùng FastAPI ở địa chỉ khác, đặt `--api-url` trước subcommand.

```powershell
python -X utf8 -B -m unittest rag_graph.test_offline
```
