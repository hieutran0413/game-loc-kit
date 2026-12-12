# game-loc-kit

Bộ công cụ, quy trình (workflow), hợp đồng kiểm chuẩn và bộ kiểm thử tự động để bản địa hóa game tiếng Việt (đặc biệt các game Nintendo Switch dùng `SARC` / `Zstd` / `MSBT` / `ResourceSizeTable.srsizetable`), được rút gọn và chuẩn hóa thành thư viện tái sử dụng từ dự án [AnimalCrossing_VietHoa](https://github.com/hieutran0413/AnimalCrossing_VietHoa).

---

## Điểm cốt lõi

- **Không phụ thuộc dữ liệu riêng của một game**: toàn bộ cấu hình dự án (`title_id`, `romfs_message_dir`, `rstc_path`, quy tắc xưng hô theo nhân vật, từ điển quét calque) được tách vào `loc_project.json`, `persona_rules.json` và `qa_patterns.json`.
- **Zero pip dependencies cho pipeline dịch & QA**: viết bằng thư viện chuẩn Python 3.11+ (`json`, `csv`, `fcntl`, `urllib`, `concurrent.futures`, `struct`, `zipfile`). Chỉ cần `zstd` CLI cho file `.sarc.zs` và tùy chọn `oead` khi vá bảng `ResourceSizeTable.srsizetable` (Yaz0 RSTC).
- **Bảo toàn 100% dữ liệu & nhị phân**:
  - Kiểm tra chặt `{TAG:hex}`, ký tự PUA (BMP & Planes 15-16), ký tự `NUL` và surrogate Unicode.
  - Khóa ghi bằng `flock` + `fsync` + `os.replace`.
  - Round-trip MSBT -> SARC -> Zstd ở bước `build`, và QA 2 vòng (`n+1`, `n+2`) bảo đảm `Delta = 0` trước khi đóng gói Switch LayeredFS.

---

## Cấu trúc thư mục

```text
game-loc-kit/
├── bin/game-loc-kit             # CLI wrapper chạy trực tiếp không cần cài đặt
├── src/game_loc_kit/            # Mã nguồn lõi Python
│   ├── integrity.py             # Hash SHA-256, JSON atomic I/O, check_tags(), PUA glyphs
│   ├── config.py                # Nạp loc_project.json, env override và persona_rules.json
│   ├── msbt_sarc.py             # Parser/Builder MSBT (MsgStdBn), SARC (oead + fallback Python), Zstd
│   ├── archive_io.py            # Extract (dump) & rebuild (build) .sarc(.zs) kèm round-trip check
│   ├── patch_rstc.py            # Vá Yaz0 ResourceSizeTable.srsizetable (+256 KiB headroom)
│   ├── translation_review.py    # Packet ngữ cảnh & sổ duyệt translation_review_ledger.json
│   ├── translation_batches.py   # Hàng đợi duyệt đa worker, theo dõi snapshot ngữ cảnh & links.json
│   ├── translation_csv.py       # Xuất/tách/nhập CSV UTF-8 BOM + kiểm định manifest
│   ├── editorial_overrides.py   # Áp JSON override ledger theo file:label vào CSV bằng flock + fsync
│   ├── snapshot_builder.py      # Tạo cây snapshot translated/ độc lập từ CSV + overrides để build
│   ├── local_translate.py       # Dịch local 100% qua Ollama loopback + che tag [[KEEP_0000]]
│   ├── gemini_gateway.py        # Dịch CSV đa luồng qua Gemini API / Gateway (429 backoff, split, sửa <=10 câu)
│   ├── qa_checks.py             # Quét lỗi kỹ thuật, sót tiếng Anh, calque, slang, persona + QA 2 vòng Delta=0
│   ├── switch_packager.py       # Đóng gói Atmosphere LayeredFS (contents/<TITLE_ID>/romfs/...) + SHA256SUMS + ZIP
│   ├── init_project.py          # Khởi tạo dự án dịch game mới từ bộ template
│   └── cli.py                   # Entrypoint thống nhất `game-loc-kit`
├── docs/                        # Tài liệu quy trình & bài học kiến trúc
├── templates/                   # Template AGENTS.md, Style Contract, config, từ điển calque tiếng Việt
└── tests/                       # Bộ unittest hồi quy tự động
```

---

## Lệnh CLI nhanh (`./bin/game-loc-kit` hoặc `PYTHONPATH=src python3 -m game_loc_kit`)

| Lệnh | Chức năng chính |
| :--- | :--- |
| `init` | Tạo nhanh cấu trúc dự án mới (`loc_project.json`, `AGENTS.md`, Style Contract, mẫu QA & persona) |
| `dump` | Bóc `.sarc.zs` / `.sarc` và `.msbt` ra `raw/` hoặc `translated/` dạng JSON |
| `build` | Biên dịch `translated/*.msbt.json` thành `.sarc.zs` đối chiếu vanilla gốc với kiểm tra round-trip |
| `rstc` | Cập nhật `ResourceSizeTable.srsizetable` cho các archive mới build |
| `csv` | Xuất (`export`), chia nhỏ (`split`) và nhập lại (`merge`) CSV có kiểm tra snapshot |
| `gemini` | Dịch / hiệu đính CSV tốc độ cao qua Gemini API hoặc Gateway cá nhân |
| `ollama` | Dịch offline qua Ollama trên `127.0.0.1` với cơ chế bảo vệ tag `[[KEEP_0000]]` |
| `review` / `batches` | Lập kế hoạch, xuất packet ngữ cảnh, xác minh `approved` và ghi sổ ledger có hash phụ thuộc |
| `overrides` | Áp sổ sửa lỗi `file:label` vào CSV bằng cơ chế atomic `flock` |
| `snapshot` | Kết xuất CSV checkpoint + các sổ override thành cây `translated/` sạch trước khi QA/build |
| `qa` | Quét lỗi nhị phân, calque, slang, sót tiếng Anh, quy tắc persona và đối chiếu 2 vòng `Delta = 0` |
| `package-switch` | Đóng gói thư mục Atmosphere LayeredFS kèm RSTC đã vá, `manifest.json`, `SHA256SUMS.txt` và ZIP |

Xem chi tiết từng bước tại [docs/WORKFLOW_END_TO_END.md](docs/WORKFLOW_END_TO_END.md).

---

## Quickstart cho dự án mới

```sh
# 1. Tạo workspace dự án mới
./bin/game-loc-kit init /path/to/MyGame_VietHoa \
  --name "My Switch Game" \
  --title-id "0100000000000000" \
  --version "1.0.0" \
  --region "USen"

# 2. Bóc tách nguồn
cd /path/to/MyGame_VietHoa
/path/to/game-loc-kit/bin/game-loc-kit dump \
  --romfs /path/to/RomFS/Message --out raw --glob "*_USen.sarc.zs"
cp -R raw/* translated/

# 3. Xuất CSV & dịch / hiệu đính -> Chụp snapshot -> QA 2 vòng -> Build & Đóng gói Switch ZIP
```

---

## Kiểm thử bộ toolkit

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -p "test_*.py" -v
```

Yêu cầu hệ thống để chạy đầy đủ mọi test tích hợp:
- `python3` >= 3.11
- `zstd` CLI (`brew install zstd`)
- `oead` (`pip install oead`) nếu chạy kiểm thử vá Yaz0 `ResourceSizeTable.srsizetable` và test SARC bằng `oead`.
