# Chính sách nhà cung cấp và bên thứ ba

**Phiên bản 2.0-vi (bản mẫu) · Hiệu lực từ 16/11/2026 · Tài liệu nội bộ, không hiển thị trên website**

> VoxCom là doanh nghiệp giả định phục vụ đồ án VoxCare AI. Tài liệu này mô tả điều kiện VoxCom đặt ra cho các bên nhận dữ liệu hoặc tham gia vận hành. Bản trình diễn dùng tài khoản thử nghiệm của các nhà cung cấp AI; cổng thanh toán, hãng vận chuyển, SMS và email đều là mô phỏng.

## 1. Danh mục bên thứ ba

| Nhóm | Vai trò trong hệ thống | Dữ liệu nhận | Trạng thái trong bản trình diễn |
| --- | --- | --- | --- |
| Nhận dạng giọng nói (ASR) | Chuyển âm thanh cuộc gọi thành văn bản | Âm thanh cuộc gọi | Deepgram, hoặc Vosk chạy tại chỗ |
| Mô hình ngôn ngữ (LLM) | Hiểu yêu cầu, chọn công cụ, soạn câu trả lời | Lời thoại và kết quả công cụ **đã che** tên, số điện thoại, địa chỉ | OpenAI hoặc Anthropic; bộ lập kế hoạch từ khóa chạy tại chỗ khi không có khóa |
| Tổng hợp giọng nói (TTS) | Đọc câu trả lời | Văn bản câu trả lời | ElevenLabs, hoặc Piper chạy tại chỗ |
| Bộ phán đoán lượt lời | Xác định khách đã nói xong chưa | Văn bản lượt lời | Tùy chọn, mặc định tắt |
| Cổng thanh toán | Thu tiền, hoàn tiền | Mã giao dịch, số tiền | Mô phỏng |
| Hãng vận chuyển | Giao hàng, hành trình | Tên, số điện thoại, địa chỉ người nhận | Mô phỏng (nhân viên nhập hành trình) |
| Trung tâm bảo hành của hãng | Kiểm tra, sửa chữa | Tên, số điện thoại, địa chỉ, sản phẩm, số serial | Mô phỏng |
| SMS / email | Gửi OTP, thông báo đơn hàng | Số điện thoại, email, nội dung thông báo | Chưa kết nối (OTP hiển thị trên trang khi ở chế độ demo) |
| Hạ tầng lưu trữ | Máy chủ, cơ sở dữ liệu, sao lưu | Toàn bộ dữ liệu, đã mã hóa khi lưu | Tự triển khai bằng Docker Compose |

## 2. Điều kiện trước khi ký

Một nhà cung cấp chỉ được dùng cho dữ liệu thật khi đủ các điều kiện sau:

1. **Hợp đồng xử lý dữ liệu** nêu rõ mục đích, loại dữ liệu, thời gian lưu, biện pháp bảo mật và nghĩa vụ thông báo sự cố trong 24 giờ.
2. **Không dùng dữ liệu khách hàng để huấn luyện** mô hình hay cải thiện sản phẩm chung. Với nhà cung cấp AI, điều khoản này phải được bật ở cấp tài khoản và ghi trong hợp đồng.
3. **Thời gian lưu** phía nhà cung cấp ngắn nhất có thể; ưu tiên chế độ không lưu.
4. **Vị trí xử lý** được công bố. Chuyển dữ liệu ra nước ngoài phải có hồ sơ đánh giá tác động theo quy định về bảo vệ dữ liệu cá nhân.
5. **Chứng nhận an ninh** còn hiệu lực (ISO/IEC 27001 hoặc SOC 2 loại II) hoặc bảng trả lời đánh giá an ninh được quản trị viên chấp nhận.
6. **Cam kết dịch vụ** (độ sẵn sàng, độ trễ) phù hợp với mục tiêu của tổng đài.
7. **Lối ra.** Xuất được dữ liệu và xóa có xác nhận khi chấm dứt hợp đồng.

## 3. Nguyên tắc tối thiểu dữ liệu

- Chỉ gửi dữ liệu cần cho đúng chức năng. Cổng thanh toán không nhận lời thoại; hãng vận chuyển không nhận lịch sử hỗ trợ; nhà cung cấp mô hình ngôn ngữ không nhận số điện thoại hay địa chỉ chưa che.
- Việc che dữ liệu diễn ra **trong hệ thống của VoxCom**, trước khi dữ liệu rời đi, không phụ thuộc cam kết của nhà cung cấp.
- Khóa truy cập (API key) lưu ở biến môi trường của máy chủ, không nằm trong mã nguồn, không gửi về trình duyệt, mỗi môi trường một khóa riêng, xoay vòng ít nhất 90 ngày một lần và ngay khi nghi lộ.

## 4. Dự phòng và tính liên tục

| Thành phần | Khi nhà cung cấp gặp sự cố |
| --- | --- |
| Mô hình ngôn ngữ chính | Tự chuyển sang nhà cung cấp dự phòng sau hai lỗi liên tiếp; nếu cả hai lỗi, trợ lý xin lỗi và tạo phiếu chuyển nhân viên |
| Nhận dạng / tổng hợp giọng nói | Trang gọi báo lỗi rõ ràng, khách được hướng sang mục Hỗ trợ trên web và hotline |
| Bộ phán đoán lượt lời | Quay về chế độ cơ bản (kết thúc lượt theo khoảng lặng) |
| Cổng thanh toán | Đơn giữ trạng thái Chưa thanh toán; khách thanh toán lại hoặc chọn COD nếu đủ điều kiện |
| Hãng vận chuyển | Vận hành chuyển đơn sang hãng khác trong danh sách |

Tổng đài con người và mục Hỗ trợ trên web không phụ thuộc bất kỳ nhà cung cấp AI nào.

## 5. Đánh giá định kỳ

- **Hằng tháng:** độ sẵn sàng, độ trễ, tỷ lệ lỗi, chi phí theo từng nhà cung cấp (xem `docs/ops/MONITORING.md`).
- **Hằng năm:** gia hạn chứng nhận, rà lại điều khoản không huấn luyện, thử xuất và xóa dữ liệu.
- **Khi đổi mô hình hoặc phiên bản:** chạy lại bộ kịch bản kiểm thử và bộ đánh giá lượt lời trước khi áp dụng; ghi kết quả vào biên bản thay đổi.

## 6. Chấm dứt

Khi ngừng dùng một nhà cung cấp: thu hồi khóa, yêu cầu xóa dữ liệu kèm xác nhận bằng văn bản, cập nhật bảng ở mục 1 và mục Chia sẻ dữ liệu trong chính sách bảo vệ dữ liệu cá nhân công bố cho khách hàng.

## 7. Đối tác giao hàng và lắp đặt

- Tài xế và kỹ thuật viên chỉ nhận thông tin của đơn mình phụ trách và không lưu lại sau khi hoàn tất.
- Không thu thêm khoản nào ngoài số tiền trên phiếu giao hàng và báo giá vật tư đã được khách đồng ý.
- Khiếu nại về thái độ, thu phí sai, làm hỏng tài sản được ghi vào phiếu hỗ trợ và tính vào đánh giá đối tác hằng quý; ba khiếu nại có căn cứ trong một quý dẫn đến rà soát hợp đồng.
