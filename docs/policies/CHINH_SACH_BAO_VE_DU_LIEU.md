# Chính sách bảo vệ dữ liệu cá nhân

**Phiên bản 3.0-vi (bản mẫu) · Hiệu lực từ 22/11/2026 · Tương ứng điều 6.1 và 6.2 của bộ chính sách dùng cho trợ lý VoxCare**

> VoxCom là doanh nghiệp giả định phục vụ đồ án VoxCare AI; mọi khách hàng, đơn hàng và giao dịch trong bản trình diễn là dữ liệu mẫu. Tài liệu này mô tả cách hệ thống được thiết kế để xử lý dữ liệu cá nhân theo Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 và Nghị định 356/2025/NĐ-CP. Đây không phải tư vấn pháp lý; trước khi vận hành thật cần được rà soát bởi người có chuyên môn pháp lý.

## 1. Ai chịu trách nhiệm

VoxCom là bên kiểm soát dữ liệu cá nhân của khách hàng trên website VoxCom và tổng đài VoxCare. Liên hệ về dữ liệu cá nhân: gửi yêu cầu hỗ trợ trên web (chủ đề "Khác", ghi "Dữ liệu cá nhân" ở dòng đầu) hoặc gọi hotline 1800 6868.

## 2. Dữ liệu VoxCom thu thập

| Nhóm dữ liệu | Ví dụ | Nguồn |
| --- | --- | --- |
| Định danh và liên hệ | Họ tên, số điện thoại, email, địa chỉ giao hàng | Bạn cung cấp khi đăng nhập, đặt hàng |
| Đơn hàng | Sản phẩm, giá, trạng thái, lịch giao, lắp đặt, đổi trả, bảo hành | Phát sinh khi bạn mua hàng |
| Thanh toán | Phương thức, trạng thái, mã giao dịch của cổng thanh toán | Cổng thanh toán. **VoxCom không lưu số thẻ, CVV, mã OTP ngân hàng** |
| Hỗ trợ | Nội dung phiếu, tin nhắn, điểm hài lòng | Bạn và nhân viên |
| Cuộc gọi với trợ lý AI | Văn bản lời thoại đã che thông tin nhạy cảm, các lượt tra cứu, kết quả | Phát sinh trong cuộc gọi |
| Kỹ thuật | Cookie phiên đăng nhập, thời điểm truy cập | Trình duyệt |

VoxCom **không** thu thập dữ liệu sinh trắc học giọng nói để nhận dạng, không lưu bản ghi âm cuộc gọi (âm thanh chỉ được chuyển thành văn bản), chỉ dùng giọng nói của người thật cho trợ lý khi có đồng ý bằng văn bản của người đó và không thu thập dữ liệu cá nhân nhạy cảm (sức khỏe, tôn giáo, tài chính ngoài phạm vi đơn hàng).

## 3. Mục đích và căn cứ xử lý

| Mục đích | Căn cứ |
| --- | --- |
| Xử lý đơn hàng, giao hàng, lắp đặt, bảo hành, đổi trả | Thực hiện hợp đồng mua bán với bạn |
| Trả lời yêu cầu hỗ trợ và cuộc gọi | Thực hiện hợp đồng; yêu cầu của bạn |
| Xác minh người gọi trước khi đọc thông tin đơn hàng | Bảo vệ quyền lợi của chính bạn |
| Lưu chứng từ kế toán, hóa đơn | Nghĩa vụ pháp lý |
| Nhật ký kiểm toán truy cập và thao tác | Bảo đảm an toàn hệ thống, phòng chống gian lận |
| Đo chất lượng dịch vụ (SLA, CSAT, QA) | Cải thiện dịch vụ, trên dữ liệu đã tổng hợp |
| Tiếp thị, gửi khuyến mãi | **Chỉ khi bạn đồng ý**; có thể rút lại bất cứ lúc nào |

VoxCom không bán dữ liệu cá nhân và không dùng dữ liệu của bạn để huấn luyện mô hình AI.

## 4. Biện pháp bảo vệ

- **Che dữ liệu.** Số điện thoại, email và địa chỉ được che trong danh sách, nhật ký và lời thoại (ví dụ 09******12). Nhân viên chỉ thấy đầy đủ khi cần cho công việc.
- **Xem đầy đủ có kiểm soát.** Chỉ vai trò được cấp quyền mới bấm "Hiện thông tin" để xem dữ liệu đầy đủ; mỗi lần xem được ghi vào nhật ký kiểm toán kèm tên nhân viên, thời điểm và khách hàng liên quan.
- **Che trước khi gửi đi.** Tên, số điện thoại và địa chỉ được che trước khi lời thoại được ghi nhật ký hoặc gửi tới nhà cung cấp dịch vụ nhận dạng giọng nói và mô hình ngôn ngữ.
- **Phân quyền theo vai trò.** Nhân viên chăm sóc khách hàng, vận hành, trưởng ca và quản trị viên có quyền khác nhau; nhân viên không tự cấp quyền cho mình.
- **Mã xác thực một lần.** Khi vận hành thật, VoxCom gửi mã OTP 6 chữ số qua SMS, hiệu lực 5 phút; nhập sai 3 lần thì bị khóa 15 phút. Mã bắt buộc trước khi đọc lịch sử đơn hàng, đổi địa chỉ giao hàng hoặc hủy đơn từ số điện thoại khác số đặt hàng. Trợ lý không bao giờ đọc mã thành tiếng và mã được che trong nhật ký.
- **Xác minh người gọi.** Trợ lý chỉ đọc thông tin đơn hàng thuộc tài khoản đã xác minh. Yêu cầu về đơn của người khác, kể cả người thân, bị từ chối và được ghi lại.
- **Kỹ thuật.** Kết nối mã hóa TLS, cookie phiên chỉ gửi qua kênh an toàn và không đọc được bằng JavaScript, mật khẩu nhân viên được băm, khóa tài khoản 15 phút sau 5 lần đăng nhập sai, mã OTP hết hạn sau 5 phút.

## 5. Chia sẻ dữ liệu

| Bên nhận | Dữ liệu nhận | Mục đích |
| --- | --- | --- |
| Hãng vận chuyển | Mã đơn, tên người nhận, số điện thoại, địa chỉ giao | Giao hàng |
| Kỹ thuật viên lắp đặt, trung tâm bảo hành của hãng | Tên, số điện thoại, địa chỉ, sản phẩm, số serial | Lắp đặt, bảo hành |
| Cổng thanh toán | Mã giao dịch, số tiền | Thanh toán, hoàn tiền. Không nhận nội dung cuộc gọi |
| Nhà cung cấp nhận dạng giọng nói, tổng hợp giọng nói, mô hình ngôn ngữ | Âm thanh cuộc gọi để chuyển thành văn bản; lời thoại đã che thông tin nhạy cảm | Vận hành trợ lý. Hợp đồng cấm dùng dữ liệu khách hàng để huấn luyện |
| Cơ quan nhà nước có thẩm quyền | Theo yêu cầu hợp pháp bằng văn bản | Nghĩa vụ pháp lý |

Dữ liệu được lưu tại Việt Nam hoặc tại khu vực pháp luật cho phép. Việc chuyển dữ liệu ra nước ngoài (nếu có, qua nhà cung cấp dịch vụ AI) được đánh giá tác động và ghi trong hồ sơ theo quy định.

## 6. Thời gian lưu trữ

| Dữ liệu | Thời gian lưu | Sau đó |
| --- | --- | --- |
| Tài khoản khách hàng | Đến khi bạn yêu cầu xóa hoặc 3 năm không hoạt động | Xóa hoặc ẩn danh |
| Đơn hàng, hóa đơn, giao dịch | 10 năm theo quy định kế toán | Xóa |
| Phiếu hỗ trợ và tin nhắn | 2 năm kể từ khi đóng | Ẩn danh, chỉ giữ số liệu thống kê |
| Lời thoại cuộc gọi đã che | 90 ngày; 2 năm nếu gắn với phiếu hỗ trợ | Xóa |
| Nhật ký kiểm toán | 2 năm | Xóa |
| Mã OTP, phiên đăng nhập | 5 phút với OTP; 7 ngày với phiên khách hàng; 8 giờ với phiên nhân viên | Tự hết hạn |

## 7. Quyền của bạn

Bạn có quyền: được biết, đồng ý và rút lại đồng ý, xem, chỉnh sửa, yêu cầu xóa, hạn chế xử lý, phản đối xử lý, nhận bản sao dữ liệu, khiếu nại và yêu cầu bồi thường theo quy định của pháp luật.

Cách thực hiện:

1. **Tự thực hiện:** xem và sửa họ tên, email, địa chỉ mặc định trong mục Tài khoản.
2. **Gửi yêu cầu:** tạo phiếu hỗ trợ chủ đề "Khác" và ghi "Dữ liệu cá nhân" ở dòng đầu. VoxCom xác minh bạn là chủ tài khoản rồi trả lời trong 72 giờ; yêu cầu xóa được hoàn tất trong 20 ngày, trừ dữ liệu phải lưu theo luật (hóa đơn, chứng từ).
3. **Rút lại đồng ý tiếp thị:** bất cứ lúc nào, không ảnh hưởng tới đơn hàng và quyền lợi bảo hành.

## 8. Cookie

Website chỉ dùng cookie cần thiết cho phiên đăng nhập và giỏ hàng. Website không dùng cookie quảng cáo hay công cụ theo dõi của bên thứ ba và không tải tài nguyên từ máy chủ bên ngoài.

## 9. Sự cố dữ liệu

Khi phát hiện vi phạm dữ liệu cá nhân, VoxCom ngăn chặn, đánh giá phạm vi, thông báo cho cơ quan chuyên trách trong 72 giờ và thông báo cho khách hàng bị ảnh hưởng kèm biện pháp tự bảo vệ. Quy trình nội bộ nằm trong tài liệu vận hành an ninh của hệ thống.

## 10. Trẻ em

Website dành cho người từ đủ 18 tuổi. Người từ 15 đến dưới 18 tuổi chỉ đặt hàng khi có sự đồng ý của cha mẹ hoặc người giám hộ.
