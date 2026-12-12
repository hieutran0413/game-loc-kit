# Trao đổi và chỉnh sửa bản dịch bằng CSV

Module `game_loc_kit.translation_csv` xuất toàn bộ chuỗi từ `raw/` + `translated/` ra bảng CSV chuẩn UTF-8 BOM, kèm `manifest.json` khóa hash snapshot và bản sao `STYLE_CONTRACT.md`.

## Lệnh cơ bản

```sh
# Xuất CSV
game-loc-kit csv --root . export --out workbench/csv-session --window 1

# Tách nhỏ thành từng phần 100 dòng
game-loc-kit csv --root . split workbench/csv-session/all.csv --out workbench/csv-session/parts --size 100

# Kiểm tra (dry-run ra packet, chưa ghi vào translated/ hay ledger)
game-loc-kit csv --root . merge \
  --manifest workbench/csv-session/manifest.json \
  --csv workbench/csv-session/edited.csv \
  --out workbench/csv-session/packets-check

# Áp dụng chính thức vào translated/ và ledger khi mọi dòng approved hợp lệ
game-loc-kit csv --root . merge \
  --manifest workbench/csv-session/manifest.json \
  --csv workbench/csv-session/edited.csv \
  --out workbench/csv-session/packets-apply --apply
```

## Cột bất biến vs cột được phép sửa

- Giữ nguyên: `file`, `label`, `source_archive`, `source`, `current`, `neighbors`.
- Được phép sửa: `proposal`, `status` (`draft`, `pending`, `approved`), `reviewer`, `speaker`, `listener`, `situation`, `context_evidence`, `notes`.
- Chỉ dòng `status=approved` có đủ bằng chứng bối cảnh, khớp snapshot `manifest.json` và khớp tag/PUA mới được `merge` chấp nhận.
