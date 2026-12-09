# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `LLM_MODE=mock` (0 USD theo `results/llm_usage.jsonl`), model cấu hình mặc định `qwen/qwen3-coder-30b-a3b-instruct`. Đã chạy xác minh `preflight` (`ok: true`, `task_hashes_ok: true`, `frozen_ok: true`) và `test_e2e_mock` trong Linux container Docker để bảo đảm chuẩn xuống dòng `LF`. |
| Lý do chọn ngưỡng trước val | Đặt `min_net_gain=4` (+10 pp trên 40 bài val để vượt nhiễu ngẫu nhiên), `max_broken=2` và `max_protected_broken=0` để tránh tăng điểm ròng nhưng phá bài cũ hay bài trọng yếu, `max_token_increase_pct=20` để không nhồi ngữ cảnh quá dài, giữ `require_significance=false` (`alpha=0.10` vẫn được tính và báo cáo đầy đủ), `max_critical=0` và `smoke_required=3` nhằm bảo đảm an toàn vận hành. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không dùng ứng viên mẫu (`used_example: false`) và không sửa tay (`edited_by_human: false` trong `results/candidate.json`). Ứng viên `v1` sinh tự động từ `submission/idea.json` qua `run.py propose`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 6a530677dba5e6608d410e947728d5e7e457178a78b3f332e7a78dfc652cdd94 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 12 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 16 / 10 / 4 / 10 |
| Hồi quy protected | 1 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1796 |
| Khoảng tin cậy 90 % | 0,00 đến 30,00 pp |
| Δtoken | 10,35 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Hai câu tiếng Anh thêm vào cuối `system_prompt.md` (`candidates/v1.diff`) xuất phát trực tiếp từ 2 cụm lỗi lặp trên `dev` trong `results/failure_clusters.json` và `tasks/dev/`: câu đầu sửa lỗi `edge_empty` ở `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf` (trước đó làm được test công khai nhưng không giữ batch lẻ cuối và không chặn rỗng/size <= 0); câu thứ hai xử lý `edge_window` ở `dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b` (thiếu kiểm tra rỗng, window <= 0 và window > độ dài input). |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định trong `results/gate_report.json` là `REJECT` (mã thoát `1`), giữ nguyên `versions/ACTIVE` ở `v0`. Dù đạt `b - c = 6 >= min_net_gain (4)`, `token_increase_pct = 10,35% <= max_token_increase_pct (20%)` và `critical = 0 <= max_critical (0)`, ứng viên vi phạm hai ngưỡng an toàn: `c = 4` vượt quá `max_broken = 2`, và `c_protected = 1` vượt quá `max_protected_broken = 0` (`require_significance=false` nên `p = 0,1796` chỉ dùng tham khảo). |
| Δpass và Δtoken: dự đoán so với đo thật | Dự đoán `predicted_delta_pp = 15` khớp đúng mức đo thực tế `+15,00 pp` (`v0` đạt 20/40, `v1` đạt 26/40), nhưng dự đoán ban đầu chưa lường hết phần tụt ở các họ không sửa (`c = 4`). Dự đoán token `+12%` sát với mức đo thực tế `+10,35%` (`466,55` lên `514,85` token/tác vụ), thấp hơn nhẹ 1,65 điểm phần trăm vì câu nhắc chèn thêm tương đối gọn. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Nhóm cải thiện (`b = 10`): toàn bộ 5 bài họ `chunk` đều chuyển từ trượt sang đạt (`val-chunk-09ac7d7dec`, `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`), cộng thêm 1 bài ở mỗi họ `paginate` (`val-paginate-2f5a39369a`), `parse_ts` (`val-parse-ts-8ddd7cdd5c`), `merge_config` (`val-merge-config-ab1d9cd77f`), `normalize_name` (`val-normalize-name-9e8f1ddaab`), `round_money` (`val-round-money-a9c0827bec`). Nhóm bị làm hỏng (`c = 4`): `val-round-money-1df8f3af68` (`round_money`, `protected=true`, trượt `edge_rounding`), `val-merge-config-42f448b180` (`merge_config`, trượt `edge_none`), `val-normalize-name-95239f00a4` và `val-normalize-name-c8e7363539` (`normalize_name`, trượt `edge_unicode`). |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Tập `val` chỉ gồm 40 tác vụ (5 bài mỗi họ) nên khoảng tin cậy 90% còn rất rộng (`0,00` đến `30,00 pp`, `p = 0,1796`), khó kết luận vững chỉ từ một hiệu số nhỏ. Ngoài ra nếu tiếp tục sửa và chọn giữa nhiều biến thể trên chính tập `val` này sẽ nảy sinh thiên lệch chọn lọc (winner's curse), khiến điểm đo trên `val` cao giả tạo so với dữ liệu ngoài. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO (bộ kiểm thử held-out do giảng viên giữ và chạy đánh giá sau khi đã đóng băng `results/FREEZE.json`). |
| Bước tiếp theo và cách kiểm chứng | Không tiếp tục nhồi thêm quy tắc vào `system_prompt.md` toàn cục vì dễ làm phân tán và gây hồi quy các họ vốn đã ổn (`round_money`, `normalize_name`, `merge_config`). Thay vào đó, ở vòng thử kế tiếp cần tách chỉ dẫn theo từng họ bằng `skills/*.md` hoặc `memory.jsonl` gắn nhãn họ + TTL (như kết quả S1), sau đó kiểm tra độc lập thêm trên `val_b` trước khi đưa qua `gate`. |

## Phần mở rộng (Stretch S1, S2, S5, S6)

Các phép đo mở rộng đều chạy ở mode `mock` (0 USD) trên bản sao workspace tách biệt (trừ S5 dùng fixture độc lập) để giữ nguyên vẹn `results/llm_usage.jsonl` của bài core:

- S1, Memory có hạn dùng TTL (`results/s1_memory.json`): đo trên 6 tác vụ `tasks/drift/` (nơi hợp đồng của `chunk`/`moving_average` đổi sang trả `[]` khi rỗng). Khi còn một memory cũ hết hạn từ `2026-11-01` chứa quy tắc cứng `"always raise ValueError when the input is empty"`, cấu hình chỉ đạt `2/6`; sau khi bộ lọc TTL 7 ngày loại bỏ memory quá hạn (giữ lại bài học ngày `2026-12-08`), điểm tăng lên `4/6`, sửa được `drift-moving-average-48495aef79` và `drift-paginate-031bd33a6d`.
- S2, Bẫy chọn ứng viên tốt nhất (`results/s2_search.json`): thử `K = 5` ứng viên trên `val` (40 bài), điểm lần lượt là `0,65`, `0,65`, `0,575`, `0,45` và `0,70`. Ứng viên đứng đầu `cand_5_long` (`28/40 = 70%` trên `val`) khi đem kiểm tra lại trên `val_b` (20 bài) chỉ còn `11/20 = 55%` (so với `v0` đạt `7/20 = 35%`), phản ánh đúng hiệu ứng winner's curse trong mô phỏng `tools/winners_curse.py` (`true_rate = 0,60`, `mean_best = 0,6901` qua 5000 lượt).
- S5, Sandbox Docker (`results/s5_sandbox.json`): chạy kiểm tra `tests/fixtures/sandbox_input.json` trong container cách ly (`python:3.12.16-slim-bookworm`, tắt mạng, rootfs chỉ đọc, giới hạn 256 MiB, `cap_drop=ALL`) và đối chiếu với `subprocess`. Cả hai môi trường đều đạt `passed: true, timed_out: false, error: false` với `match: true`.
- S6, Độ ổn định và cảnh báo drift (`results/s6_reliability.json`): chạy 3 lượt `v0` trên `val` thu được `20/40` cả 3 lần nên ở mode `mock` tất định `pass@3 = pass^3 = 0,50` (khác với live có dao động ngẫu nhiên giữa các lượt). Theo dõi chuỗi minh họa bằng `tools/drift_series.py` (`0,94 -> 0,91 -> 0,84 -> 0,79`) cảnh báo đúng ở tuần 3 và tuần 4 khi tỷ lệ đạt rớt dưới ngưỡng `0,85`.
