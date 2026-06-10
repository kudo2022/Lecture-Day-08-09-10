# Quality report - Lab Day 10

**run_id sạch:** `final-clean-run`  
**run_id inject:** `inject-bad`  
**Ngày:** 2026-06-10

---

## 1. Tóm tắt số liệu

| Chỉ số | Inject bad | Sau fix | Ghi chú |
|--------|------------|---------|---------|
| `raw_records` | 247 | 247 | Cùng một raw export |
| `cleaned_records` | 28 | 29 | Inject mode cố tình loại 3 chunk refund 7 ngày và giữ 1 chunk 14 ngày |
| `quarantine_records` | 219 | 218 | Chênh 1 row do snapshot inject |
| `policy_refund_v4` cleaned rows | 6 | 7 | Khôi phục chunk 7 ngày ở run sạch |
| Expectation halt? | Có | Không | `refund_no_stale_14d_window` fail ở inject, pass ở run sạch |

---

## 2. Before / after retrieval

**File evidence**

- `artifacts/eval/after_inject_bad.csv`
- `artifacts/eval/eval_after_fix.csv`

**Câu hỏi then chốt: `q_refund_window`**

- Trước fix (`inject-bad`): `top1_preview` là chunk ngoại lệ hoàn tiền cho hàng kỹ thuật số, không phải chunk 7 ngày.
- Sau fix (`final-clean-run`): `top1_preview` quay lại đúng chunk `Yêu cầu được gửi trong vòng 7 ngày làm việc kể từ thời điểm xác nhận đơn hàng.`

Điểm đáng chú ý là `contains_expected` vẫn là `yes` ở cả hai file vì top-k=10 còn chứa những token phù hợp ở phần ngữ cảnh rộng hơn. Tuy vậy, top-1 retrieval đã tệ đi rõ ràng ở snapshot inject và hồi phục sau khi publish lại snapshot sạch. Đây là dấu hiệu dữ liệu xấu ảnh hưởng tới precision của retrieval trước khi làm hỏng hoàn toàn recall.

**Câu HR version**

- `gq_d10_09` pass ở run sạch với `top1_doc_id=hr_leave_policy`, `contains_expected=true`, `hits_forbidden=false`.
- Baseline ban đầu trước khi sửa pipeline từng fail expectation `hr_leave_no_stale_10d_annual` vì còn 2 chunk `10 ngày phép năm` trong cleaned set.

---

## 3. Freshness & monitor

- `python etl_pipeline.py freshness --manifest artifacts/manifests/manifest_final-clean-run.json`
- Kết quả: `FAIL`
- Lý do: `latest_exported_at = 2026-04-11T00:00:00Z`, trong khi SLA mặc định là 24 giờ và ngày chạy là 2026-06-10.

Diễn giải:

- Với lab này, `FAIL` là hợp lý vì dữ liệu mẫu là snapshot tĩnh.
- Trong production, runbook cần tách rõ snapshot lab với dữ liệu vận hành thật; nếu không có export mới thì hệ thống phải cảnh báo thay vì coi đó là dữ liệu “tươi”.

---

## 4. Corruption inject (Sprint 3)

Lệnh dùng:

```powershell
python etl_pipeline.py run --run-id inject-bad --no-refund-fix --skip-validate
```

Inject mode đã mô phỏng một snapshot publish sai version:

- Giữ lại 1 chunk refund còn `14 ngày làm việc`
- Chủ động loại 3 chunk refund `7 ngày` tương ứng (`inject_mode_refund_window_shadowed`)
- Làm expectation `refund_no_stale_14d_window` fail với `violations=1`

Log chứng cứ nằm ở:

- `artifacts/logs/run_inject-bad.log`
- `artifacts/manifests/manifest_inject-bad.json`

---

## 5. Hạn chế & việc chưa làm

- Query về escalation P1 vẫn cần top-k rộng để ổn định; top-1 chưa luôn là chunk tốt nhất.
- Freshness hiện mới dựa trên manifest timestamp, chưa có watermark thật từ source system.
- Chưa có lexical rerank hoặc query expansion để tách rõ P1/P2 trong SLA retrieval.
