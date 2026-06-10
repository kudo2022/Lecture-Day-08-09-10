# Báo Cáo Cá Nhân - Lab Day 10: Data Pipeline & Observability

**Họ và tên:** ADMIN  
**Vai trò:** Cleaning / Quality / Embed / Monitoring  
**Ngày nộp:** 2026-06-10

---

## 1. Tôi phụ trách phần nào?

Tôi phụ trách phần lõi của pipeline Day 10, cụ thể là các file `transform/cleaning_rules.py`, `quality/expectations.py`, `etl_pipeline.py` và cập nhật `contracts/data_contract.yaml`. Mục tiêu của tôi là biến pipeline baseline từ trạng thái “chạy được nhưng chưa đủ sạch” thành một luồng có thể quarantine đúng, halt đúng và publish snapshot vector theo cách rerun an toàn. Tôi cũng là người chạy `inject-bad` để tạo evidence Sprint 3 rồi chạy lại `final-clean-run` để chốt collection sạch cho grading.

Phần việc này kết nối trực tiếp với các phần khác: cleaning rule quyết định chunk nào được embed, expectation quyết định khi nào phải dừng, còn manifest/log là đầu vào cho runbook và quality report. Bằng chứng rõ nhất nằm trong các run `inject-bad` và `final-clean-run`, nơi cùng một raw file 247 dòng nhưng cho hai snapshot khác nhau với hành vi expectation và top-1 retrieval khác nhau.

---

## 2. Một quyết định kỹ thuật

Quyết định kỹ thuật quan trọng nhất của tôi là không giữ allowlist và cutoff version dưới dạng hard-code rải rác trong code, mà đọc chúng từ `contracts/data_contract.yaml`. Tôi chọn cách này vì Day 10 không chỉ chấm việc “lọc được dữ liệu xấu”, mà còn chấm khả năng giữ cho data contract, docs và pipeline đồng bộ. Nếu sau này thêm `access_control_sop` hoặc đổi effective date canonical của `policy_refund_v4`, tôi chỉ cần sửa contract rồi rerun pipeline.

Tôi cũng chọn thiết kế `chunk_id` ổn định từ `doc_id + effective_date + normalized chunk_text` thay cho ID phụ thuộc thứ tự dòng. Lý do là pipeline Day 10 có inject, có prune và có rerun. Nếu ID không ổn định, Chroma sẽ phình lên hoặc phải xoá tay rất khó kiểm soát. Với ID ổn định, `embed_upsert` và `embed_prune_removed` trong log cho tôi bằng chứng rằng publish đang phản ánh snapshot cuối cùng chứ không chồng chéo nhiều version.

---

## 3. Một lỗi hoặc anomaly đã xử lý

Anomaly rõ nhất là HR policy vẫn còn dòng “10 ngày phép năm” lọt vào cleaned set dù metadata đã là 2026. Ở run baseline trước khi sửa, log có `expectation[hr_leave_no_stale_10d_annual] FAIL (halt) :: violations=2`. Điều đó cho thấy chỉ lọc theo ngày hiệu lực là chưa đủ, vì dữ liệu bẩn có thể mang ngày mới nhưng nội dung cũ.

Tôi xử lý bằng hai bước. Bước một là thêm cutoff theo contract để loại mọi row có `effective_date` cũ hơn canonical version. Bước hai là thêm rule nội dung cho `hr_leave_policy`: nếu chunk annual leave còn chứa `10 ngày phép năm` thì quarantine với reason `stale_hr_policy_content`, nhưng không động tới chunk nghỉ ốm `10 ngày/năm`. Sau khi sửa, `final-clean-run` có `expectation[hr_leave_no_stale_10d_annual] OK (halt) :: violations=0`, còn manifest ghi `stale_hr_policy_content: 8`.

---

## 4. Bằng chứng trước / sau

Run xấu của tôi là `inject-bad`. Trong log, nó ghi `expectation[refund_no_stale_14d_window] FAIL (halt) :: violations=1` và `cleaned_records=28`. Run sạch là `final-clean-run`, nơi cùng expectation đó chuyển thành `OK` và `cleaned_records=29`.

Trong retrieval evidence, câu `q_refund_window` ở `artifacts/eval/after_inject_bad.csv` có `top1_preview` là một chunk refund ngoại lệ, không phải chunk “7 ngày làm việc”. Sau khi rerun sạch, `artifacts/eval/eval_after_fix.csv` trả lại đúng top-1 preview: `Yêu cầu được gửi trong vòng 7 ngày làm việc kể từ thời điểm xác nhận đơn hàng.` Đây là bằng chứng rõ nhất cho thấy snapshot xấu làm precision retrieval giảm và snapshot sạch đã khôi phục lại.

---

## 5. Cải tiến tiếp theo

Nếu có thêm 2 giờ, tôi sẽ thêm một lớp lexical rerank hoặc query-specific boost cho các câu dễ nhiễu như escalation P1. Hiện tại grading đã pass 10/10 nhờ top-k rộng hơn, nhưng top-1 của vài câu SLA vẫn chưa đủ ổn định cho mọi phrasing. Tôi muốn biến phần này thành metric riêng trong expectation hoặc eval để tách rõ lỗi data khỏi lỗi retrieval ranking.
