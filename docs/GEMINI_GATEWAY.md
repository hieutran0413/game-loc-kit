# Hướng dẫn dịch & hiệu đính CSV qua Gemini API / Gateway

Module `game_loc_kit.gemini_gateway` rút gọn toàn bộ kinh nghiệm chạy ổn định hơn 120.000 dòng bản dịch trên CSV của `AnimalCrossing_VietHoa`:

## Tính năng bảo vệ dữ liệu cốt lõi

1. **Khóa ghi nguyên tử (`flock` + `fsync` + `os.replace`)**:
   - Sử dụng `.translator.lock` để ngăn hai tiến trình dịch đụng cùng một file CSV đầu ra.
   - Dùng `.lock` giao dịch riêng khi cập nhật checkpoint để không ghi đè mất các bản sửa từ `overrides`.
2. **Xử lý `429 Retry-After` chia sẻ giữa các worker**:
   - Khi một luồng gặp HTTP `429`, hạn chờ chung `_quota_resume_at` được cập nhật theo `Retry-After` kết hợp backoff tối đa `60s`, không cắt nhỏ batch nhầm vì rate limit.
3. **Tự chia đôi batch khi gặp `MAX_TOKENS` hoặc JSON lỗi**:
   - Nếu một batch 30 dòng bị cắt cụt hoặc JSON hỏng, tool tự chia đôi đệ quy cho đến khi cô lập được dòng lỗi mà vẫn giữ đúng thứ tự.
4. **Vòng sửa lại giới hạn `<= 10` dòng**:
   - Các câu hợp lệ được lưu ngay vào hàng đợi tiến độ; chỉ những câu rớt kiểm tra tag/glyph/persona mới đi qua tối đa 2 lượt sửa lại (mỗi request tối đa 10 câu), tránh bùng nổ request.
5. **Tiếp tục checkpoint an toàn**:
   - Hash file nguồn (`source_sha256`) và prompt (`prompt_sha256`) được lưu vào `.checkpoint.json` để chống nối nhầm checkpoint của CSV khác.

## Cấu hình endpoint

- Endpoint mặc định: `https://generativelanguage.googleapis.com` (hoặc đặt trong `loc_project.json` trường `"proxy_base"`).
- Có thể ghi đè linh hoạt qua biến môi trường `LOC_PROXY_BASE` / `GEMINI_PROXY_BASE` hoặc flag `--proxy-base`, kèm `--app` nếu Gateway dùng sub-path (vd `/myapp/v1beta`).
- Key & mật khẩu truyền qua `GEMINI_API_KEY` và `PROXY_PASSWORD` (tuyệt đối không lưu trong repo).
