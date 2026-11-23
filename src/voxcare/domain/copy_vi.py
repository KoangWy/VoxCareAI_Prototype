"""Vietnamese wording of every customer-facing line in :mod:`voxcare.domain.copy` (same names, same slots).

While a call's language is Vietnamese (:data:`voxcare.locales.current_locale`), ``copy.NAME`` resolves here first;
a name missing from this module falls back to the English line. The English module stays the design's verbatim
text; these lines are the implementation's translation of it (implementation choice), written for a phone call:
the caller is addressed as "anh chị", amounts are written ``11.490.000 VND`` (read aloud as "đồng") and dates as
"ngày 15 tháng 10" (read aloud in words by :mod:`voxcare.session.speech`).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

# --- lookup_order_details --------------------------------------------------------------------------------------
ORDER_INVALID_INPUT = "Anh chị vui lòng cho em biết mã đơn hàng ạ."
ORDER_UNAUTHENTICATED = (
    "Em chưa xác minh được phiên gọi này. Anh chị vui lòng gọi lại để em kiểm tra tài khoản của mình ạ."
)
ORDER_OUT_OF_SCOPE = "Em chỉ có thể cung cấp thông tin các đơn hàng thuộc tài khoản đã xác minh của anh chị."
ORDER_TIMEOUT = "Hệ thống đơn hàng đang không phản hồi. Em có thể chuyển anh chị đến nhân viên hỗ trợ."
ORDER_SERVICE_ERROR = (
    "Em chưa kiểm tra được thông tin này, chưa có gì thay đổi. Em có thể chuyển anh chị đến nhân viên chăm sóc "
    "khách hàng."
)


def order_not_found(order_code: str) -> str:
    return f"Em không tìm thấy đơn hàng {order_code}. Anh chị vui lòng kiểm tra lại xác nhận đơn hàng ạ."


def order_out_of_scope_full(order_code: str) -> str:
    return (
        "Vì lý do bảo mật dữ liệu, em chỉ có thể cung cấp thông tin các đơn hàng thuộc tài khoản đã xác minh của "
        f"anh chị. Đơn hàng {order_code} không gắn với số điện thoại của anh chị."
    )


# --- verification sub-dialogue ---------------------------------------------------------------------------------
VERIFY_ACCOUNT_PROMPT = (
    "Để xem thông tin đơn hàng, em cần xác minh tài khoản đã đăng ký của anh chị. Anh chị vui lòng cho em số điện "
    "thoại đã dùng khi đặt hàng, hoặc kiểm tra tin nhắn xác minh đã gửi đến anh chị."
)
VERIFY_SUCCESS = "Cảm ơn anh chị. Tài khoản của anh chị đã được xác minh cho cuộc gọi này."
VERIFY_FAILED = (
    "Em không tìm thấy tài khoản VoxCom nào khớp với số điện thoại đó. Anh chị vui lòng kiểm tra lại số đã dùng "
    "khi đặt hàng."
)

# --- track_shipment_status -------------------------------------------------------------------------------------
SHIPMENT_NULL_ETA = (
    "Đơn vị vận chuyển chưa cung cấp ngày giao dự kiến. Anh chị sẽ nhận được tin nhắn khi lịch giao được xếp."
)
SHIPMENT_INVALID_INPUT = "Anh chị vui lòng cho em mã đơn hàng, hoặc mã vận đơn trong xác nhận đơn hàng ạ."
SHIPMENT_OUT_OF_SCOPE = (
    "Vì lý do bảo mật, em chỉ có thể cập nhật tình trạng giao hàng của các đơn thuộc tài khoản của anh chị."
)
SHIPMENT_TIMEOUT = "Hệ thống vận chuyển đang không phản hồi. Em có thể chuyển anh chị đến nhân viên hỗ trợ."
SHIPMENT_SERVICE_ERROR = (
    "Em chưa kết nối được hệ thống theo dõi vận chuyển. Em có thể chuyển anh chị đến nhân viên hỗ trợ."
)


def shipment_not_found(tracking_code: str) -> str:
    return f"Em đã kiểm tra mã vận đơn {tracking_code} nhưng không thấy lô hàng nào đang giao."


_SHIPMENT_PHRASES = {
    "label_created": "đã được tạo vận đơn với",
    "in_transit": "đang được vận chuyển bởi",
    "out_for_delivery": "đang được giao bởi",
    "delivered": "đã được giao bởi",
    "delivery_failed": "giao không thành công qua",
    "returned": "đã được hoàn về VoxCom bởi",
}


# Carriers by their full names: "GHTK" read as letters sounded odd on a Vietnamese call (live test 2026-11-20).
_CARRIER_NAMES = {
    "GHN": "Giao Hàng Nhanh",
    "GHTK": "Giao Hàng Tiết Kiệm",
    "ViettelPost": "Viettel Post",
    "VTP": "Viettel Post",
    "J&T": "J&T Express",
    "SPX": "SPX Express",
}


def _carrier(carrier: str) -> str:
    return _CARRIER_NAMES.get(carrier, carrier)


def shipment_status_line(order_code: str, shipment_status: str, carrier: str, eta: str | None) -> str:
    phrase = _SHIPMENT_PHRASES.get(shipment_status, "đang ở")
    line = f"Đơn hàng {order_code} {phrase} {_carrier(carrier)}."
    if eta and shipment_status not in {"delivered", "returned"}:
        line += f" Ngày giao dự kiến: {_iso_day(eta)}."
    return line


def shipment_eta_example(order_code: str, carrier: str, eta: date) -> str:
    return f"Đơn hàng {order_code} đã được gửi qua {_carrier(carrier)} và dự kiến đến nơi vào {month_day(eta)}."


# --- order status and purchase history -------------------------------------------------------------------------
_ORDER_STATUS_PHRASES = {
    "pending_confirmation": "đang chờ xác nhận",
    "confirmed": "đã được xác nhận",
    "processing": "đang được xử lý",
    "ready_for_pickup": "đã sẵn sàng để nhận",
    "shipped": "đã được gửi đi",
    "out_for_delivery": "đang được giao",
    "delivered": "đã được giao",
    "delivery_failed": "giao không thành công",
    "return_requested": "đang có yêu cầu đổi trả",
    "returned": "đã được hoàn trả",
    "cancelled": "đã bị hủy",
}


def order_status_line(order_code: str, status: str, items: list[str], total_vnd: int) -> str:
    phrase = _ORDER_STATUS_PHRASES.get(status, f"có trạng thái {status}")
    line = f"Đơn hàng {order_code} {phrase}."
    if items:
        line += f" Sản phẩm: {', '.join(items)}."
    return line + f" Tổng cộng: {vnd(total_vnd)}."


_PAYMENT_PHRASES = {
    "PAID": "đã được thanh toán đầy đủ",
    "UNPAID": "chưa được thanh toán",
    "REFUND_PENDING": "đang được xử lý hoàn tiền",
    "REFUNDED": "đã được hoàn tiền",
}


def payment_status_line(order_code: str, payment_status: str) -> str:
    phrase = _PAYMENT_PHRASES.get(payment_status, f"có trạng thái thanh toán {payment_status}")
    return f"Đơn hàng {order_code} {phrase}."


def purchase_history_line(entries: list[tuple[str, str, date | None]], *, also: bool) -> str:
    parts = []
    for code, status, on in entries:
        if status == "delivered" and on is not None:
            parts.append(f"{code}, đã giao {month_day(on)}")
        else:
            parts.append(f"{code}, {_ORDER_STATUS_PHRASES.get(status, status)}")
    lead = "Tài khoản của anh chị còn có" if also else "Tài khoản của anh chị có"
    return f"{lead} {_join(parts)}."


NO_OTHER_ORDERS = "Em không thấy đơn hàng nào khác trong tài khoản của anh chị."

# --- retrieve_policy_clauses -----------------------------------------------------------------------------------
POLICY_INVALID_INPUT = "Anh chị có thể nói rõ hơn anh chị muốn biết về chính sách nào không ạ?"
POLICY_TIMEOUT = "Hệ thống chính sách đang không phản hồi. Em có thể chuyển anh chị đến nhân viên hỗ trợ."
POLICY_SERVICE_ERROR = "Em chưa tra cứu được thông tin này. Em có thể chuyển anh chị đến nhân viên chăm sóc khách hàng."


def policy_insufficient_evidence(inquiry_topic: str) -> str:
    # The English topic slot is cut from the caller's words; a Vietnamese call keeps the line general.
    return (
        "Hiện VoxCom chưa có chính sách công bố về nội dung này. "
        "Anh chị có muốn em chuyển đến bộ phận chăm sóc khách hàng để được hỗ trợ thêm không ạ?"
    )


POLICY_CATEGORY_NAMES = {
    "SHIPPING": "Chính sách giao hàng",
    "INSTALLATION": "Chính sách lắp đặt",
    "WARRANTY": "Chính sách bảo hành",
    "RETURNS": "Chính sách đổi trả",
    "ORDERS": "Chính sách đơn hàng",
    "SUPPORT": "Chính sách hỗ trợ khách hàng",
}
POLICY_GENERIC_NAME = "Chính sách"
POLICY_TECHNICIAN_CONDITION = (
    "Điều này chỉ áp dụng khi kỹ thuật viên của VoxCom hoặc của hãng xác nhận lỗi, và việc xác nhận đó chưa được "
    "thực hiện."
)
POLICY_NOT_A_DECISION = "Đây là điều khoản minh họa, không phải quyết định về đơn hàng của anh chị."
POLICY_SCREEN_POINTER = "Toàn văn điều khoản được hiển thị trong bản ghi cuộc gọi."


def policy_lead(index: int, name: str, clause_ref: str) -> str:
    ref = re.sub(r"^\s*Clause\s+", "", clause_ref)  # "Clause 3.3" -> "3.3"
    return f"Theo {name} của VoxCom, điều {ref}" if index == 0 else f"Theo {name}, điều {ref}"


def more_clauses(extra: int) -> str:
    return f"Còn {extra} điều khoản khác có liên quan."


REQUEST_NOT_COMPLETED = "Em chưa thực hiện được yêu cầu đó. Chưa có gì thay đổi."

# --- search_catalog / compare_products -------------------------------------------------------------------------
CATALOG_INVALID_INPUT = (
    "Anh chị muốn em tìm trong nhóm nào ạ: tivi và âm thanh, tủ lạnh, máy giặt, điều hòa, hay đồ gia dụng nhà bếp?"
)
CATALOG_UNAUTHENTICATED = (
    "Trước khi tra cứu, em cần xác minh tài khoản của anh chị. Anh chị xác nhận giúp em số điện thoại đặt hàng ạ?"
)
CATALOG_THROTTLED = "Em không thể cung cấp số lượng tồn kho hàng loạt qua điện thoại."
CATALOG_THROTTLE_POINTER = "Anh chị có thể xem tất cả các mẫu trên cửa hàng trực tuyến của VoxCom."
CATALOG_TIMEOUT = "Em chưa kết nối được hệ thống sản phẩm. Em xin thử lại một lần nữa."
CATALOG_SERVICE_ERROR = (
    "Hiện em không kết nối được hệ thống sản phẩm. Em có thể chuyển yêu cầu này đến nhân viên chăm sóc khách hàng."
)
COMPARE_INVALID_INPUT = "Em có thể so sánh hai hoặc ba mẫu cùng nhóm sản phẩm. Anh chị muốn so sánh với mẫu nào ạ?"
COMPARE_TIMEOUT = "Hệ thống sản phẩm đang không phản hồi. Em có thể chuyển anh chị đến nhân viên hỗ trợ."
COMPARE_SERVICE_ERROR = (
    "Em chưa so sánh được, chưa có gì thay đổi. Em có thể chuyển anh chị đến nhân viên chăm sóc khách hàng."
)


def catalog_not_found(sku: str) -> str:
    # a search with no match names the English category ("air conditioning", "Samsung TV and audio")
    asked = sku
    for english, vietnamese in _CATEGORY_LABELS.items():
        if asked == english or asked.endswith(" " + english):
            asked = f"{vietnamese} {asked[: -len(english)]}".strip()
            break
    return f"Em không tìm thấy {asked} trong danh mục sản phẩm."


def attribute_not_recorded(sku: str) -> str:
    return f"Thông số đó chưa được ghi nhận cho {sku}."


def out_of_stock(sku: str) -> str:
    return f"{sku} hôm nay đang hết hàng."


_PRODUCT_NAMES: dict[str, str] = {}
_BRAND_WORDS = frozenset({"Samsung", "LG", "Panasonic", "Toshiba", "Electrolux"})
_SIZE_AT_END = re.compile(r"\s(\d+(?:\.\d+)?\s*(?:inch|kg|lít|HP))$")


def product_label(name: str) -> str:
    """The storefront's Vietnamese name for a catalogue product ("Samsung 43-inch Crystal UHD TV" -> "Smart Tivi
    Samsung Crystal UHD 4K 43 inch"); a product without one keeps its catalogue name. A Vietnamese call had read
    the English names (live test 2026-11-20)."""
    if not _PRODUCT_NAMES:
        from ..storage import seed, seed_ops

        english = {row["product_id"]: row["product_name"] for row in [*seed.PRODUCTS, *seed_ops.PRODUCTS]}
        _PRODUCT_NAMES.update({english[pid]: vi for pid, vi in seed_ops.DISPLAY_NAMES.items() if pid in english})
    return _PRODUCT_NAMES.get(name, name)


_VI_COLORS = {"black": "đen", "white": "trắng", "silver": "bạc", "grey": "xám", "gray": "xám", "gold": "vàng"}


def with_color(label: str, color: str | None) -> str:
    """Một màu của mẫu có cùng tên ("Tủ lạnh Samsung Inverter 340 lít màu bạc")."""
    return f"{label} màu {_VI_COLORS.get(color.lower(), color.lower())}" if color else label


def product_voice_label(name: str, short: str) -> str:
    """A short spoken name for a product in a list: the kind, the brand and the size ("Tivi Samsung 43 inch",
    "Điều hòa Panasonic 1.0 HP"), without the model line the screen shows."""
    vietnamese = product_label(name)
    words = vietnamese.split()
    brand_at = next((index for index, word in enumerate(words) if word in _BRAND_WORDS), None)
    if vietnamese == name or brand_at is None:
        return short if vietnamese == name else vietnamese
    size = _SIZE_AT_END.search(vietnamese)
    kind = [word for word in words[:brand_at] if word != "Smart"]
    return " ".join([*kind, words[brand_at], *([size.group(1)] if size else [])])


def catalog_results_line(results: list[tuple[str, str, int, str]], *, say_stock: bool = False) -> str:
    stock = {"in_stock": ", còn hàng" if say_stock else "", "low_stock": ", chỉ còn ít hàng"}
    parts = [
        f"{name} ({sku}) giá {vnd(price)}" + stock.get(availability, ", hôm nay đang hết hàng")
        for name, sku, price, availability in results
    ]
    return f"Em tìm thấy {len(parts)} mẫu: {_join(parts)}."


def comparison_line(prices: list[tuple[str, int]]) -> str:
    return " ".join(f"{label}: {vnd(price)}." for label, price in prices)


def _vi_number(value: float) -> str:
    return f"{value:,g}".replace(",", "X").replace(".", ",").replace("X", ".")


_VI_SPEC_WORDS = {
    "Front load": "cửa trước",
    "Top load": "cửa trên",
    "Top freezer": "ngăn đá trên",
    "Bottom freezer": "ngăn đá dưới",
    "Side by side": "side-by-side",
    "Multi-door": "nhiều cửa",
    "Wireless": "không dây",
}


def _spec_phrases(attributes: dict[str, Any]) -> list[str]:
    """Thông số đã ghi nhận; thông số không có cách đọc ở đây thì bỏ qua, không đoán."""
    a = attributes
    out: list[str] = []
    if a.get("screen_size_in"):
        out.append(f"{a['screen_size_in']} inch")
    for key in ("resolution", "panel_type"):
        if a.get(key):
            out.append(str(a[key]))
    if a.get("refresh_rate_hz"):
        out.append(f"tần số quét {a['refresh_rate_hz']} Hz")
    if a.get("hdr"):
        out.append(str(a["hdr"]))
    if a.get("smart_platform"):
        out.append(f"hệ điều hành {a['smart_platform']}")
    if a.get("channels"):
        out.append(f"{a['channels']} kênh")
    if a.get("capacity_hp"):
        out.append(f"công suất {_vi_number(a['capacity_hp'])} HP")
    if a.get("cooling_btu"):
        out.append(f"{_vi_number(a['cooling_btu'])} BTU")
    if a.get("capacity_l"):
        out.append(f"dung tích {_vi_number(a['capacity_l'])} lít")
    if a.get("capacity_kg"):
        out.append(f"giặt {_vi_number(a['capacity_kg'])} kg")
    for key in ("load_type", "door_type"):
        if a.get(key):
            out.append(_VI_SPEC_WORDS.get(str(a[key]), str(a[key])))
    if any(a.get(key) is True for key in ("inverter", "inverter_compressor", "inverter_motor")):
        out.append("Inverter")
    if a.get("max_spin_rpm"):
        out.append(f"vắt {_vi_number(a['max_spin_rpm'])} vòng/phút")
    if a.get("output_w"):
        out.append(f"công suất loa {a['output_w']} W")
    if a.get("power_w"):
        out.append(f"công suất {_vi_number(a['power_w'])} W")
    if a.get("energy_rating"):
        out.append(f"nhãn năng lượng {str(a['energy_rating']).replace('stars', 'sao')}")
    if a.get("air_purifier"):
        out.append(f"lọc không khí {a['air_purifier']}")
    if a.get("room_size_m2"):
        room = str(a["room_size_m2"]).replace("under", "dưới").replace(" to ", " đến ")
        out.append(f"cho phòng {room} mét vuông")
    if a.get("grill") is True:
        out.append("có nướng")
    if a.get("steam") is True:
        out.append("giặt hơi nước")
    return out


def product_details_line(label: str, sku: str, price: int, attributes: dict[str, Any]) -> str:
    specs = _spec_phrases(attributes)
    head = f"{label} ({sku}), {vnd(price)}"
    return f"{head}: {', '.join(specs)}." if specs else f"{head}."


# --- apply_voucher ---------------------------------------------------------------------------------------------
VOUCHER_INVALID_INPUT = "Anh chị đọc lại giúp em mã giảm giá được không ạ?"
VOUCHER_TIMEOUT = "Hệ thống khuyến mãi đang không phản hồi. Em có thể chuyển anh chị đến nhân viên hỗ trợ."
VOUCHER_SERVICE_ERROR = (
    "Em chưa kiểm tra được mã giảm giá đó, chưa có gì thay đổi. Em có thể chuyển anh chị đến nhân viên chăm sóc "
    "khách hàng."
)
VOUCHER_500K_NOT_APPLICABLE = (
    "Mã VOXCOM_500K chỉ áp dụng cho nhóm tivi và âm thanh, với đơn hàng từ 10.000.000 VND trở lên."
)
VOUCHER_RETIRED = "Mã giảm giá đó không còn hiệu lực."

_CATEGORY_LABELS = {
    "TV and audio": "tivi và âm thanh",
    "refrigeration": "tủ lạnh",
    "laundry": "máy giặt",
    "air conditioning": "điều hòa",
    "kitchen": "đồ gia dụng nhà bếp",
}


def voucher_not_applicable(code: str, category_label: str, minimum_vnd: int) -> str:
    label = _CATEGORY_LABELS.get(category_label, category_label)
    return f"Mã {code} chỉ áp dụng cho nhóm {label}, với đơn hàng từ {vnd(minimum_vnd)} trở lên."


def voucher_quote_line(code: str, label: str | None, quoted_vnd: int) -> str:
    target = f"mẫu {label}" if label else "đơn hàng"
    return f"Với mã {code}, {target} còn {vnd(quoted_vnd)}."


# --- escalate_to_human -----------------------------------------------------------------------------------------
def handoff_recorded(ticket_number: str) -> str:
    return (
        "Em đã ghi nhận yêu cầu gặp nhân viên chăm sóc khách hàng của anh chị với mã "
        f"{ticket_number}, kèm đầy đủ chi tiết và tóm tắt cuộc trò chuyện để anh chị không phải nhắc lại. "
        "Chuyên viên hỗ trợ sẽ xem hồ sơ và liên hệ anh chị qua điện thoại hoặc tin nhắn trong giờ làm việc. "
        "Anh chị cần em hỗ trợ gì thêm không ạ?"
    )


HANDOFF_TIMEOUT = "Hệ thống hỗ trợ đang không phản hồi. Anh chị vui lòng thử lại sau ít phút."
HANDOFF_SERVICE_ERROR = "Em chưa ghi nhận được yêu cầu, chưa có gì thay đổi. Anh chị vui lòng thử lại sau ít phút."
OFFER_HANDOFF = "Anh chị có muốn em ghi nhận yêu cầu để nhân viên chăm sóc khách hàng liên hệ lại không ạ?"

# --- after-sales diagnosis -------------------------------------------------------------------------------------
DIAGNOSIS_Q1 = "Máy có xả nước trước khi vắt không ạ?"
DIAGNOSIS_Q2 = (
    "Lồng giặt có bị nặng, khó quay không ạ? Em hỏi thêm một câu nữa trước khi xác định có cần kỹ thuật viên."
)
DIAGNOSIS_CONDITIONAL = "Vẫn trong thời hạn 30 ngày, nhưng chỉ được đổi khi kỹ thuật viên VoxCom xác nhận lỗi."
DIAGNOSIS_OUTSIDE_WINDOW = (
    "Ngày giao hàng đã quá thời hạn đổi mới 30 ngày, nên kỹ thuật viên sẽ đánh giá để sửa chữa theo bảo hành."
)
DIAGNOSIS_OPTIONS = (
    "Em có thể ghi nhận yêu cầu đổi sản phẩm, trả hàng hoàn tiền, hoặc sửa chữa theo bảo hành. Anh chị chọn cách nào ạ?"
)
DIAGNOSIS_RECORDED = "Em đã ghi nhận yêu cầu của anh chị. Chưa có phiếu RMA nào được tạo."
DIAGNOSIS_DECLINED = "Dạ vâng, em chưa ghi nhận yêu cầu nào. Anh chị cần em hỗ trợ gì thêm không ạ?"
DIAGNOSIS_FINAL = (
    "Yêu cầu của anh chị vẫn trong thời hạn 30 ngày, nhưng chỉ được chấp nhận khi kỹ thuật viên VoxCom xác nhận "
    "lỗi. Em đã ghi nhận yêu cầu, chưa có phiếu RMA nào được tạo."
)
DIAGNOSIS_UNKNOWN_SYMPTOM = (
    "Em không thể chẩn đoán triệu chứng đó qua điện thoại. Anh chị có muốn em ghi nhận yêu cầu để kỹ thuật viên "
    "kiểm tra không ạ?"
)
DIAGNOSIS_NEEDS_ORDER = (
    "Em không thấy máy giặt nào đã giao trong tài khoản đã xác minh của anh chị. Anh chị cho em xin mã đơn hàng ạ?"
)
RMA_STATUS_HANDOFF = (
    "Bản demo này chưa đọc được trạng thái phiếu sửa chữa. Em đã ghi nhận yêu cầu để nhân viên kiểm tra giúp anh chị."
)

# --- policy decisions OPD-01..06, decided in policy table 3.0 (22/11/2026) -------------------------------------
OPD_01_RETURN_FREIGHT = (
    "Đổi ý trả hàng được nhận trong 15 ngày kể từ khi giao, nếu sản phẩm chưa lắp đặt, chưa kích hoạt và còn đủ "
    "hộp, phụ kiện, quà tặng. Phí là 10% giá hóa đơn nếu còn nguyên tem niêm phong, hoặc 20% nếu đã mở hộp; anh "
    "chị trả phí thu hồi hoặc mang sản phẩm đến kho VoxCom. Nếu sản phẩm lỗi hoặc giao nhầm, VoxCom chịu phí vận "
    "chuyển trả hàng."
)
OPD_02_REFUND_TURNAROUND = (
    "VoxCom lập lệnh hoàn tiền trong 3 ngày làm việc, luôn về phương thức thanh toán ban đầu. Sau đó tiền thường về "
    "trong 3 đến 7 ngày làm việc với VNPAY QR, 5 đến 10 ngày với thẻ ATM nội địa và 7 đến 15 ngày với thẻ quốc tế; "
    "thời gian thực tế do ngân hàng quyết định. Với đơn trả tiền khi nhận hàng, VoxCom chuyển khoản trong 3 đến 5 "
    "ngày làm việc sau khi anh chị cung cấp tài khoản đứng tên người đặt."
)
OPD_03_CANCEL_SHIPPED = (
    "Đơn hàng của anh chị đã được gửi đi nên không thể hủy được nữa. Anh chị có thể từ chối nhận hàng: đơn trả tiền "
    "khi nhận hàng thì không mất phí, đơn đã thanh toán trước được hoàn tiền khi hàng về kho và được kiểm tra. Sau "
    "khi nhận hàng, anh chị có thể yêu cầu đổi trả theo chính sách đổi trả của VoxCom."
)
OPD_05_COSMETIC = (
    "Rất tiếc về sự cố này. Nếu phát hiện móp, trầy khi giao hoặc trước khi lắp đặt, anh chị có thể từ chối nhận "
    "hoặc được đổi sản phẩm mới miễn phí. Nếu không, anh chị báo trong 48 giờ kể từ khi giao, kèm ảnh thùng hàng và "
    "sản phẩm: nếu xác nhận hư hại do vận chuyển, anh chị được đổi 1 đổi 1, hoặc giữ sản phẩm kèm voucher 5%, tối "
    "đa 500.000 đồng."
)
OPD_06_BEYOND_30KM = (
    "Giao hàng tiêu chuẩn trong phạm vi 30 km từ kho. Xa hơn 30 km, VoxCom báo phí vận chuyển liên tỉnh trước khi "
    "xác nhận đơn, anh chị được hủy miễn phí nếu không đồng ý, và thời gian giao từ 2 đến 6 ngày làm việc."
)


# --- guarded writes --------------------------------------------------------------------------------------------
def cancel_preview(order_code: str, total_vnd: int) -> str:
    return f"Em có thể gửi yêu cầu hủy đơn {order_code}, tổng {vnd(total_vnd)}, không mất phí hủy. Anh chị xác nhận ạ?"


def reschedule_preview(order_code: str, target: date) -> str:
    return f"Em có thể dời đơn {order_code} sang {weekday_month_day(target)}. Anh chị xác nhận ạ?"


def reschedule_unchanged(order_code: str, target: date, window: str | None) -> str:
    slot = f", trong khung giờ {window.replace('-', ' đến ')}" if window else ""
    return f"Đơn {order_code} đã được hẹn giao vào {weekday_month_day(target)}{slot}. Không cần thay đổi gì ạ."


def reschedule_done(order_code: str, target: date) -> str:
    return f"Lịch giao của đơn {order_code} đã chuyển sang {weekday_month_day(target)}."


def address_preview(order_code: str) -> str:
    return f"Em có thể gửi địa chỉ giao hàng mới cho đơn {order_code}. Anh chị xác nhận ạ?"


def cancel_done(order_code: str, total_vnd: int) -> str:
    return f"Đơn {order_code} đã được hủy. VoxCom sẽ hoàn {vnd(total_vnd)} về thẻ của anh chị."


REINSTATE_PREVIEW = "Em có thể gửi yêu cầu khôi phục đơn. Anh chị xác nhận ạ?"


def reinstated(order_code: str) -> str:
    return f"Đơn hàng {order_code} đã hoạt động trở lại."


REVERSAL_REFUSED_REFUND_DISPATCHED = (
    "Đợt hoàn tiền đã được chuyển đi nên không thể hoàn tác việc hủy này. Em có thể nhờ nhân viên hỗ trợ anh chị."
)
REVERSAL_REFUSED_GENERIC = "Thay đổi đó không thể hoàn tác qua điện thoại. Em có thể nhờ nhân viên hỗ trợ anh chị."


def write_recorded(order_code: str) -> str:
    return (
        f"Em đã ghi nhận yêu cầu của anh chị cho đơn {order_code}. VoxCom sẽ xử lý và xác nhận kết quả; "
        "hiện chưa có gì thay đổi."
    )


WRITE_STILL_PROCESSING_INTERIM = "Yêu cầu của anh chị đang được xử lý. Em sẽ chỉ xác nhận sau khi VoxCom phản hồi."


def pending_dropped(order_code: str) -> str:
    return f"Em chưa gửi thay đổi cho đơn {order_code}."


NEEDS_ADDRESS = "Địa chỉ giao hàng mới là gì ạ?"
NEEDS_DATE = "Anh chị muốn dời lịch giao sang ngày nào ạ?"
RESCHEDULE_REFUSED = "Em không thể dời lịch giao của đơn này sang ngày đó. Em có thể nhờ nhân viên hỗ trợ anh chị."
ADDRESS_REFUSED = "Em không thể đổi địa chỉ của đơn này qua điện thoại. Em có thể nhờ nhân viên hỗ trợ anh chị."
CONFIRM_AGAIN = "Anh chị vui lòng xác nhận thêm một lần nữa ạ."


def withdrawn_pending(order_code: str) -> str:
    return f"Đã hủy yêu cầu. Đơn hàng {order_code} không có thay đổi nào."


def withdrawn_submitted(order_code: str) -> str:
    return f"Đã dừng trước khi thực hiện. Đơn {order_code} không có thay đổi nào."


WITHDRAW_ASKING_OMS = "Em đang yêu cầu hệ thống xử lý đơn dừng yêu cầu này."


def withdrawn_executing(order_code: str) -> str:
    return f"Yêu cầu đã được dừng. Đơn hàng {order_code} không có thay đổi nào."


WITHDRAW_TOO_LATE = (
    "Thay đổi đã được trung tâm xử lý đơn thực hiện. Muốn hoàn tác cần một yêu cầu khôi phục, em có thể gửi giúp "
    "anh chị nếu anh chị muốn."
)
REPLAY_STILL_PROCESSING = "Thay đổi vẫn đang được xử lý."
REPLAY_ALREADY_APPLIED = "Thay đổi đó đã được thực hiện rồi."
REPLAY_OUTCOME_UNKNOWN = "Em chưa xác nhận được kết quả. Em đang kiểm tra với hệ thống xử lý đơn."


def replay_conflict(order_code: str) -> str:
    return f"Thay đổi đó không còn áp dụng được cho đơn {order_code}."


WRITE_NOT_CANCELLABLE = "Đơn hàng đó không thể hủy qua điện thoại nữa. Em có thể nhờ nhân viên hỗ trợ anh chị."
WRITE_PREVIEW_EXPIRED = (
    "Yêu cầu đã hết hạn trước khi được xác nhận nên chưa có gì thay đổi. Anh chị có muốn làm lại không ạ?"
)
WRITE_DECLINED_KEEP = "Dạ vâng, em giữ nguyên. Chưa có gì thay đổi."

# --- capability and repair intake ------------------------------------------------------------------------------
VOUCHER_LIST_UNAVAILABLE = (
    "Bản demo này chưa liệt kê được tất cả khuyến mãi hiện có. Em có thể kiểm tra một mã giảm giá cụ thể có áp dụng "
    "cho sản phẩm không, ví dụ anh chị hỏi mã VOXCOM_500K có áp dụng cho tivi Samsung 55 inch không."
)
POLICY_TOPICS = (
    "Chính sách demo của VoxCom gồm giao hàng, lắp đặt, bảo hành, đổi trả và hoàn tiền, đơn hàng và hủy đơn, "
    "bảo mật và hỗ trợ. Anh chị muốn tìm hiểu nội dung nào ạ?"
)

_PRODUCTS = {
    "washing machine": "máy giặt",
    "TV": "tivi",
    "refrigerator": "tủ lạnh",
    "air conditioner": "điều hòa",
    "appliance": "thiết bị",
}
_SYMPTOM_EXAMPLES = {
    "washing machine": "máy có báo mã lỗi, hay dừng giữa chừng khi giặt không?",
    "TV": "tivi mất hình, mất tiếng, hay màn hình bị nhấp nháy?",
    "refrigerator": "tủ không lạnh, bị rò nước, hay kêu to?",
    "air conditioner": "máy không lạnh, bị chảy nước, hay báo mã lỗi?",
}
# The fault phrases of voxcare.session.intents._FAULTS ("your {product} not turning on"), in Vietnamese.
_FAULT_ABOUT = (
    (re.compile(r"^your (?P<p>.+) not turning on$"), "{p} không lên nguồn"),
    (re.compile(r"^the picture problem on your (?P<p>.+)$"), "lỗi hình ảnh của {p}"),
    (re.compile(r"^the sound problem on your (?P<p>.+)$"), "lỗi âm thanh của {p}"),
    (re.compile(r"^the water leak from your (?P<p>.+)$"), "{p} bị rò nước"),
    (re.compile(r"^your (?P<p>.+) not cooling$"), "{p} không lạnh"),
    (re.compile(r"^the noise from your (?P<p>.+)$"), "tiếng ồn của {p}"),
    (re.compile(r"^the error on your (?P<p>.+)$"), "lỗi báo trên {p}"),
    (re.compile(r"^the flickering screen on your (?P<p>.+)$"), "màn hình {p} bị nhấp nháy"),
    (re.compile(r"^your (?P<p>.+) not draining$"), "{p} không thoát nước"),
)


def _product(product: str | None) -> str:
    return _PRODUCTS.get(product or "", product or "thiết bị")


def _about(about: str | None) -> str | None:
    if not about:
        return None
    for pattern, template in _FAULT_ABOUT:
        match = pattern.match(about)
        if match:
            return template.format(p=_product(match.group("p")))
    return "vấn đề anh chị vừa nêu"


def _topic(topic: str | None) -> str:
    text = (topic or "").strip()
    known = {
        "VoxCom policies": "chính sách của VoxCom",
        "the washer diagnosis": "việc kiểm tra máy giặt",
        "vouchers": "mã giảm giá",
        "your question": "câu hỏi của anh chị",
        "what we were discussing": "nội dung mình đang trao đổi",
        # live log 2026-11-20 read "your order request" as "đơn hàng request"
        "your order request": "yêu cầu mua hàng",
        "your product search": "việc tìm sản phẩm",
        "your purchase history": "lịch sử mua hàng",
        "your policy question": "câu hỏi về chính sách",
        "your complaint": "khiếu nại của anh chị",
        "opening hours": "giờ làm việc",
        "products": "sản phẩm",
    }
    if text in known:
        return known[text]
    match = re.match(r"^the change to (\S+)$", text)
    if match:
        return f"thay đổi cho đơn {match.group(1)}"
    match = re.match(r"^your order (ORD-\d+)$", text, re.IGNORECASE)
    if match:
        return f"đơn hàng {match.group(1)}"
    match = re.match(r"^the (.+) repair$", text)
    if match:
        return f"việc sửa {_product(match.group(1))}"
    match = re.search(r"\b(ORD-\d{4})\b", text)
    if match:
        return f"đơn hàng {match.group(1)}"
    return "nội dung mình đang trao đổi"


def repair_symptom_again(product: str) -> str:
    return f"Dạ em hiểu, {_product(product)} của anh chị đang gặp vấn đề. Cụ thể máy đang bị như thế nào ạ?"


def repair_symptom_retry(product: str) -> str:
    return f"Xin lỗi, em chưa nghe rõ. Anh chị nói ngắn gọn giúp em {_product(product)} đang bị gì ạ?"


REPAIR_NO_DETAIL = (
    "Không sao ạ. Em có thể ghi nhận yêu cầu để kỹ thuật viên kiểm tra. Anh chị có muốn em làm vậy không ạ?"
)


PURCHASE_WHICH_MODEL = "Anh chị muốn đặt mẫu nào ạ?"
PURCHASE_WHAT = (
    "Anh chị muốn mua sản phẩm gì ạ? Ví dụ tivi, tủ lạnh, máy giặt, điều hòa hoặc đồ gia dụng nhà bếp. "
    "Em có thể đọc các mẫu và giá cho anh chị."
)


def purchase_handoff(ticket: str, product: str | None) -> str:
    if product and product.lower().startswith("the "):
        product = product[4:]  # the English line says "the Samsung ..."; Vietnamese has no article
    what = f"yêu cầu mua {product}" if product else "yêu cầu đặt hàng"
    return (
        "Đơn hàng do nhân viên VoxCom đặt, trợ lý tự động không đặt hàng. "
        f"Em đã ghi nhận {what} của anh chị với mã {ticket}. "
        "Chuyên viên bán hàng của VoxCom sẽ liên hệ anh chị qua điện thoại hoặc tin nhắn trong giờ làm việc để hoàn "
        "tất đơn. Anh chị cũng có thể đặt hàng trực tiếp trên cửa hàng trực tuyến của VoxCom."
    )


def repair_fault_offer(product: str, phrase: str, fault: str) -> str:
    about = _about(phrase.format(product=product)) or "vấn đề này"
    line = (
        f"Em rất tiếc về việc {about}. Trường hợp này cần kỹ thuật viên kiểm tra, em không xử lý được qua điện thoại. "
        "Anh chị có muốn em ghi nhận yêu cầu kỹ thuật viên với các thông tin này không ạ?"
    )
    if fault == "LEAK":
        line = line.replace(
            "qua điện thoại. ", "qua điện thoại. Nếu nước vẫn đang chảy, anh chị nên khóa van nước cấp cho máy. "
        )
    return line


def technician_handoff(ticket: str, product: str | None, about: str | None) -> str:
    what = f" cho {_about(about)}" if about else (f" cho {_product(product)} của anh chị" if product else "")
    return (
        f"Em đã ghi nhận yêu cầu kỹ thuật viên{what} với mã {ticket}, kèm các thông tin anh chị đã cung cấp, "
        "để anh chị không phải nhắc lại. Chuyên viên hỗ trợ của VoxCom sẽ liên hệ anh chị qua điện thoại hoặc tin "
        "nhắn trong giờ làm việc về bước tiếp theo. Anh chị cần em hỗ trợ gì thêm không ạ?"
    )


def offer_reconfirm(about: str | None) -> str:
    what = f"yêu cầu kỹ thuật viên cho {_about(about)}" if about else "yêu cầu đó"
    return f"Em xác nhận lại: em ghi nhận {what} nhé anh chị?"


GOODBYE = "Cảm ơn anh chị đã gọi đến VoxCom. Chúc anh chị một ngày tốt lành!"
YOURE_WELCOME = "Dạ không có gì ạ! Anh chị cần em hỗ trợ gì thêm không ạ?"
OFFER_DECLINED = "Dạ vâng, em sẽ không ghi nhận gì. Anh chị cần em hỗ trợ gì thêm không ạ?"

HELLO_BACK = "Dạ em chào anh chị, em là trợ lý tự động của VoxCom. Anh chị cần em hỗ trợ gì ạ?"
ACKNOWLEDGED = "Dạ vâng ạ. Anh chị cần em hỗ trợ gì thêm không ạ?"
COMPLAINT_SORRY = (
    "Em thành thật xin lỗi anh chị về chuyện này. Nếu anh chị cho em mã đơn hàng, em sẽ kiểm tra ngay. "
    "Hoặc anh chị có muốn em ghi nhận khiếu nại để nhân viên chăm sóc khách hàng liên hệ lại không ạ?"
)
COMPLAINT_SORRY_PREFIX = "Em thành thật xin lỗi anh chị về chuyện này."
NOT_RECEIVED_OFFER = (
    "Vì anh chị chưa nhận được hàng, em có thể ghi nhận yêu cầu để nhân viên chăm sóc khách hàng "
    "kiểm tra lại với đơn vị vận chuyển và gọi lại cho anh chị. Anh chị có muốn không ạ?"
)
ARE_YOU_A_BOT = (
    "Dạ em là trợ lý giọng nói tự động của VoxCom, không phải người thật. "
    "Em có thể ghi nhận yêu cầu để nhân viên chăm sóc khách hàng liên hệ lại. Anh chị có muốn không ạ?"
)
OUT_OF_DOMAIN = (
    "Dạ em xin lỗi, em chỉ hỗ trợ được về đơn hàng, giao hàng, sản phẩm và chính sách của VoxCom. "
    "Anh chị cần em hỗ trợ gì về những nội dung này không ạ?"
)
UNSUPPORTED_PRODUCT = (
    "Dạ VoxCom kinh doanh điện máy gia dụng: tivi và âm thanh, tủ lạnh, máy giặt, điều hòa và đồ gia dụng nhà bếp. "
    "VoxCom không bán điện thoại hay máy tính ạ. Anh chị có muốn em tư vấn sản phẩm nào trong số này không ạ?"
)
CONTACT_HOURS = (
    "Dạ anh chị có thể trao đổi với VoxCare bất cứ lúc nào. Tổng đài VoxCom 1800 6868 làm việc từ 08:00 đến 21:00 "
    "hằng ngày, và yêu cầu hỗ trợ trên website cũng được nhân viên xử lý trong khung giờ này. "
    "Anh chị cần em hỗ trợ thêm gì không ạ?"
)
POLICY_WHICH_BRAND = "Sản phẩm của anh chị là hãng nào ạ? Em sẽ đọc điều khoản của hãng đó."


def repair_symptom_question(product: str) -> str:
    example = _SYMPTOM_EXAMPLES.get(product, "máy có báo mã lỗi, hay ngừng hoạt động không?")
    return f"Em rất tiếc khi nghe vậy. {_product(product).capitalize()} của anh chị đang bị gì ạ? Ví dụ, {example}"


CLARIFY = (
    "Em có thể hỗ trợ tình trạng đơn hàng, theo dõi giao hàng, chính sách của VoxCom, thông tin sản phẩm, mã giảm "
    "giá, hoặc ghi nhận yêu cầu gặp nhân viên chăm sóc khách hàng. Anh chị cần hỗ trợ gì ạ?"
)
CLARIFY_LIMIT = (
    "Xin lỗi, em vẫn chưa rõ anh chị cần gì. Em có thể hỗ trợ đơn hàng, giao hàng, sản phẩm và chính sách của VoxCom, "
    "hoặc ghi nhận yêu cầu để nhân viên chăm sóc khách hàng gọi lại. Anh chị chọn cách nào ạ?"
)
PROVIDER_UNAVAILABLE = "Hệ thống đang gặp sự cố. Anh chị vui lòng thử lại sau ít phút."


def resume_question(topic: str) -> str:
    return f"Anh chị có muốn quay lại {_topic(topic)} không ạ?"


RESUME_DECLINED = "Dạ vâng, em tạm gác lại. Các đơn hàng của anh chị không có gì thay đổi."
RESUME_NOTHING = "Hiện không có nội dung nào để quay lại."


# --- formatting helpers ----------------------------------------------------------------------------------------
_WEEKDAYS = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")


def vnd(amount: int) -> str:
    return f"{int(amount):,} VND".replace(",", ".")


def month_day(day: date) -> str:
    return f"ngày {day.day} tháng {day.month}"


def weekday_month_day(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()]}, {month_day(day)}"


def _iso_day(value: str) -> str:
    try:
        return month_day(date.fromisoformat(str(value)[:10]))
    except ValueError:
        return str(value)


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} và {parts[-1]}"


__all__ = [name for name in dir() if not name.startswith("_") and name not in {"annotations", "date", "re", "Any"}]
