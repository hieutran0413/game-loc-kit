# Dịch bằng AI local qua Ollama (Không dùng cloud)

Module `game_loc_kit.local_translate` gọi trực tiếp model Ollama chạy trên loopback (`127.0.0.1` / `localhost`), vô hiệu hóa proxy/redirect và chặn model cloud để bảo vệ dữ liệu bản dịch và tránh phát sinh chi phí.

## Thiết lập server local

```sh
brew install ollama
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 ollama serve
ollama pull qwen3:4b
```

## Kiểm tra và chạy

```sh
game-loc-kit ollama --root . doctor --model qwen3:4b

game-loc-kit ollama --root . run \
  --scope Dialog_USen/Example.msbt.json \
  --label 001 --mode all --batch-size 2 \
  --out workbench/local_translation/sample-run
```

- Mọi thẻ `{TAG:...}`, glyph PUA và khoảng trắng kề được che thành mã `[[KEEP_0000]]`; model chỉ điền nội dung văn bản vào từng khóa `parts.s0`, `parts.s1`, ... theo schema bắt buộc.
- Bản sinh ra chỉ là nháp nằm trong `drafts/`, không sửa `translated/` và **không** tự ghi `context_reviewed` vào `translation_review_ledger.json`.
- Khi cần đưa bản nháp vào `translated/` (kèm backup an toàn), chạy:

```sh
game-loc-kit ollama --root . apply workbench/local_translation/sample-run
```
