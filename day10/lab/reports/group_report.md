# Báo Cáo Nhóm - Lab Day 10: Data Pipeline & Data Observability

**Tên nhóm:** Workspace Owner (Codex-assisted)  
**Thành viên:**
| Tên | Vai trò (Day 10) | Email |
|-----|------------------|-------|
| ADMIN | Ingestion / Cleaning / Embed / Monitoring | local-workspace |

**Ngày nộp:** 2026-06-10  
**Repo:** `d:\Lab_Vinuni\DAY10\Lecture-Day-08-09-10\day10\lab`

---

## 1. Pipeline tổng quan

Pipeline của nhóm bắt đầu từ `data/raw/policy_export_dirty.csv`, sau đó đi qua bốn lớp rõ ràng: ingest, clean, validate và embed. Entry point là `python etl_pipeline.py run --run-id final-clean-run`. Trong log, `run_id` được ghi ngay từ đầu và được giữ xuyên suốt tới manifest, cleaned CSV, quarantine CSV và metadata của vector store. Điều này giúp truy lại một run cụ thể mà không cần đoán theo timestamp file.

Điểm thay đổi lớn nhất so với baseline là nhóm không còn hard-code allowlist và cutoff version trực tiếp trong code. Thay vào đó, `transform/cleaning_rules.py` đọc `contracts/data_contract.yaml` để biết 5 nguồn hợp lệ nào được phép đi tiếp và từ ngày hiệu lực nào mỗi tài liệu mới được coi là bản hiện hành. Cách này làm code và documentation khớp nhau, đồng thời biến contract thành “single source of truth” cho cleaning rule.

Luồng chạy một dòng:

```powershell
python etl_pipeline.py run --run-id final-clean-run
```

Ở run cuối, pipeline đọc `247` raw rows, giữ lại `29` cleaned rows và chuyển `218` rows sang quarantine. Collection `day10_kb` được publish theo snapshot bằng `upsert(chunk_id)` cộng với bước prune ID cũ để ngăn stale vector còn tồn tại sau các lần inject.

---

## 2. Cleaning & expectation

Nhóm giữ baseline rule quan trọng nhưng mở rộng thêm các rule có tác động đo được. Các rule mới chính là phần giải quyết những lỗ hổng README nhắc tới: `access_control_sop` bị bỏ qua, `exported_at` không đồng nhất, row cũ hơn canonical version vẫn lọt vào cleaned, và HR vẫn có chunk “10 ngày phép năm” dù metadata đã là 2026. Ngoài ra, pipeline còn làm sạch prefix nhiễu như `Nội dung không rõ ràng:` và `!!!`, rồi mới dedupe theo normalized text để tránh giữ nhầm biến thể bẩn của cùng một câu.

### 2a. Bảng metric_impact

| Rule / Expectation mới (tên ngắn) | Trước (số liệu) | Sau / khi inject (số liệu) | Chứng cứ (log / CSV / commit) |
|-----------------------------------|------------------|-----------------------------|-------------------------------|
| `contract_allowlist_access_control_sop` | Baseline cleaned thiếu `access_control_sop`, `gq_d10_10` không thể pass | `cleaned_doc_counts.access_control_sop = 5`, `gq_d10_10` pass | `manifest_final-clean-run.json`, `grading_run.jsonl` |
| `stale_effective_date_before_contract` | 0 row bị bắt theo cutoff, baseline cleaned còn 40 row lẫn bản cũ | `81` row bị quarantine theo cutoff contract | `manifest_final-clean-run.json` |
| `stale_hr_policy_content` | Baseline fail `hr_leave_no_stale_10d_annual` với `violations=2` | `8` row HR bị quarantine, expectation về 0 violation | `run_2026-06-10T09-08Z.log`, `run_final-clean-run.log` |
| `exported_at_iso_timestamp` | Baseline không kiểm `exported_at` | `non_iso_exported_at_rows=0` ở run sạch | `run_final-clean-run.log` |
| `required_doc_coverage` | Baseline thiếu 1 nguồn bắt buộc (`access_control_sop`) | `missing_required_doc_ids=[]` | `run_final-clean-run.log` |

**Rule chính (baseline + mở rộng):**

- allowlist đọc từ contract và bổ sung `access_control_sop`
- normalize `effective_date` và `exported_at` về ISO ổn định
- quarantine row cũ hơn cutoff version theo từng `doc_id`
- quarantine `hr_leave_policy` nếu còn annual leave bản cũ 10 ngày
- sanitize prefix nhiễu, sentence lặp và phrase lặp trước khi dedupe

**Ví dụ expectation fail và cách xử lý:**

Ở `inject-bad`, expectation `refund_no_stale_14d_window` fail với `violations=1`. Nhóm dùng fail này làm bằng chứng Sprint 3, sau đó rerun pipeline chuẩn để khôi phục snapshot sạch.

---

## 3. Before / after ảnh hưởng retrieval hoặc agent

Nhóm dùng đúng kịch bản Sprint 3 trong README: `python etl_pipeline.py run --run-id inject-bad --no-refund-fix --skip-validate`. Ở chế độ inject, pipeline mô phỏng publish nhầm snapshot refund cũ bằng cách giữ lại chunk `14 ngày làm việc` và shadow 3 chunk `7 ngày` tương ứng. Vì vậy `policy_refund_v4` trong cleaned set giảm từ `7` xuống `6`, còn `quarantine_reason_counts` xuất hiện thêm `inject_mode_refund_window_shadowed: 3`.

Evidence before/after nằm ở `artifacts/eval/after_inject_bad.csv` và `artifacts/eval/eval_after_fix.csv`. Với câu `q_refund_window`, top-1 preview ở run xấu không còn là chunk “7 ngày làm việc” mà trôi sang một chunk refund ngoại lệ khác. Sau khi publish lại `final-clean-run`, top-1 preview quay về đúng câu “Yêu cầu được gửi trong vòng 7 ngày làm việc kể từ thời điểm xác nhận đơn hàng.” Như vậy precision của retrieval giảm trong snapshot xấu rồi hồi phục trong snapshot sạch, dù top-k rộng vẫn còn đủ context để `contains_expected=yes`.

Kết quả định lượng cuối cùng vẫn đạt mục tiêu grading: `artifacts/eval/grading_run.jsonl` pass đủ 10 câu, và `python instructor_quick_check.py --grading ... --manifest ...` xác nhận cả `gq_d10_01` đến `gq_d10_10` đều `OK`.

---

## 4. Freshness & monitoring

Nhóm giữ SLA mặc định `24h` như `.env.example`. Khi chạy:

```powershell
python etl_pipeline.py freshness --manifest artifacts/manifests/manifest_final-clean-run.json
```

kết quả là `FAIL`, vì `latest_exported_at` của snapshot chỉ tới `2026-04-11T00:00:00Z` trong khi ngày chạy là `2026-06-10`. Đây là hành vi mong đợi cho data lab tĩnh. Nhóm không sửa timestamp giả để ép PASS; thay vào đó nhóm ghi rõ trong runbook rằng PASS/WARN/FAIL phải được hiểu theo SLA production, còn snapshot giảng dạy hiện tại nên được xem là intentionally stale.

---

## 5. Liên hệ Day 09

Day 09 cần retrieval worker đọc đúng version của policy. Day 10 cung cấp chính lớp “đảm bảo đúng version” đó. Nhóm để collection riêng `day10_kb` để chấm bài và debug rõ ràng, nhưng kiến trúc prune/upsert theo snapshot hoàn toàn có thể gắn lại vào retrieval worker của Day 09. Điểm rút ra là supervisor route tốt không cứu được một corpus stale; Day 10 phải chặn lỗi dữ liệu trước khi Day 09 bắt đầu suy luận.

---

## 6. Rủi ro còn lại & việc chưa làm

- Query về escalation P1 vẫn cần top-k rộng hơn để ổn định; chưa có lexical rerank.
- Freshness mới đo ở boundary publish, chưa đo thêm ingest watermark hay source watermark.
- Chưa có test tự động bằng `pytest` cho từng cleaning rule; hiện tại validation chủ yếu đi qua expectation suite và artifact run thật.
