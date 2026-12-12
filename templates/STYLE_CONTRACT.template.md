# Hợp đồng phong cách dịch và quy chuẩn ngôn ngữ
## {{PROJECT_NAME}} — Bản Việt hóa

> **Phiên bản hợp đồng:** 1.0 ({{GAME_VERSION}} / {{REGION}})
> **Nguyên tắc tối cao:** Khóa cứng xưng hô theo nhân vật, cấm regex tìm-thay hàng loạt, bảo toàn 100% `{TAG:...}` & PUA glyph, tuyệt đối không dịch máy từng chữ thành ngữ/tiếng lóng.

---

## 1. Điều Khoản Chống Hồi Quy (Anti-Regression Contract)

1. **Cấm tìm-thay thế mù quáng:**
   - Regex chỉ dùng để quét ứng viên (chỉ đọc) và kiểm tra hồi quy sau khi dịch.
   - Mọi cập nhật bản dịch phải trỏ chính xác từng cặp `file + label` và giữ nguyên cấu trúc thẻ của `src`.
2. **Bảo toàn 100% thẻ `{TAG:...}` và PUA glyph:**
   - Giữ đúng số lượng, mã hex chẵn byte và thứ tự logic của `{TAG:...}` và PUA glyph từ `raw/`.
   - Đặt biến động (tên người chơi, tên vật phẩm, số lượng) nằm trọn trong cụm danh từ/động từ tiếng Việt hoàn chỉnh; không dời thẻ ra ngoài cụm để làm lệch phạm vi màu hoặc ngữ pháp.
3. **Không dịch máy nguyên nghĩa (Zero Machine Translation Calques):**
   - Thành ngữ và tiếng lóng phải dịch thoát ý đúng sắc thái ngữ cảnh (tránh kiểu dịch từng chữ như *dưới thời tiết*, *cắn viên đạn*, *trên hàng rào*, *đổ trà*...).
   - Giữ đúng mức độ khẳng định, phủ định, điều kiện và cấu trúc lựa chọn Yes/No.

---

## 2. Phân Loại Nội Dung & Xưng Hô

- **UI / Menu / Thông báo hệ thống:** ngắn gọn, rõ hành động, ưu tiên lược đại từ nếu đã rõ ý; nếu cần gọi người chơi, dùng `bạn` nhất quán.
- **Vật phẩm / Kỹ năng / Thuật ngữ:** chốt bảng thuật ngữ chung ngay từ đầu (tên riêng giữ hay dịch, đơn vị tiền tệ, loại/màu/chất liệu).
- **Hội thoại nhân vật:** điền rõ vai người nói - người nghe trong ma trận dưới đây:

| Mã / Thư mục / Nhân vật | Vai trò & Tính cách | Tự xưng | Gọi người chơi | Ghi chú giọng thoại |
| :--- | :--- | :---: | :---: | :--- |
| `player_choice` | Đáp án lựa chọn của người chơi | `mình` / lược | tùy cảnh | Không gán nhầm giọng NPC cho lựa chọn người chơi |
| `system` | Hướng dẫn / thông báo hệ thống | lược | `bạn` | Trung tính, rõ ràng, không thêm khẩu ngữ |
| `npc_sample` | *(Điền nhân vật cụ thể của dự án)* | `tôi` / `tớ` | `cậu` / `bạn` | *(Mô tả nhịp câu, từ đệm, điều cấm)* |

---

## 3. Quy Chuẩn Xử Lý Nháp AI (Gateway / Local Ollama)

- Bản dịch sinh tự động có trạng thái `draft` hoặc `translated` kỹ thuật, **chưa phải bản đã nghiệm thu ngữ nghĩa**.
- Khi làm việc với CSV: chỉ sửa các cột cho phép (`proposal`, `status`, `reviewer`, `speaker`, `listener`, `situation`, `context_evidence`, `notes`), giữ nguyên các cột gốc.
- Khi cần sửa đè có kiểm soát trên CSV đang chạy/lưu kho, ghi vào JSON override ledger rồi áp bằng `game-loc-kit overrides`.

---

## 4. Nghiệm Thu & Phát Hành

- Mọi bản phát hành phải đạt kiểm thử round-trip nhị phân MSBT -> SARC -> Zstd, vá RSTC (nếu game dùng `ResourceSizeTable.srsizetable`), QA 2 vòng `Delta = 0` và kiểm chứng hiển thị thực tế trên máy đích.
