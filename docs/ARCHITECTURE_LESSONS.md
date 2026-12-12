# Bài học kiến trúc rút ra từ AnimalCrossing_VietHoa

Bộ toolkit này chuẩn hóa lại các bài học vận hành thực tế trên hơn 120.000 dòng bản địa hóa Nintendo Switch:

1. **Cấm regex tìm-thay đại từ hàng loạt**:
   - Đổi đại từ bằng regex hàng loạt chắc chắn làm hỏng lời dẫn, câu trích dẫn, lựa chọn của người chơi và bối cảnh đa nhân vật. Mọi thay đổi phải khóa bằng `file:label` thông qua JSON override ledger (`editorial_overrides`) hoặc packet có kiểm chứng ngữ cảnh (`translation_review`).
2. **Tách `[[KEEP_...]]` slot khi gọi model nhỏ**:
   - Model local dễ đánh rơi hoặc đổi thứ tự `{TAG:hex}` và ký tự PUA. Thay thẻ + khoảng trắng kề bằng `[[KEEP_0000]]` và ràng buộc JSON schema theo từng khóa `s0/s1/...` giúp giữ nguyên cấu trúc nhị phân và phạm vi màu/tên động.
3. **Round-trip nhị phân & Zstd `--no-check`**:
   - Archive game Nintendo EPD yêu cầu nén Zstd phù hợp (`--no-check`) và kiểm đọc ngược đủ 3 tầng: MSBT -> SARC -> Zstd, kết hợp vá `ResourceSizeTable.srsizetable` (`+256 KiB` headroom, căn 256 byte) để tránh tràn bộ nhớ khi bản dịch tiếng Việt dài hơn tiếng Anh.
4. **Không khóa CSV chung khi hiệu đính trong lúc tool đang dịch**:
   - Dùng `fcntl.flock` theo ranh giới giao dịch đọc-gộp-ghi nguyên tử (`temp + fsync + os.replace`), và tạo bản chụp độc lập qua `snapshot` trước khi chạy QA và đóng gói phát hành.
5. **QA 2 vòng (`n+1` và `n+2`) đảm bảo `Delta = 0`**:
   - Chạy hai lượt kiểm tra liên tiếp trên cùng snapshot, đối chiếu cả lỗi kỹ thuật, sót tiếng Anh, calque dịch máy và quy tắc nhân vật trước khi dựng `.sarc.zs`.
