# Kiến trúc pipeline - Lab Day 10

**Nhóm:** Workspace Owner (Codex-assisted)  
**Cập nhật:** 2026-06-10

---

## 1. Sơ đồ luồng

```text
data/raw/policy_export_dirty.csv
    |
    v
[ingest]
  - load_raw_csv()
  - log raw_records + run_id
    |
    v
[clean]
  - allowlist từ contracts/data_contract.yaml
  - normalize effective_date/exported_at
  - cutoff version theo doc_id
  - bỏ stale HR/refund/noisy prefix
  - dedupe normalized chunk_text
    |------------------------------> artifacts/quarantine/quarantine_<run_id>.csv
    |                                 + reason codes
    v
[validate]
  - halt/warn expectations
  - doc coverage, ISO timestamp, refund 14d, HR stale
    |
    +--> artifacts/logs/run_<run_id>.log
    +--> artifacts/manifests/manifest_<run_id>.json
    |
    v
[embed]
  - Chroma upsert theo chunk_id ổn định
  - prune vector id không còn trong cleaned snapshot
    |
    v
collection day10_kb
    |
    v
eval_retrieval.py / grading_run.py / Day 09 retrieval worker
```

**Điểm đo chính**

- `run_id` xuất hiện trong log và manifest để nối lineage.
- `quarantine_reason_counts` cho biết rule nào đang tác động mạnh nhất.
- `latest_exported_at` trong manifest là đầu vào cho freshness check.
- `embed_prune_removed` xác nhận publish theo snapshot, không để vector cũ bám lại.

---

## 2. Ranh giới trách nhiệm

| Thành phần | Input | Output | Owner nhóm |
|------------|-------|--------|------------|
| Ingest | `policy_export_dirty.csv` | `rows` trong bộ nhớ + `raw_records` | Workspace owner |
| Transform | raw rows + contract | cleaned rows + quarantine rows | Workspace owner |
| Quality | cleaned rows | expectation log + halt/warn | Workspace owner |
| Embed | cleaned CSV | collection `day10_kb` | Workspace owner |
| Monitor | manifest | PASS/WARN/FAIL freshness result | Workspace owner |

---

## 3. Idempotency & rerun

- `chunk_id` được tính từ `doc_id + effective_date + normalized chunk_text`, nên rerun cùng snapshot sẽ tạo cùng ID.
- Embed dùng `upsert(ids=chunk_id)` thay vì insert mới, nên không phình collection khi chạy lại.
- Sau mỗi run, pipeline lấy snapshot hiện tại của collection và `delete()` toàn bộ ID không còn trong cleaned CSV. Điều này làm collection phản ánh đúng cleaned snapshot cuối cùng.
- Ở `final-clean-run`, log ghi `embed_prune_removed=1` vì pipeline đã xoá 1 vector stale còn sót lại từ `inject-bad` trước khi publish lại snapshot sạch.

---

## 4. Liên hệ Day 09

- Day 09 cần corpus sạch để retrieval worker không kéo nhầm policy cũ.
- Lab này giữ collection riêng `day10_kb` để cô lập thử nghiệm và grading; khi nối lại Day 09 có thể cho retrieval worker trỏ sang collection này hoặc copy logic prune/upsert sang collection production.
- Hai phần gắn nhau ở chỗ: Day 09 route đúng không đủ, nếu Day 10 publish sai snapshot thì supervisor vẫn trả lời sai version.

---

## 5. Rủi ro đã biết

- Query về escalation P1 vẫn cần top-k rộng hơn để bắt đủ chunk liên quan; top-1 chưa thật sự ổn định cho mọi phrasing.
- Freshness hiện đang `FAIL` vì snapshot dữ liệu mẫu dừng ở `2026-04-11T00:00:00Z`, trong khi SLA mặc định là 24 giờ và ngày chạy là `2026-06-10`.
- Pipeline hiện xử lý CSV export; nếu nguồn sau này đổi sang API/CDC thật thì cần thêm checksum/source watermark thay vì chỉ dựa vào `exported_at`.
