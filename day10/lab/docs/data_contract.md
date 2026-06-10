# Data contract - Lab Day 10

> File nguồn chuẩn là [contracts/data_contract.yaml](../contracts/data_contract.yaml).

---

## 1. Nguồn dữ liệu (source map)

| Nguồn | Phương thức ingest | Failure mode chính | Metric / alert |
|-------|--------------------|--------------------|----------------|
| `policy_refund_v4` | CSV export từ hệ ticket/policy | stale 14-day window, duplicate refund chunk, note migration cũ | `refund_no_stale_14d_window`, `cleaned_doc_counts.policy_refund_v4` |
| `sla_p1_2026` | CSV export từ knowledge base IT | nhầm chunk P1/P2, missing effective date | `required_doc_coverage`, `missing_effective_date` |
| `it_helpdesk_faq` | CSV export từ FAQ nội bộ | row rỗng, noisy prefix, metadata sai ngày | `chunk_min_length_8`, `exported_at_iso_timestamp` |
| `hr_leave_policy` | CSV export từ HR policy store | conflict 2025 vs 2026, 10 ngày phép năm lẫn vào bản mới | `hr_leave_no_stale_10d_annual`, `stale_hr_policy_content` |
| `access_control_sop` | CSV export từ IT Security SOP | source chưa đăng ký trong baseline, row rỗng, duplicate Level 4 | `required_doc_coverage`, `duplicate_chunk_text` |

**Các nguồn bị loại**

- `legacy_*`
- `invalid_doc_*`
- `security_policy`
- `data_privacy_guideline`

Những nguồn này không nằm trong contract hiện tại nên bị quarantine với reason `unknown_doc_id`.

---

## 2. Schema cleaned

| Cột | Kiểu | Bắt buộc | Ghi chú |
|-----|------|----------|---------|
| `chunk_id` | string | Có | Hash ổn định từ `doc_id + effective_date + normalized chunk_text` |
| `doc_id` | string | Có | Chỉ nhận 5 doc_id đã đăng ký |
| `chunk_text` | string | Có | Đã bỏ prefix noisy và phrase lặp |
| `effective_date` | date | Có | Chuẩn `YYYY-MM-DD` |
| `exported_at` | datetime | Có | Chuẩn ISO-8601, ví dụ `2026-04-11T00:00:00Z` |

---

## 3. Quy tắc quarantine vs drop

- Pipeline không silent-drop record. Tất cả row bị loại đều đi vào `artifacts/quarantine/quarantine_<run_id>.csv`.
- Mỗi row quarantine mang `reason` cụ thể, ví dụ:
  - `unknown_doc_id`
  - `stale_effective_date_before_contract`
  - `stale_hr_policy_content`
  - `missing_effective_date`
  - `missing_chunk_text`
  - `duplicate_chunk_text`
- Ở `final-clean-run`, phân bố quarantine là:
  - `unknown_doc_id`: 109
  - `stale_effective_date_before_contract`: 81
  - `duplicate_chunk_text`: 10
  - `stale_hr_policy_content`: 8
  - `missing_effective_date`: 6
  - `missing_chunk_text`: 4

---

## 4. Phiên bản & canonical

**Source of truth**

- Refund: `data/docs/policy_refund_v4.txt`
- SLA: `data/docs/sla_p1_2026.txt`
- FAQ: `data/docs/it_helpdesk_faq.txt`
- HR: `data/docs/hr_leave_policy.txt`
- Access control: `data/docs/access_control_sop.txt`

**Cutoff version đang áp dụng**

| doc_id | Min effective_date |
|--------|--------------------|
| `policy_refund_v4` | `2026-02-01` |
| `sla_p1_2026` | `2026-01-15` |
| `it_helpdesk_faq` | `2026-01-20` |
| `hr_leave_policy` | `2026-01-01` |
| `access_control_sop` | `2026-01-01` |

Ý nghĩa: nếu raw export mang cùng `doc_id` nhưng có `effective_date` cũ hơn mốc trên, pipeline coi đó là stale snapshot và quarantine thay vì đưa vào vector store.
