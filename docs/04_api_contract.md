| Stage | Ý nghĩa |
|---|---|
| `uploaded` | File gốc đã vào MinIO + document/version đã được đăng ký |
| `bronze_ingested` | Parse/OCR thành công và ghi Bronze Delta |
| `silver_cleaned` | Cleaning hoàn tất và ghi Silver Delta |
| `silver_qa_passed` | Quality check cho tài liệu thành công |
| `rag_ready` | Silver đã sẵn sàng để chia đoạn và tạo embedding |
| `rag_indexed` | Các đoạn đã được lập chỉ mục trong Qdrant và có thể truy xuất |
| `gold_review_pending` | Đã có candidate entity, đang chờ human review |
| `gold_loaded` | Dữ liệu đã review được load PostgreSQL Gold |
| `failed` | Một stage thất bại |

## `POST /rag/answer`

`query` là câu hỏi hoặc câu trả lời hiện tại (2–1000 ký tự). `method` nhận `hybrid` (mặc định) hoặc `dense`. `top_k` mặc định là 5 và nhận giá trị từ 1 đến 10. Các bộ lọc `document_id`, `document_ids`, `version`, `manifest_id` và `passage_id` vẫn áp dụng khi câu hỏi được diễn giải từ hội thoại. `hybrid` hỗ trợ SRC-03 và SRC-05 đến SRC-09. Dùng `dense` cho tài liệu đang hoạt động đã lập chỉ mục ngoài tập này.

SRC-01, SRC-02 và SRC-04 được đánh dấu `retired` trong manifest. Danh sách tài liệu, bàn giao RAG, tìm kiếm và trả lời loại các nguồn này. Endpoint chi tiết theo ID trả `404` và tải lại cùng PDF dưới ID khác trả `409`. Với nguồn bị rút, bộ lọc `hybrid` trả `400`, còn bộ lọc `dense` trả danh sách trống nếu không có nguồn hợp lệ nào khớp.

`history` là mảng tùy chọn, xếp từ cũ tới mới. Gửi các lượt trước đã hoàn tất. Đặt câu hỏi hiện tại trong `query`. Bỏ trường `history`, gửi `null` hoặc gửi `[]` để bắt đầu một lượt mới. API có thể hỏi lại khi câu hỏi thiếu đối tượng.

```json
{
  "query": "Còn triệu chứng thì sao?",
  "history": [
    {"role": "user", "content": "Tài liệu mô tả mất ngủ thế nào?"},
    {"role": "assistant", "content": "Tài liệu có một mục về mất ngủ."}
  ]
}
```

- Chấp nhận tối đa 12 mục trong `history`, tương đương 6 cặp lượt user/assistant. `role` nhận `user` hoặc `assistant`. `content` phải có nội dung và dài tối đa 1600 ký tự sau khi bỏ khoảng trắng ở hai đầu. Tổng lịch sử tối đa 8000 ký tự khi biểu diễn dưới dạng JSON thu gọn, tính cả metadata. Lịch sử sai định dạng hoặc vượt giới hạn trả HTTP `422`.
- Nếu assistant đã hỏi lại, gửi nội dung câu hỏi đó cùng `status: "needs_clarification"` trong mục `assistant`. Câu trả lời ngắn của người dùng đi vào `query` ở request tiếp theo.
- Lượt `assistant` có câu trả lời có thể đính kèm tối đa 10 mục `sources` với `source_label`, `document_id`, `version`, `manifest_id`, `passage_id` và `page_or_section`. Sao chép các khóa này từ response đã hiển thị. Khi người dùng nhắc một nguồn trước đó, API dùng các định danh để truy xuất lại trong phạm vi bộ lọc hiện tại. Nhãn `[SOURCE-n]` tham chiếu lượt trả lời ngay trước đó hoặc lượt mà câu hỏi làm rõ đang yêu cầu chọn nguồn. Mỗi response mới gán nhãn riêng cho bằng chứng vừa truy xuất.
### Hội thoại do FastAPI quản lý

1. Gọi `POST /rag/sessions`. API trả HTTP `201` với mã ngẫu nhiên `session_id`.
2. Gửi mã đó cùng `query` ở mỗi request `POST /rag/answer`. Duy trì một request đang xử lý cho mỗi phiên. API trả `422` nếu gửi đồng thời `history` và `session_id`.
3. Gọi `DELETE /rag/session` với header `X-YHCT-Session` để xóa phiên. API trả `204` kể cả khi phiên đã hết hạn. Streamlit tạo mã mới cho lượt kế tiếp.

FastAPI giữ tối đa 64 lượt mỗi phiên và 256 phiên trong bộ nhớ tiến trình. Phiên hết hạn sau 60 phút không hoạt động và có thể được giải phóng sớm khi đạt giới hạn bộ nhớ. Khởi động lại API sẽ xóa các phiên. Dùng một worker cho cấu hình cục bộ này. Mã phiên cấp quyền truy cập hội thoại qua API. Giữ mã trong máy khách và tránh đưa vào URL hoặc log.

- Backend xử lý trực tiếp một số mẫu tra cứu đã có đủ đối tượng hoặc định danh nguồn. Với các lượt còn lại, mô hình diễn giải câu mới dựa trên chủ đề đang bàn, điều kiện, câu hỏi làm rõ và các lượt có liên quan. Chatbot dùng lại điều kiện còn hiệu lực khi tiếp tục một chủ đề và tìm lại nguồn theo cặp số lượt và nhãn. Lượt hỏi lại về nguồn luôn áp dụng cả bộ lọc hiện tại.
- Response của phiên có `conversation.turn`. Khi diễn giải thành công, response còn có `action`, `topic`, `conditions` và `search_query` trong `conversation` để có thể kiểm tra hệ thống đã hiểu câu hỏi ra sao.
- Nếu truy xuất không ghim một passage, chủ đề và điều kiện được dùng để ưu tiên các đoạn có từ khóa phù hợp trong nhóm ứng viên. Thứ tự hiện tại được giữ khi mức độ trùng khớp bằng nhau. Điểm dense hoặc hybrid đi kèm vẫn là điểm do bộ truy xuất tính.
- HTTP `409` báo phiên đang xử lý lượt khác. HTTP `410` báo mã phiên không còn hiệu lực. Streamlit hiện thông báo và chờ người dùng xóa hội thoại để bắt đầu lại.
- Có thể đặt biến môi trường PowerShell `$env:YHCT_OLLAMA_DIALOGUE_MODEL` trước khi khởi động FastAPI để chọn một mô hình Ollama đã cài dành riêng cho diễn giải. Mặc định dùng cùng cấu hình với mô hình trả lời (`YHCT_OLLAMA_MODEL`, mặc định `qwen2.5:3b`).

Có thể chạy lại ca thu hẹp sang phong nhiệt, chuyển sang mất ngủ và quay về nguồn đầu ở `SRC-05`. Lệnh in thời gian, trạng thái, cách diễn giải và vị trí nguồn của từng lượt. Khởi động FastAPI và Ollama trước khi chạy.

```powershell
python -m rag.smoke_session_api --base-url http://127.0.0.1:8000
```

| `status` | Ý nghĩa |
|---|---|
| `answered` | Trả `answer`, `citations` và metadata trong `sources` sau khi qua kiểm tra đầu ra. |
| `topic_selected` | Ghi nhận chủ đề tra cứu trong phiên để dùng cho các câu hỏi nối tiếp. |
| `needs_clarification` | `answer` chứa một câu hỏi cụ thể. `sources` và `citations` rỗng. |
| `insufficient_context` | Chưa có đủ bằng chứng trong phạm vi truy xuất hiện tại. |
| `needs_review` | Đầu ra cần kiểm tra thêm sau khi đã thử sinh lại. |
| `urgent_care` | Lời mô tả khớp dấu hiệu cần hướng dẫn liên hệ cấp cứu. Streamlit hiển thị thông báo ưu tiên. |

Response giữ nguyên `query` đã gửi. Với kết quả có nguồn, dùng `GET /sources/{document_id}/traceability/{passage_id}?version={version}` để đối chiếu manifest, trang hoặc mục, tên PDF và thông tin lưu trữ. Trạng thái `answered` xác nhận các nhãn hợp lệ và kết quả đã qua kiểm tra đầu ra theo quy tắc hiện có. `medical_verified` vẫn là `false`.

### Mô tả triệu chứng của người bệnh

- Với 1–3 triệu chứng được nhận biết trong một lời mô tả, API ưu tiên đối chiếu theo triệu chứng chính có mục trong tài liệu. Khi có nguồn cho mục Ho, phản hồi liệt kê các thể phong hàn, phong nhiệt, phế âm hư, tỳ dương hư và khuyên thăm khám. Khi thiếu nguồn hoặc còn nhiều triệu chứng cần làm rõ, API tiếp tục luồng hỏi thêm.

- Khi cần hỏi thêm, API hỏi từng thông tin còn thiếu, như thời điểm bắt đầu, tính chất ho hoặc vị trí đau. Các lượt hỏi thêm có `answer_origin=symptom_intake`, `sources=[]` và `citations=[]`.
- Kết quả đối chiếu có `answer_origin=symptom_reference`. Với chứng ho, API kiểm tra bộ lọc, phiên bản, hash PDF và định danh passage của hai trang PDF 442–443 thuộc SRC-05 v1.0.
- Mô tả được dùng trong bộ nhớ phiên để hỏi thêm. Khi chuyển sang câu tra cứu độc lập, mô tả cá nhân đã thu thập được bỏ khỏi ngữ cảnh truy xuất. Khi đã có tên bệnh hoặc thể bệnh để tra cứu, hãy nhập câu hỏi cụ thể, ví dụ “Thuốc điều trị ho do ngoại cảm thể phong hàn theo giáo trình”. Chọn bài thuốc cho người bệnh cần thăm khám. [Quy trình khám bệnh YHCT](https://ydct.moh.gov.vn/static/files/uploads/a9caa4f07cea0d464c67212aeadf8d6fa426f7c126f5135d18d1dc124acca005.pdf)
- Khi lời mô tả khớp dấu hiệu khẩn cấp đã hỗ trợ, như vừa đau tức ngực vừa khó thở, API trả `urgent_care` ngay. Luồng giới hạn ở việc phát hiện một số mẫu mô tả và hỗ trợ liên hệ cấp cứu. Đánh giá và xác định bệnh cần thăm khám. [Hướng dẫn nhận biết dấu hiệu cấp cứu của MedlinePlus](https://medlineplus.gov/ency/patientinstructions/000593.htm)
- Câu tra cứu độc lập như “Nguyên nhân của ho do ngoại cảm là gì?” đi thẳng đến truy xuất. Câu trả lời có thông tin chuyên môn gắn trích dẫn khi bằng chứng đáp ứng kiểm tra đầu ra.
- Khi người dùng vừa mô tả triệu chứng vừa nêu rõ mục giáo trình muốn tra cứu, API có thể trả phần đối chiếu với `answer_origin=reviewed_chapter`. Luồng này kiểm tra phiên bản và hash PDF, manifest, số trang PDF và `passage_id` trong Silver trước khi trả dữ liệu đã rà soát. Câu hỏi chuyên môn được xử lý theo tài liệu.
- Dấu hiệu cấp cứu được xử lý trước cả khi câu hỏi nhắc tới sách hoặc thuốc. Với tình huống được hỗ trợ như trẻ uống ít khi tiêu chảy, API đặt hướng dẫn đi khám trước phần tra cứu. Các hướng dẫn an toàn có liên kết y tế riêng. Các nhãn `[SOURCE-n]` dẫn về trang giáo trình.
- Khi đang hỏi Ho do nội thương, người dùng có thể hỏi tiếp về Phế âm hư rồi dẫn lại “bài thuốc đó”. API chỉ trả thành phần theo lượt trước nếu cùng phiên có nguồn đã xác minh ở mục điều trị tương ứng.

### Trích mục thuốc đã đối chiếu PDF

Trong phiên có chủ đề cụ thể, câu “Trong phong hàn có thể uống bạc hà được không?” đối chiếu thành phần của mục thuốc đang tra. API trả `ingredient_match` là `present` nếu thấy vị, `absent` nếu mục đã đối chiếu đầy đủ xác nhận không liệt kê vị đó, hoặc `unverified` nếu chỉ có dữ liệu trích xuất chưa đủ để kết luận. Phản hồi liệt kê thành phần có trích dẫn và hướng dẫn hỏi bác sĩ hoặc dược sĩ trước khi dùng.

Câu hỏi có thể bắt đầu bằng tên thể và bệnh, như “Phong hàn do ho do ngoại cảm có uống nhân sâm được không?”. API dùng cụm tên đó để chọn mục thuốc trước khi đối chiếu vị được hỏi.

Trong cùng phiên, có thể đặt chủ đề bằng “Tôi đang nói về bệnh phong hàn ho do ngoại cảm”, rồi hỏi “Thuốc điều trị” hoặc “Nguyên nhân”. Câu “Tôi chuyển sang mất ngủ” đặt lại chủ đề cho các câu tiếp theo.

Với câu hỏi tra thuốc, endpoint đối chiếu bệnh danh và thể bệnh với tiêu đề trong Silver, rồi đọc phần thuốc đúng phạm vi, kể cả khi một công thức kéo sang trang kế tiếp. Các vị và công thức mang trích dẫn tới passage đã dùng. API đọc lại phiên bản Silver và manifest khi dữ liệu thay đổi, kiểm tra phiên bản, hash và trạng thái rag_ready trong PostgreSQL. Bộ lọc tài liệu, phiên bản, manifest và passage vẫn áp dụng. Số trang trong truy vấn là số trang PDF dùng trong trích dẫn.

Kết quả trích từ Silver có answer_origin=treatment_section, model=null và generation_attempts=0. API chỉ hiển thị định lượng nếu tên, số, đơn vị và nhóm thuốc khớp trong lớp văn bản của PDF gốc đã kiểm tra hash. Với bản scan hoặc dòng OCR chưa đối chiếu, kết quả dẫn nguồn để kiểm tra trực tiếp. Bản chép đối chiếu thủ công ở SRC-05 v1.0, trang PDF 442 (số in 440), giữ answer_origin=pdf_transcription.

Bộ trích nhận diện hướng dẫn sắc, bào chế và cách dùng trước khi đọc các cặp tên–định lượng. Nếu sách trình bày một phương án khác với vị riêng, API hiển thị các vị đó trong một nhóm riêng. Mở trang trích dẫn để đọc cách bào chế và sử dụng trong tài liệu.

Khi tài liệu có nhiều thể, API trả needs_clarification kèm treatment_choices. Người dùng có thể chọn một thể rồi hỏi tiếp “thuốc điều trị” trong cùng session_id. Khi thiếu mục thuốc khớp phạm vi hoặc câu hỏi yêu cầu chọn thuốc, liều cho cá nhân, API trả insufficient_context. Có thể thử với “Cảm mạo thể phong hàn có bài thuốc gì?”, “Thuốc điều trị sỏi tiết niệu thể thấp nhiệt” và “Thuốc điều trị yêu thống?”.

Khi đã chỉ rõ thể, bộ trích lấy các công thức thuộc đúng nhánh bệnh và thể trong tài liệu. Các dấu mục như `a)`, `đ)` trong văn bản OCR vẫn xác định ranh giới giữa các thể.

### Tra cứu mục Nguyên nhân, Thể bệnh, Triệu chứng và Phòng bệnh

API ưu tiên đoạn dưới đúng tiêu đề trong chương bệnh đã xác định. Bộ đọc giữ tên chương qua các trang PDF liên tiếp và trả trích dẫn tại trang chứa nội dung. Khi hỏi nối tiếp như “Còn nguyên nhân gây bệnh đó?”, API dùng chủ đề của lượt trước trong cùng phiên. Khi có mục Silver phù hợp, kết quả mang `answer_origin=chapter_section` và `generation_attempts=0`. Bộ lọc tài liệu, phiên bản, manifest và passage vẫn áp dụng.

Với “Triệu chứng của từng thể kiết lỵ?”, API hiển thị mỗi thể dưới tiêu đề riêng. Với “Còn triệu chứng của thể đó?” ngay sau một câu hỏi về thuốc của thể cụ thể, API giữ thể đang tra cứu. Mỗi đoạn triệu chứng dẫn trang chứa đoạn đó, kể cả khi cùng một mục kéo dài qua nhiều trang.
