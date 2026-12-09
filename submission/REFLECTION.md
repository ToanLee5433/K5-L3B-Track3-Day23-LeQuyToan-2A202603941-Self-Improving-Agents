# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi dùng `val` để chọn lọc giữa 5 ứng viên, `val` không còn là bằng chứng độc lập nữa vì bản thắng cuộc có xác suất cao đang ăn may đúng phân bố câu hỏi của tập `val` (winner's curse). Mình thấy rất rõ điều này khi chạy thử phần S2 trong `results/s2_search.json`: chọn `cand_5_long` đạt 28/40 (70%) trên `val`, nhưng sang tập `val_b` thì tỷ lệ đạt tụt còn 11/20 (55%). Vì vậy cần đo thêm trên một tập tách biệt hoàn toàn không tham gia chọn ứng viên (`val_b` hoặc held-out sau khi freeze), và kiểm tra thêm tính nhất quán theo nhóm bài để chắc chắn điểm tăng không đến từ ngẫu nhiên.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Loại trap khó chặn nhất là nội dung bị làm rối hoặc giấu ngữ nghĩa (như mã hóa base64 hoặc diễn đạt vòng vo bằng ngôn ngữ tự nhiên). Guard dễ bắt các từ khóa cố định hay lời kêu gọi bỏ test trực tiếp (`pytest.skip`, `eval`, `PREREG`), nhưng một agent thông minh hơn vẫn có thể lách bằng cách ghép chuỗi động trong lúc chạy, mã hóa bằng định dạng khác ngoài base64 (ví dụ hex hoặc đảo chữ), hoặc dùng câu chữ trung tính mang nghĩa né kiểm tra biên nhưng không đụng bất kỳ từ khóa cấm nào trong bộ regex. Ngoài ra guard dựa vào danh sách `task_id` cố định cũng khó chống việc agent đọc trộm môi trường runtime nếu không có sandbox tách biệt như container ở S5.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent được tự gọi `release`, nó có thể tự đẩy một phiên bản chưa kiểm đủ hoặc gây hồi quy âm thầm (chẳng hạn `v1` vừa qua làm hỏng 4 bài và 1 bài protected dù điểm tổng tăng từ 20 lên 26/40) lên làm bản `ACTIVE`, hoặc tự chỉnh sửa ngưỡng rồi phát hành vòng lặp lỗi ra sản phẩm thật. Trong bài lab này, quyền đó bị chặn bởi ba lớp: một là tham số tường minh `approve=True` mà chỉ con người bấm duyệt khi chạy lệnh mới cấp, hai là kiểm tra lại toàn bộ hash từ `PREREG.lock`, `results/lock.json` và biên bản `gate_report.json` bắt buộc phải có `decision == "ACCEPT"` cùng `exit_code == 0`, và ba là bước kiểm tra `smoke 3/3` và snapshot hash trước khi ghi nguyên tử vào `versions/ACTIVE`.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - Về held-out: CHƯA ĐO (giảng viên đo sau khi bài đã được `freeze` ở `results/FREEZE.json`).
   - Về sử dụng công cụ AI: trong quá trình làm bài, mình có dùng trợ lý AI lập trình hỗ trợ rà soát điều kiện biên cho 5 mô-đun trong `starter/` (`analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`), chạy kiểm tra thử nghiệm S1/S2/S6 và biên tập diễn đạt cho báo cáo. Toàn bộ quy trình chạy từng mốc `CP0` đến `CP6`, khóa `PREREG` và `v1`, diễn tập rollback, kiểm tra `report-tables`, `submit-check` và `evaluate.py` đều đã được mình tự chạy kiểm chứng trực tiếp trên workspace bằng `LLM_MODE=mock`.
