# AGENTS.md - game-loc-kit

Bộ công cụ và quy trình bản địa hóa game tái sử dụng, được rút gọn và chuẩn hóa từ dự án `AnimalCrossing_VietHoa`.

## Nguyên tắc phát triển cốt lõi

1. **Không hardcode dữ liệu riêng của một game vào lõi thư viện**:
   - Tên game, Title ID, đường dẫn `RomFS/Message`, `ResourceSizeTable.srsizetable`, `STYLE_CONTRACT.md`, ma trận nhân vật (`persona_rules.json`), `qa_patterns.json` và URL proxy đều phải truyền qua CLI flags, biến môi trường hoặc `loc_project.json`.
   - Không đưa dữ liệu bản dịch riêng của ACNH/TOTK/NieR, ROM, key (`prod.keys`), device ID, token hoặc mật khẩu proxy vào repo.
2. **Bảo toàn 5 chốt an toàn rút ra từ ACNH v5**:
   - **Cấm sửa hàng loạt bằng regex mù quáng**: mọi thay đổi bản dịch phải đi theo khóa tường minh `file + label` và giữ nguyên ngữ cảnh.
   - **Bảo toàn 100% control tag và PUA glyph**: giữ đúng số lượng, hex chẵn byte, thứ tự `{TAG:...}` và ký tự PUA (`U+E000..U+F8FF`, planes 15-16); chặn ký tự `NUL` và Unicode surrogate hỏng.
   - **Snapshot & Lock an toàn**: ghi file bằng temp + `fsync` + `os.replace`; khóa CSV bằng `fcntl.flock`; không ghi đè bản đang chỉnh sửa dở nếu hash nguồn/hợp đồng đã đổi.
   - **Bản dịch AI là nháp, không tự thăng hạng thành đã duyệt**: tách riêng bản nháp (`draft` từ Gateway / Ollama) khỏi bằng chứng duyệt ngữ cảnh trong `translation_review_ledger.json`.
   - **Round-trip nhị phân & QA 2 vòng**: `build_archive` kiểm đọc ngược MSBT -> SARC -> Zstd trước khi xuất file; kiểm tra chất lượng 2 vòng (`n+1`, `n+2`) đảm bảo `Delta = 0` trước khi đóng gói phát hành.
3. **Kiểm thử bắt buộc sau khi sửa code**:
   - Chạy `PYTHONPATH=src python3 -B -m unittest discover -s tests -p "test_*.py" -v` và bảo đảm đạt 100%.
4. **Ngôn ngữ**:
   - Tài liệu và phản hồi bằng tiếng Việt rõ ràng, dùng dấu `-` thay cho dấu dài.
