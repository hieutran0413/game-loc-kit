# Quy trình End-to-End Việt Hóa Game

Tài liệu này mô tả luồng chuẩn 6 bước rút ra từ dự án `AnimalCrossing_VietHoa` để khởi tạo, dịch, hiệu đính, kiểm định và đóng gói bản Việt hóa cho một tựa game mới (đặc biệt các game Nintendo Switch dùng `.sarc.zs` / `.msbt` / `ResourceSizeTable.srsizetable`).

---

## Bước 1: Khởi tạo repo dự án mới

```sh
./bin/game-loc-kit init /path/to/MyGame_VietHoa \
  --name "My Game Title" \
  --title-id "0100000000000000" \
  --version "1.0.0" \
  --region "USen"
```

Sau khi tạo, cập nhật:
- `loc_project.json`: điền `romfs_message_dir`, `rstc_path`, `archive_glob`, `proxy_base` (nếu dùng Gateway).
- `docs/design/TRANSLATION_STYLE_CONTRACT.md`: khóa ma trận xưng hô và bảng thuật ngữ.
- `docs/design/persona_rules.json`: cấu hình gợi ý persona/content và rule kiểm tra phong cách (xem mẫu tại `templates/presets/acnh_persona_example.json`).

---

## Bước 2: Bóc tách văn bản gốc (`raw/` và `translated/`)

```sh
# Bóc bản tiếng Anh / gốc từ RomFS vào raw/
game-loc-kit dump --romfs /path/to/RomFS/Message --out raw --glob "*_USen.sarc.zs"

# Tạo bản sao khởi điểm cho translated/ (hoặc import từ bản dịch có sẵn với --translated)
game-loc-kit dump --romfs /path/to/RomFS/Message --out translated --glob "*_USen.sarc.zs"
```

Nguyên tắc vàng: giữ `raw/` bất biến để đối chiếu nguồn nhị phân đích; chỉ sửa trường `dst` trong `translated/`.

---

## Bước 3: Dịch & Hiệu đính theo luồng an toàn

Chọn một trong hai luồng AI hoặc phối hợp cả hai:

### Luồng A: Dịch qua CSV + Gemini API / Gateway (tốc độ cao cho hàng chục nghìn dòng)
1. Xuất CSV chuẩn BOM UTF-8 kèm manifest snapshot:
   ```sh
   game-loc-kit csv --root . export --out workbench/session-01 --window 1
   ```
2. Chạy Gemini Gateway có checkpoint + retry 429 + bảo toàn tag/glyph:
   ```sh
   export GEMINI_API_KEY="..."
   game-loc-kit gemini --root . \
     --csv workbench/session-01/all.csv \
     --out workbench/session-01/all.edited.csv \
     --proxy-base "https://your-gateway.example.com" \
     --batch-size 30 --workers 1 --delay 2.5
   ```
3. Khi cần chỉnh sửa hàng nghìn câu lỗi theo `file:label` an toàn, ghi vào JSON ledger rồi áp đè bằng `overrides`:
   ```sh
   game-loc-kit overrides --csv workbench/session-01/all.edited.csv --ledger fixes.json --apply
   ```

### Luồng B: Dịch 100% offline bằng Ollama + che tag `[[KEEP_0000]]`
```sh
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 ollama serve
game-loc-kit ollama --root . doctor --model qwen3:4b
game-loc-kit ollama --root . run --scope TalkSys_USen --mode unreviewed --limit 100 --out workbench/local-run
game-loc-kit ollama --root . apply workbench/local-run
```

---

## Bước 4: Duyệt ngữ cảnh & ghi sổ Ledger

Dữ liệu AI sinh ra mới là `draft`. Để nghiệm thu từng câu với bằng chứng `speaker / listener / situation / context_evidence`:

```sh
game-loc-kit batches --root . plan --workers 4 --batch-size 20 --out workbench/plan.json
game-loc-kit batches --root . export --plan workbench/plan.json --batch b000001 --out workbench/b000001.json
# Điền proposal, speaker, listener, situation, context_evidence, approved: true
game-loc-kit batches --root . validate workbench/b000001.json
game-loc-kit batches --root . apply workbench/b000001.json
```

---

## Bước 5: Chụp Snapshot & Chạy QA 2 vòng (`Delta = 0`)

Khi phát hành hoặc có bản chạy dịch dở, luôn dựng snapshot độc lập rồi mới kiểm định:

```sh
game-loc-kit snapshot \
  --base translated \
  --csv workbench/session-01/all.edited.csv \
  --ledger workbench/editorial_overrides.json \
  --ledger workbench/live_audit_overrides.json \
  --out workbench/release-candidate

game-loc-kit qa --root . \
  --translated workbench/release-candidate/translated \
  --raw raw \
  --out workbench/release-candidate
```

Kiểm tra báo cáo `qa-round-n1.json` và `qa-round-n2.json`:
- `delta_zero` phải là `true`.
- `blocking_errors` (`technical_errors`, `placeholder_leaks`) phải là `0`.
- Rà hết các mục `idiom_calques`, `slang_leaks`, `untranslated_english`, `persona_violations` trước khi build.

---

## Bước 6: Rebuild Archive, Vá RSTC và Đóng Gói Switch LayeredFS

```sh
# 1. Build toàn bộ archive đích kèm kiểm chứng round-trip MSBT -> SARC -> Zstd
game-loc-kit build --root . \
  --romfs /path/to/RomFS/Message \
  --translated workbench/release-candidate/translated \
  --out workbench/release-candidate/output

# 2. Đóng gói thư mục atmosphere/contents/<TITLE_ID>/romfs/, tự vá RSTC, tạo SHA256SUMS.txt & ZIP
game-loc-kit package-switch \
  --title-id "0100000000000000" \
  --version "v1.0.0" \
  --archives workbench/release-candidate/output \
  --rstc /path/to/RomFS/System/Resource/ResourceSizeTable.srsizetable \
  --staging workbench/release-candidate/staging \
  --zip dist/MyGame_VietHoa_Switch_v1.0.0.zip
```
