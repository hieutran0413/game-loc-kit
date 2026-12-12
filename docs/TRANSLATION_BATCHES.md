# Hàng đợi duyệt bản dịch theo ngữ cảnh (`batches` & `review`)

Hai module `game_loc_kit.translation_batches` và `game_loc_kit.translation_review` giúp phân chia công việc kiểm duyệt cho nhiều người hoặc nhiều AI agent mà không đụng nhầm cùng file hay bỏ sót bằng chứng ngữ cảnh.

## Luồng làm việc

```sh
# 1. Lập kế hoạch ưu tiên file rủi ro cao (tag lỗi, NUL, suspect phrase)
game-loc-kit batches --root . plan --workers 4 --batch-size 20 --out workbench/plan.json

# 2. Xem tiến độ và batch tiếp theo của từng worker
game-loc-kit batches --root . status --plan workbench/plan.json --out workbench/status-01.json

# 3. Xuất packet cho một batch kèm ngữ cảnh kề và liên kết cảnh tường minh (nếu có)
game-loc-kit batches --root . export \
  --plan workbench/plan.json --batch b000001 --window 3 --out workbench/b000001.json

# 4. Kiểm tra và áp dụng
game-loc-kit batches --root . validate workbench/b000001.json
game-loc-kit batches --root . apply workbench/b000001.json
```

Mọi bản ghi trong `translation_review_ledger.json` được gắn với:
- `src_sha256` và `dst_sha256`
- `contract_sha256`
- `context_dependencies` (hash của câu lân cận & câu liên kết trong `links.json`)

Nếu nguồn, bản dịch, hợp đồng hoặc ngữ cảnh lân cận thay đổi, `coverage` và `status` tự động hết hiệu lực lần duyệt cũ để tránh số liệu ảo.
