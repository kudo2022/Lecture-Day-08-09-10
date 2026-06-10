# Runbook - Lab Day 10

---

## Symptom

- Agent trả lời sai cửa sổ refund hoặc kéo nhầm chunk cũ.
- Câu hỏi HR dưới 3 năm kinh nghiệm trả về `10 ngày phép năm` thay vì `12 ngày`.
- Level 4 Admin Access không xuất hiện trong retrieval vì `access_control_sop` không được publish.

---

## Detection

- `artifacts/logs/run_<run_id>.log` có expectation fail.
- `artifacts/manifests/manifest_<run_id>.json` cho thấy `cleaned_doc_counts` thiếu một doc_id bắt buộc.
- `eval_retrieval.py` cho thấy top-1 preview lệch ngữ cảnh, ví dụ `q_refund_window` ở `inject-bad`.
- `etl_pipeline.py freshness --manifest ...` trả `FAIL` nếu snapshot quá cũ so với SLA.

**PASS / WARN / FAIL**

- `PASS`: `age_hours <= 0.75 * sla_hours`
- `WARN`: timestamp thiếu hoặc age nằm trong vùng `0.75 * SLA` đến `SLA`
- `FAIL`: `age_hours > SLA`

Với dữ liệu mẫu hiện tại, freshness là `FAIL` vì `latest_exported_at = 2026-04-11T00:00:00Z` trong khi SLA mặc định chỉ 24 giờ.

---

## Diagnosis

| Bước | Việc làm | Kết quả mong đợi |
|------|----------|------------------|
| 1 | Mở `artifacts/manifests/manifest_final-clean-run.json` | Thấy `cleaned_records=29`, đủ 5 doc_id, expectation pass |
| 2 | Mở `artifacts/manifests/manifest_inject-bad.json` | Thấy `refund_no_stale_14d_window` fail và `policy_refund_v4` giảm còn 6 row |
| 3 | Mở `artifacts/quarantine/quarantine_<run_id>.csv` | Xác định row nào bị loại vì `unknown_doc_id`, `stale_hr_policy_content`, `stale_effective_date_before_contract` |
| 4 | Chạy `python eval_retrieval.py --out artifacts/eval/eval_after_fix.csv` | So sánh `top1_preview` giữa run xấu và run sạch |
| 5 | Chạy `python grading_run.py --out artifacts/eval/grading_run.jsonl` | Verify 10 câu grading đều `contains_expected=true`, `hits_forbidden=false` |

---

## Mitigation

1. Nếu expectation fail ở pipeline chuẩn, không publish tiếp. Đọc log và sửa rule/contract trước.
2. Nếu collection đang ở trạng thái inject-bad, rerun:

```powershell
python etl_pipeline.py run --run-id final-clean-run
```

3. Nếu lỗi do source chưa đăng ký, thêm `doc_id` vào `allowed_doc_ids` trong contract rồi rerun.
4. Nếu freshness `FAIL` nhưng đây là snapshot lab tĩnh, giữ cảnh báo trong report và không dùng kết quả này làm production SLA.

---

## Prevention

- Giữ `allowed_doc_ids` và cutoff version trong `contracts/data_contract.yaml` thay vì hard-code rải rác.
- Duy trì halt-level expectations cho:
  - `required_doc_coverage`
  - `refund_no_stale_14d_window`
  - `hr_leave_no_stale_10d_annual`
  - `exported_at_iso_timestamp`
- Giữ quy trình publish theo snapshot: upsert `chunk_id` + prune stale vector IDs.
- Mở rộng bộ eval thêm slice lexical cho các câu dễ nhiễu như escalation P1 để top-1 ổn định hơn, không chỉ top-k chứa được đáp án.
