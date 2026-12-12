# Agent Instructions - {{PROJECT_NAME}}

Tài liệu quy tắc làm việc cho AI agent và biên tập viên trong dự án Việt hóa **{{PROJECT_NAME}}** (`Title ID: {{TITLE_ID}}`, bản `{{GAME_VERSION}}`, vùng `{{REGION}}`).

## Quy tắc Bất Di Bất Dịch (Immutable Rules)

1. **TUYỆT ĐỐI CẤM TÌM KIẾM - THAY THẾ HÀNG LOẠT MÙ QUÁNG (NO BLIND REGEX REPLACEMENTS)**
   - Tuyệt đối không chạy script thay đại từ xưng hô trên diện rộng không kiểm tra ngữ cảnh.
   - Mọi chỉnh sửa phải đi qua khóa tường minh `file + label`, kèm đối chiếu `src`, người nói, người nghe và tình huống.

2. **MA TRẬN XƯNG HÔ & NHÂN VẬT CHUẨN**
   - Hoàn thiện bảng xưng hô trong `docs/design/TRANSLATION_STYLE_CONTRACT.md` và `docs/design/persona_rules.json` trước khi duyệt hàng loạt.
   - Không suy diễn persona chỉ từ tên thư mục hoặc câu lân cận nếu thiếu bằng chứng hội thoại.

3. **BẢO TOÀN 100% THẺ ĐIỀU KHIỂN & KÝ TỰ PHÍM/BIỂU TƯỢNG (TAG & PUA INTEGRITY)**
   - Mọi thẻ `{TAG:...}` và ký tự PUA (`U+E000..U+F8FF`, Planes 15-16) phải khớp 100% về số lượng, mã hex và thứ tự logic với chuỗi nguồn `raw/`.
   - Không đưa ký tự `NUL` (`\x00`), mã giữ chỗ tạm (`[[KEEP_...]]`) hoặc ký tự Unicode lỗi vào bản dịch.

4. **KHÔNG DỊCH MÁY NGUYÊN NGHĨA (ZERO MT CALQUES)**
   - Chuyển nghĩa thành ngữ, tiếng lóng và cách chơi chữ sang tiếng Việt tự nhiên theo đúng giọng nhân vật.

5. **QUY TRÌNH SNAPSHOT, QA 2 VÒNG & BUILD AN TOÀN**
   - Khi có tiến trình dịch đang chạy hoặc file `.lock` đang bị giữ, không ghi đè CSV chính; dùng `game-loc-kit snapshot` trên bản chụp.
   - Chạy `game-loc-kit qa` 2 vòng (`n+1`, `n+2`) bảo đảm `delta_zero = true` và `blocking_errors = 0`.
   - Rebuild `.sarc.zs` bằng `game-loc-kit build` đối chiếu vanilla gốc, vá `ResourceSizeTable.srsizetable` bằng `game-loc-kit rstc`, và đóng gói bằng `game-loc-kit package-switch`.
