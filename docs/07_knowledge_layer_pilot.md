# Pilot Structured Knowledge Layer cho trang PDF 443

Pilot chạy trong `yhct_db.yhct_knowledge_test`, theo [thiết kế đã duyệt](06_knowledge_layer_design.md). Nguồn là `SRC-05 v1.0`, manifest `MF-0006`, trang PDF 443, số in 441, passage `PSG-a9bc906e061a56304dbda777`.

Phạm vi là mục Ho do nội thương → Phế âm hư → Điều trị → Thuốc. Mục thuốc được biểu diễn bằng định danh cục bộ theo tài liệu, phiên bản và tiểu mục. Cạnh thành phần chỉ ghi tên vị được nhận diện trong mục đó. Khi tên OCR khác với trang PDF, giữ nguyên đoạn OCR và thêm bản chép đối chiếu vào trường riêng. Tất cả dữ liệu pilot được tạo ở trạng thái `candidate` để chờ duyệt.

## Các tệp

- `schema/knowledge_test/001_preflight.sql` kiểm tra chỉ đọc database đích, schema đích và phiên bản tài liệu.
- `schema/knowledge_test/001_up.sql` tạo bảy bảng và hai view trong một transaction. Dùng FK đến danh mục và phiên bản đã có.
- `pipeline/gold/knowledge_pilot.py` kiểm tra hash PDF và ID passage, trích ứng viên và ghi vào schema test bằng transaction. Checkpoint xác định theo passage, digest Silver và phiên bản extractor.
- `schema/knowledge_test/001_verify.sql` kiểm tra ràng buộc và điều kiện xuất bản bằng dữ liệu pilot. Các cập nhật và sự kiện duyệt giả được rollback.
- `schema/knowledge_test/001_down.sql` gỡ migration khi namespace còn trống và dừng nếu đã có dữ liệu.

## Chạy trong PowerShell

Cần API FastAPI đang chạy để đọc Silver và API truy vết, cùng PostgreSQL `yhct_db` của repo. Chạy preflight và up khi chưa có namespace test. Sao lưu logic các schema Gold và Ops trước khi chạy up. Các lệnh dưới dùng phiên PowerShell với đầu ra UTF-8.

```powershell
Get-Content -Raw -Encoding UTF8 schema/knowledge_test/001_preflight.sql |
  docker exec -i yhct-postgres psql -X -U postgres -d yhct_db -v ON_ERROR_STOP=1
Get-Content -Raw -Encoding UTF8 schema/knowledge_test/001_up.sql |
  docker exec -i yhct-postgres psql -X -U postgres -d yhct_db -v ON_ERROR_STOP=1
```

Có thể chạy các lệnh tiếp theo trên namespace đã tạo.

```powershell
python -X utf8 -B -m pipeline.gold.knowledge_pilot
python -X utf8 -B -m pipeline.gold.knowledge_pilot --apply
python -X utf8 -B -m pipeline.gold.knowledge_pilot --verify

Get-Content -Raw -Encoding UTF8 schema/knowledge_test/001_verify.sql |
  docker exec -i yhct-postgres psql -X -U postgres -d yhct_db -v ON_ERROR_STOP=1
```

Lệnh đầu chỉ kiểm tra đầu vào. `--apply` in `loaded` lần đầu và `already_loaded` khi trùng checkpoint. `--verify` so khớp từng đoạn, offset, SHA-256 và khóa nguồn với Silver thực. SQL kiểm thử được viết cho trạng thái pilot ban đầu, trước khi có bất kỳ lượt duyệt thật nào.

Dữ liệu còn chờ rà soát có thể kiểm tra bằng truy vấn chỉ đọc.

```sql
SELECT r.predicate, r.status, count(*)
FROM yhct_knowledge_test.relation AS r
GROUP BY r.predicate, r.status
ORDER BY r.predicate, r.status;

SELECT count(*) FROM yhct_knowledge_test.current_verified_evidence;
```

## Phục hồi

Migration áp dụng trong transaction với `ON_ERROR_STOP`. Lỗi giữa chừng làm rollback transaction. Script down tự chặn nếu pilot đã có dữ liệu. Với namespace đang có dữ liệu, hãy xuất riêng schema pilot và xác nhận phương án xóa trước khi thực hiện. Phạm vi lần chạy này dừng ở PostgreSQL test.

## Kết quả chạy thử

- Preflight và migration đều thành công. Bản sao lưu logic Gold/Ops đã được đọc lại bằng pg_restore.
- Lần đầu ghi 1 passage, 10 thực thể, 9 quan hệ, 9 evidence, 3 biến thể OCR và 1 checkpoint. Lần thứ hai trả already_loaded. Đối chiếu từng evidence với Silver thực thành công.
- Kiểm thử PostgreSQL đã chặn offset ngoài phạm vi, quan hệ sai kiểu và hàng thiếu duyệt. Sau khi mô phỏng duyệt, thu hồi và sai hash trong transaction rồi rollback, số sự kiện duyệt lưu lại và số evidence xuất bản đều bằng 0.
- Số dòng và checksum trước/sau khớp ở cả 11 bảng Gold/Ops đã khảo sát.
