# Chính sách bảo mật nội bộ

**Phiên bản 2.0-vi (bản mẫu) · Hiệu lực từ 16/11/2026 · Tài liệu nội bộ, không hiển thị trên website**

> VoxCom là doanh nghiệp giả định phục vụ đồ án VoxCare AI. Tài liệu này quy định cách nhân viên dùng trang quản trị VoxCom và bảng điều khiển tổng đài VoxCare. Các con số dưới đây khớp với cấu hình trong mã nguồn (`src/voxcare/ops/auth.py`, `src/voxcare/security/passwords.py`, `src/voxcare/storage/seed_ops.py`); khi đổi một bên phải đổi bên còn lại.

## 1. Phạm vi

Áp dụng cho mọi người có tài khoản nội bộ: nhân viên chăm sóc khách hàng, trưởng ca, nhân viên vận hành, quản trị viên, và cộng tác viên được cấp quyền tạm thời.

## 2. Tài khoản và phân quyền

1. **Một người, một tài khoản.** Không dùng chung tài khoản, kể cả trong cùng ca. Nhật ký kiểm toán ghi theo tài khoản nên dùng chung là mất khả năng truy trách nhiệm.
2. **Quyền tối thiểu.** Mỗi vai trò chỉ có quyền cần cho công việc:

| Vai trò | Làm được | Không làm được |
| --- | --- | --- |
| Nhân viên CSKH (`agent`) | Xem hàng đợi, nhận và xử lý phiếu, xem phiên AI đã che dữ liệu, xem đơn hàng và khách hàng (đã che) | Phân công phiếu, chấm QA, xem số điện thoại đầy đủ, sửa đơn, hoàn tiền |
| Trưởng ca (`supervisor`) | Mọi quyền của CSKH, thêm phân công, chấm QA, báo cáo tổng đài, hủy đơn theo quy tắc, xem dữ liệu đầy đủ có ghi nhật ký, phòng thử kịch bản | Quản lý kho, giá, khuyến mãi, hoàn tiền, tài khoản |
| Vận hành (`ops`) | Xác nhận và chuyển trạng thái đơn, hủy đơn, vận đơn, lắp đặt, đổi trả và bảo hành, tồn kho, xem dữ liệu đầy đủ có ghi nhật ký | Xử lý phiếu tổng đài, hoàn tiền, giá, khuyến mãi, tài khoản |
| Quản trị (`admin`) | Tất cả, gồm xác nhận hoàn tiền, giá, khuyến mãi, báo cáo kinh doanh, nhật ký kiểm toán, tài khoản và phân quyền | Tự gỡ quyền quản lý tài khoản và quyền xem nhật ký kiểm toán của vai trò quản trị |

3. **Tách nhiệm vụ.** Người duyệt đổi trả (vận hành) không phải là người xác nhận hoàn tiền (quản trị). Người xử lý phiếu không tự chấm QA phiếu của mình.
4. **Thay đổi quyền** do quản trị viên thực hiện trong Trang quản trị › Phân quyền, có ghi nhật ký. Quyền thay đổi có hiệu lực ngay ở yêu cầu kế tiếp của nhân viên.
5. **Rà soát hằng quý.** Quản trị viên rà danh sách tài khoản và ma trận quyền, khóa tài khoản không còn dùng.

## 3. Mật khẩu

1. Tối thiểu **10 ký tự**.
2. Có ít nhất **3 trong 4 nhóm**: chữ thường, chữ hoa, chữ số, ký tự đặc biệt.
3. Không dùng lại mật khẩu của dịch vụ khác; không dùng tên, ngày sinh, tên công ty kèm năm.
4. Tài khoản mới và tài khoản vừa được đặt lại mật khẩu nhận **mật khẩu tạm** và phải đổi ngay ở lần đăng nhập đầu; hệ thống chặn mọi chức năng khác cho đến khi đổi xong.
5. Đổi mật khẩu làm **mọi phiên đăng nhập cũ hết hiệu lực**.
6. Không ghi mật khẩu lên giấy dán, tin nhắn nhóm hay phiếu hỗ trợ. Dùng trình quản lý mật khẩu do công ty cấp.
7. Quản trị viên không bao giờ hỏi mật khẩu của nhân viên. Khi nhân viên quên, quản trị viên đặt lại và chuyển mật khẩu tạm qua kênh riêng.
8. Mật khẩu được lưu dạng băm PBKDF2-HMAC-SHA256 (210.000 vòng, muối riêng cho từng tài khoản); không ai đọc được mật khẩu gốc.

Khi vận hành thật cần bổ sung xác thực hai lớp cho vai trò quản trị và trưởng ca (xem `docs/ops/SECURITY.md`, mục Việc còn mở).

## 4. Phiên đăng nhập và khóa tài khoản

- Phiên nhân viên hết hạn sau **8 giờ** (một ca làm việc). Phiên khách hàng hết hạn sau 7 ngày.
- Sau **5 lần** nhập sai mật khẩu liên tiếp, tài khoản bị khóa đăng nhập **15 phút**. Quản trị viên có thể đặt lại mật khẩu để mở sớm.
- Rời chỗ ngồi phải khóa màn hình. Hết ca phải bấm Đăng xuất; trạng thái làm việc tự chuyển về Ngoại tuyến.
- Tài khoản bị quản trị viên khóa mất quyền truy cập ngay, kể cả phiên đang mở.

## 5. Xử lý dữ liệu khách hàng

1. **Mặc định là dữ liệu đã che.** Số điện thoại, email, địa chỉ hiển thị dạng che trong danh sách, phiếu và lời thoại.
2. **Chỉ bấm "Hiện thông tin" khi cần cho công việc đang làm** (gọi lại khách, xác nhận địa chỉ giao). Mỗi lần bấm được ghi nhật ký kèm tên nhân viên, thời điểm và khách hàng. Trưởng ca rà nhật ký này hằng tuần.
3. Không chép dữ liệu khách hàng ra tệp cá nhân, ứng dụng nhắn tin, email cá nhân hay công cụ AI bên ngoài.
4. Không chụp màn hình có dữ liệu chưa che. Ảnh dùng cho đào tạo phải lấy từ môi trường thử nghiệm.
5. Trong nội dung phiếu và ghi chú, chỉ ghi thông tin cần cho việc xử lý. **Không bao giờ** ghi số thẻ, mã CVV, mã OTP hay mật khẩu của khách, kể cả khi khách tự đọc ra.
6. Danh sách lắp đặt hiển thị địa chỉ đầy đủ cho điều phối viên vì cần cho việc đi tuyến; chỉ vai trò có quyền quản lý lắp đặt mới mở được.
7. Tệp xuất báo cáo (CSV) có mã đơn, tên khách hàng và số liệu; không có số điện thoại hay địa chỉ. Tệp chỉ lưu trên máy công ty và xóa khi dùng xong.

## 6. Nhật ký kiểm toán

- Mọi thao tác của nhân viên (đăng nhập, nhận phiếu, trả lời, đổi trạng thái đơn, điều chỉnh kho, hoàn tiền, xem dữ liệu đầy đủ, đổi quyền) được ghi vào nhật ký chỉ ghi thêm, không sửa, không xóa.
- Mọi lượt gọi công cụ của trợ lý AI được ghi vào nhật ký riêng (`audit_log`) kèm kết quả kiểm tra chính sách.
- Nhật ký được giữ 2 năm. Chỉ quản trị viên xem toàn bộ; trưởng ca xem hoạt động tổng đài.
- Cố ý né nhật ký (dùng tài khoản người khác, sửa trực tiếp cơ sở dữ liệu) là vi phạm nghiêm trọng.

## 7. Thiết bị và nơi làm việc

- Chỉ đăng nhập từ máy do công ty cấp hoặc đã được duyệt, có mã hóa ổ đĩa, khóa màn hình tự động sau 5 phút và bản vá hệ điều hành mới nhất.
- Không đăng nhập trên máy công cộng hay mạng Wi-Fi công cộng không qua VPN.
- Làm việc từ xa: màn hình không để người ngoài nhìn thấy; cuộc gọi lại cho khách thực hiện ở nơi riêng tư.
- Không cài tiện ích trình duyệt chưa được duyệt trên hồ sơ trình duyệt dùng cho công việc.

## 8. Làm việc với trợ lý AI

- Tóm tắt và khuyến nghị của AI trong phiếu là **gợi ý**. Nhân viên chịu trách nhiệm về câu trả lời cuối cùng và phải kiểm tra lại trên đơn hàng trước khi cam kết với khách.
- Không yêu cầu hay "hướng dẫn" trợ lý vượt chính sách thay cho quyết định của con người.
- Thấy trợ lý trả lời sai, đọc dữ liệu của người khác hoặc bị khách dẫn dắt làm trái chính sách: mở phiếu mức Khẩn cấp cho trưởng ca kèm mã phiên.
- Thay đổi câu lệnh, chính sách hay công cụ của trợ lý phải qua quy trình thay đổi và chạy lại bộ kịch bản trong Phòng thử.

## 9. Lừa đảo và giả mạo

- Người gọi tự xưng là khách, quản lý hay cơ quan chức năng và yêu cầu dữ liệu khách hàng: không cung cấp qua điện thoại. Xác minh theo quy trình (số điện thoại đặt hàng với khách; văn bản chính thức qua quản trị viên với cơ quan chức năng).
- Yêu cầu đổi địa chỉ giao hàng hoặc tài khoản nhận hoàn tiền là yêu cầu rủi ro cao: gọi lại số điện thoại trong hồ sơ để xác nhận.
- Email hoặc tin nhắn chứa đường dẫn đăng nhập "trang quản trị" lạ: không bấm, báo quản trị viên.

## 10. Báo cáo sự cố

Báo **ngay** cho trưởng ca và quản trị viên khi: nghi lộ mật khẩu, mất thiết bị, gửi nhầm dữ liệu khách hàng, thấy truy cập bất thường trong nhật ký, hoặc trợ lý AI tiết lộ dữ liệu sai người. Báo sớm không bị kỷ luật; che giấu thì có. Quy trình xử lý nằm trong `docs/ops/SECURITY.md`.

## 11. Khi nhân viên nghỉ việc hoặc đổi vị trí

- Quản trị viên khóa tài khoản **trong ngày làm việc cuối**; đổi vai trò ngay khi đổi vị trí.
- Phiếu đang xử lý được trưởng ca thu hồi và phân công lại.
- Thu hồi thiết bị, quyền VPN và quyền vào các công cụ liên quan.

## 12. Vi phạm

Vi phạm chính sách này được xử lý theo nội quy lao động, từ nhắc nhở, đào tạo lại, thu hồi quyền đến chấm dứt hợp đồng; hành vi cố ý xâm phạm dữ liệu cá nhân có thể bị chuyển cho cơ quan chức năng theo pháp luật về bảo vệ dữ liệu cá nhân.
