"""Operations seed: internal accounts, the permission matrix, and the full VoxCom showroom data set.

Two layers on top of ``seed.py`` (which stays the report's fixture set):

- ``base_tables()``: always loaded. Staff accounts and the role → permission matrix (FR-12, US-C02).
- ``FULL_TABLES`` (through ``full_tables()``): loaded when ``VOXCARE_SEED_PROFILE=full`` (the default outside
  tests). A wider catalogue, more customers and a spread of orders in every status, so the storefront, the back office and the
  call-center console have realistic work to show. Everything is fictional.

All instants are relative to the demo anchor (2026-10-14 09:42 +07:00).
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any

from ..domain.clock import DEMO_ANCHOR
from ..security.passwords import hash_password
from . import seed
from .seed import order_id_for

ANCHOR_UTC = DEMO_ANCHOR.astimezone(UTC)
HUB = "VoxCom Warehouse D7, HCMC"

# ----------------------------------------------------------------------------- RBAC

ROLES: dict[str, str] = {
    "agent": "Nhân viên CSKH",
    "supervisor": "Trưởng ca CSKH",
    "ops": "Vận hành đơn hàng / kho",
    "admin": "Chủ cửa hàng / Quản trị",
}

PERMISSIONS: dict[str, str] = {
    "tickets.view": "Xem hàng chờ và phiếu hỗ trợ",
    "tickets.handle": "Nhận, xử lý và đóng phiếu hỗ trợ",
    "tickets.assign": "Phân công / thu hồi phiếu của nhân viên khác",
    "qa.review": "Chấm điểm chất lượng (QA) phiếu đã xử lý",
    "cc.reports": "Xem báo cáo tổng đài và hội thoại AI",
    "sessions.view": "Xem nhật ký phiên hội thoại AI (đã che dữ liệu)",
    "orders.view": "Xem đơn hàng",
    "orders.manage": "Xác nhận và chuyển trạng thái đơn hàng",
    "orders.cancel": "Hủy đơn hàng (theo quy tắc R4)",
    "shipments.manage": "Tạo vận đơn và cập nhật hành trình",
    "installations.manage": "Xếp lịch và phân công lắp đặt",
    "returns.manage": "Duyệt đổi trả và phiếu bảo hành (RMA)",
    "payments.refund": "Xác nhận hoàn tiền",
    "inventory.manage": "Điều chỉnh tồn kho",
    "catalog.manage": "Quản lý sản phẩm và giá",
    "promotions.manage": "Quản lý mã khuyến mãi",
    "customers.view": "Xem khách hàng (dữ liệu đã che)",
    "customers.unmask": "Xem đầy đủ số điện thoại / địa chỉ (có ghi nhật ký)",
    "reports.business": "Xem báo cáo kinh doanh và lý do hủy đơn",
    "audit.view": "Xem nhật ký kiểm toán",
    "staff.manage": "Quản lý tài khoản và phân quyền",
    "testbed.use": "Dùng trang thử nghiệm kịch bản",
}

DEFAULT_ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "agent": ("tickets.view", "tickets.handle", "sessions.view", "orders.view", "customers.view"),
    "supervisor": (
        "tickets.view",
        "tickets.handle",
        "tickets.assign",
        "qa.review",
        "cc.reports",
        "sessions.view",
        "orders.view",
        "orders.cancel",
        "customers.view",
        "customers.unmask",
        "testbed.use",
    ),
    "ops": (
        "orders.view",
        "orders.manage",
        "orders.cancel",
        "shipments.manage",
        "installations.manage",
        "returns.manage",
        "inventory.manage",
        "customers.view",
        "customers.unmask",
    ),
    "admin": tuple(PERMISSIONS),
}
# The owner can never lose these (so the matrix editor cannot lock the business out).
LOCKED_ADMIN_PERMISSIONS = frozenset({"staff.manage", "audit.view"})

# Demo accounts: fictional test credentials for this prototype only (shown on the login screens in demo mode).
DEMO_STAFF: tuple[dict[str, str], ...] = (
    {"staff_id": "STF-001", "username": "admin", "full_name": "Nguyễn Hoàng Vũ", "role": "admin", "password": "Admin@Vox2026"},
    {"staff_id": "STF-002", "username": "sup.lan", "full_name": "Trần Ngọc Lan", "role": "supervisor", "password": "Lead@Vox2026"},
    {"staff_id": "STF-003", "username": "agent.minh", "full_name": "Phan Đức Minh", "role": "agent", "password": "Agent@Vox2026"},
    {"staff_id": "STF-004", "username": "agent.hoa", "full_name": "Võ Thị Hoa", "role": "agent", "password": "Agent@Vox2026"},
    {"staff_id": "STF-005", "username": "ops.tuan", "full_name": "Lý Anh Tuấn", "role": "ops", "password": "Ops@Vox2026"},
)  # fmt: skip


# Demo shop logins: fictional test credentials for this prototype only (listed in docs/ops/RUNBOOK.md).
# CUST-001 and CUST-002 exist in every profile, CUST-003 to CUST-008 only in the full data set.
DEMO_CUSTOMER_PASSWORD = "Khach@Vox2026"  # noqa: S105 - shared demo password, off with VOXCOM_DEMO_ACCOUNTS=off
DEMO_CUSTOMER_LOGINS: dict[str, str] = {
    "CUST-001": "minhanh",
    "CUST-002": "thuha",
    "CUST-003": "quocbao",
    "CUST-004": "thimai",
    "CUST-005": "giahuy",
    "CUST-006": "thanhtruc",
    "CUST-007": "dinhlong",
    "CUST-008": "khanhlinh",
}
_BASE_CUSTOMERS = ("CUST-001", "CUST-002")


def demo_accounts_enabled() -> bool:
    return os.getenv("VOXCOM_DEMO_ACCOUNTS", "on").strip().lower() not in {"0", "off", "false", "no"}


@lru_cache(maxsize=4)
def _staff_rows(demo: bool, admin_password: str) -> tuple[dict[str, Any], ...]:
    created = ANCHOR_UTC - timedelta(days=120)
    rows = []
    for account in DEMO_STAFF:
        if not demo and account["username"] != "admin":
            continue
        password = admin_password if (account["username"] == "admin" and admin_password) else account["password"]
        rows.append(
            {
                "staff_id": account["staff_id"],
                "username": account["username"],
                "full_name": account["full_name"],
                "role": account["role"],
                "password_hash": hash_password(password, salt=f"seed:{account['username']}".encode()),
                "status": "active",
                "presence": "offline",
                "must_change_password": not demo,
                "created_at": created,
                "last_login_at": None,
            }
        )
    return tuple(rows)


@lru_cache(maxsize=2)
def _customer_login_rows(full: bool) -> tuple[dict[str, Any], ...]:
    created = ANCHOR_UTC - timedelta(days=30)
    return tuple(
        {
            "customer_id": customer_id,
            "username": username,
            "password_hash": hash_password(DEMO_CUSTOMER_PASSWORD, salt=f"seed:customer:{username}".encode()),
            "created_at": created,
            "password_changed_at": created,
            "last_login_at": None,
        }
        for customer_id, username in DEMO_CUSTOMER_LOGINS.items()
        if (customer_id not in _BASE_CUSTOMERS) is full
    )


def customer_login_tables(*, full: bool) -> tuple[tuple[str, list[dict[str, Any]]], ...]:
    """Shop logins for the demo customers: the two base customers, or (``full``) those of the full data set.
    Nothing when demo accounts are off: real customers create their own login on the register page."""
    if not demo_accounts_enabled():
        return ()
    return (("customer_credential", [dict(row) for row in _customer_login_rows(full)]),)


def base_tables() -> tuple[tuple[str, list[dict[str, Any]]], ...]:
    """Accounts and permissions. Without demo accounts only ``admin`` exists, with ``VOXCOM_ADMIN_PASSWORD``."""
    demo = demo_accounts_enabled()
    admin_password = os.getenv("VOXCOM_ADMIN_PASSWORD", "")
    if not demo and len(admin_password) < 12:
        raise RuntimeError("VOXCOM_DEMO_ACCOUNTS=off requires VOXCOM_ADMIN_PASSWORD (at least 12 characters)")
    staff = [dict(row) for row in _staff_rows(demo, admin_password)]
    permissions = [
        {"role": role, "permission": permission}
        for role, granted in DEFAULT_ROLE_PERMISSIONS.items()
        for permission in granted
    ]
    return (("staff_user", staff), ("role_permission", permissions))


# ----------------------------------------------------------------------------- catalogue

# Real models on sale in Vietnam (November 2026): model codes, sizes and prices from the makers' Vietnamese sites
# and large VN retailers; descriptions are our own. Stock, origins and featured flags are demo values.
# The voice assistant reads the English product_name (no model code: it is spoken); the storefront shows the
# Vietnamese display name, which ends in the size (copy_vi reads the size from there), with the model below it.


def _tv(model: str, size: int, panel: str, hz: int | None, hdr: str | None, platform: str | None,
        resolution: str = "4K UHD") -> dict[str, Any]:  # fmt: skip
    specs: dict[str, Any] = {"model": model, "screen_size_in": size, "resolution": resolution, "panel_type": panel}
    specs |= {
        key: value for key, value in (("refresh_rate_hz", hz), ("hdr", hdr), ("smart_platform", platform)) if value
    }
    return specs


def _fridge(model: str, litres: int, door: str, **extra: Any) -> dict[str, Any]:
    return {"model": model, "capacity_l": litres, "door_type": door, "inverter_compressor": True,
            "energy_rating": "5 stars", **extra}  # fmt: skip


def _washer(model: str, kg: float, load: str, inverter: bool, rpm: int | None = None, **extra: Any) -> dict[str, Any]:
    specs: dict[str, Any] = {"model": model, "capacity_kg": kg, "load_type": load, "inverter_motor": inverter}
    return specs | ({"max_spin_rpm": rpm} if rpm else {}) | extra


_ROOM = {9000: "under 15", 12000: "15 to 20", 18000: "20 to 30", 24000: "30 to 40"}


def _ac(model: str, btu: int, **extra: Any) -> dict[str, Any]:
    hp = {9000: 1.0, 12000: 1.5, 18000: 2.0, 24000: 2.5}[btu]
    return {
        "model": model,
        "capacity_hp": hp,
        "cooling_btu": btu,
        "inverter": True,
        "room_size_m2": _ROOM[btu],
        **extra,
    }


# (product_id, English name, Vietnamese display name, category, brand, price, list price, warranty months, origin,
#  featured, specs, [(variant_id, sku, colour, stock)], short Vietnamese description, highlights)
_CATALOGUE: list[tuple[Any, ...]] = [
    # ------------------------------------------------------------------ TV and audio
    ("PROD-TV-SAM-02", "Samsung 65-inch Crystal UHD 4K TV", "Smart Tivi Samsung Crystal UHD 4K 65 inch", "TV_AV",
     "Samsung", 13_990_000, 16_900_000, 24, "Việt Nam", True, _tv("UA65U8500H", 65, "Crystal UHD LED", 60, "HDR10+", "Tizen"),
     [("VAR-SAM-65-BLK", "TV-SAM-65", "Black", 9)],
     "Màn 65 inch 4K cho phòng khách rộng với mức giá dễ chịu.",
     ("Bộ xử lý Crystal 4K làm nét hình", "Tizen có sẵn các ứng dụng phổ biến", "Lắp chân đế miễn phí")),
    ("PROD-TV-SAM-03", "Samsung 43-inch Crystal UHD TV", "Smart Tivi Samsung Crystal UHD 4K 43 inch", "TV_AV",
     "Samsung", 8_490_000, 9_600_000, 24, "Việt Nam", False, _tv("UA43U8550F", 43, "Crystal UHD LED", 60, "HDR10+", "Tizen"),
     [("VAR-SAM-43-BLK", "TV-SAM-43", "Black", 31)],
     "Tivi 4K 43 inch gọn gàng cho phòng ngủ hoặc căn hộ nhỏ.",
     ("Độ phân giải 4K", "Viền mỏng ba cạnh", "Điều khiển bằng giọng nói")),
    ("PROD-TV-SAM-04", "Samsung 75-inch QLED 4K TV", "Smart Tivi Samsung QLED 4K 75 inch", "TV_AV",
     "Samsung", 22_990_000, 26_500_000, 24, "Việt Nam", True, _tv("QA75Q7FA", 75, "QLED", 60, "HDR10+", "Tizen"),
     [("VAR-SAM-75-BLK", "TV-SAM-75", "Black", 5)],
     "QLED 75 inch màu chấm lượng tử, hợp phòng khách lớn và xem thể thao.",
     ("Màu sắc chấm lượng tử 100% dải màu", "Màn 75 inch", "Giao hàng 2 người, lắp đặt tận nhà")),
    ("PROD-TV-LG-02", "LG 65-inch OLED evo TV", "Smart Tivi LG OLED 4K 65 inch", "TV_AV",
     "LG", 31_490_000, 48_990_000, 24, "Indonesia", True, _tv("OLED65B5PSA", 65, "OLED", 120, "Dolby Vision", "webOS"),
     [("VAR-LG-65-BLK", "TV-LG-65", "Black", 4)],
     "OLED 65 inch điểm ảnh tự phát sáng, đen sâu, hợp xem phim tối.",
     ("Tấm nền OLED tự phát sáng", "Tần số quét 120 Hz cho game", "Dolby Vision và Dolby Atmos")),
    ("PROD-TV-LG-03", "LG 43-inch NanoCell 4K TV", "Smart Tivi LG NanoCell 4K 43 inch", "TV_AV",
     "LG", 8_690_000, 11_400_000, 24, "Indonesia", False, _tv("43NU855BPSA", 43, "NanoCell", 60, "HDR10", "webOS"),
     [("VAR-LG-43-BLK", "TV-LG-43", "Black", 18)],
     "Tivi NanoCell 4K 43 inch chạy webOS, giá vừa phải cho phòng nhỏ.",
     ("Màu sắc NanoCell", "webOS với Magic Remote", "Chế độ hình ảnh thể thao")),
    ("PROD-TV-LG-04", "LG 50-inch QNED 4K TV", "Smart Tivi LG QNED 4K 50 inch", "TV_AV",
     "LG", 13_290_000, 15_900_000, 24, "Indonesia", False, _tv("50QNED70BSA", 50, "QNED", 60, "HDR10", "webOS"),
     [("VAR-LG-50-BLK", "TV-LG-50", "Black", 10)],
     "QNED 50 inch màu tươi hơn tivi LED thường, kích thước vừa phòng ngủ lớn.",
     ("Công nghệ màu QNED", "Độ phân giải 4K", "webOS")),
    ("PROD-TV-TOS-01", "Toshiba 50-inch 4K Smart TV", "Smart Tivi Toshiba 4K 50 inch", "TV_AV",
     "Toshiba", 9_490_000, 9_990_000, 24, "Indonesia", False, _tv("50C350RP", 50, "LED", 60, "Dolby Vision", None),
     [("VAR-TOS-50-BLK", "TV-TOS-50", "Black", 12)],
     "Tivi 4K 50 inch có Dolby Vision, lựa chọn tiết kiệm cho phòng khách.",
     ("Dolby Vision và HDR10", "Âm thanh REGZA", "Thiết kế viền mỏng")),
    ("PROD-TV-TOS-02", "Toshiba 55-inch QLED 4K TV", "Smart Tivi Toshiba QLED 4K 55 inch", "TV_AV",
     "Toshiba", 9_990_000, 12_990_000, 24, "Indonesia", False, _tv("55M450RP", 55, "QLED", None, "Dolby Vision", None),
     [("VAR-TOS-55-BLK", "TV-TOS-55", "Black", 14)],
     "QLED 55 inch giá dưới 10 triệu, màu sắc rực hơn tivi LED cùng tầm.",
     ("Tấm nền QLED", "Dolby Vision", "Âm thanh REGZA")),
    ("PROD-TV-TOS-03", "Toshiba 65-inch Mini LED 4K TV", "Smart Tivi Toshiba Mini LED 4K 65 inch", "TV_AV",
     "Toshiba", 20_990_000, 25_990_000, 24, "Indonesia", False, _tv("65Z670RP", 65, "Mini LED", 144, "Dolby Vision", None),
     [("VAR-TOS-65-BLK", "TV-TOS-65", "Black", 6)],
     "Mini LED 65 inch sáng mạnh, 144 Hz cho người chơi game.",
     ("Đèn nền Mini LED", "Tần số quét 144 Hz", "Dolby Vision và Dolby Atmos")),
    ("PROD-TV-TOS-04", "Toshiba 32-inch HD TV", "Smart Tivi Toshiba HD 32 inch", "TV_AV",
     "Toshiba", 4_990_000, 7_290_000, 24, "Indonesia", False, _tv("32V35RP", 32, "LED", 60, None, None, "HD"),
     [("VAR-TOS-32-BLK", "TV-TOS-32", "Black", 25)],
     "Tivi 32 inch cho phòng ngủ, bếp hoặc phòng trọ.",
     ("Kích thước gọn 32 inch", "Độ phân giải HD", "Có kết nối Internet")),
    ("PROD-AV-SAM-01", "Samsung 3.1.2-channel soundbar", "Loa thanh Samsung 3.1.2 kênh", "TV_AV",
     "Samsung", 6_490_000, 11_500_000, 12, "Việt Nam", False,
     {"model": "HW-Q600H", "channels": "3.1.2", "output_w": 320, "subwoofer": "Wireless", "connectivity": "HDMI eARC, Bluetooth"},
     [("VAR-SAM-SB31", "SB-SAM-31", "Black", 22)],
     "Loa thanh có loa chiếu lên trần cho Dolby Atmos, kèm loa siêu trầm không dây.",
     ("Kênh giữa cho lời thoại rõ", "Dolby Atmos 3.1.2 kênh", "HDMI eARC và Bluetooth")),
    ("PROD-AV-SAM-02", "Samsung 2.1-channel soundbar", "Loa thanh Samsung 2.1 kênh", "TV_AV",
     "Samsung", 2_290_000, 2_940_000, 12, "Việt Nam", False,
     {"model": "HW-T420", "channels": "2.1", "output_w": 150, "connectivity": "Bluetooth, optical"},
     [("VAR-SAM-SB21", "SB-SAM-21", "Black", 30)],
     "Loa thanh 2.1 kênh nhỏ gọn, nâng âm thanh tivi với chi phí thấp.",
     ("Công suất 150 W", "Loa trầm tích hợp", "Kết nối Bluetooth")),
    ("PROD-AV-SAM-03", "Samsung 11.1.4-channel soundbar", "Loa thanh Samsung 11.1.4 kênh", "TV_AV",
     "Samsung", 19_290_000, 23_900_000, 12, "Việt Nam", False,
     {"model": "HW-Q990H", "channels": "11.1.4", "subwoofer": "Wireless", "connectivity": "HDMI eARC, Wi-Fi, Bluetooth"},
     [("VAR-SAM-SB114", "SB-SAM-114", "Black", 3)],
     "Bộ loa rạp hát tại gia có loa sau và loa siêu trầm, âm thanh vòm thật.",
     ("11.1.4 kênh với loa sau không dây", "Dolby Atmos và DTS:X", "Tự cân chỉnh âm theo phòng")),
    # ------------------------------------------------------------------ refrigerators
    ("PROD-RF-SAM-01", "Samsung 345L top-freezer refrigerator", "Tủ lạnh Samsung Inverter 345 lít", "REFRIGERATOR",
     "Samsung", 10_890_000, 12_530_000, 24, "Việt Nam", True, _fridge("RT35CG5544B1SV", 345, "Top freezer"),
     [("VAR-SAM-345-BK", "RF-SAM-345", "Black", 14)],
     "Tủ lạnh ngăn đá trên 345 lít cho gia đình 3 đến 4 người.",
     ("Máy nén Digital Inverter", "Ngăn đá chuyển đổi linh hoạt", "Khử mùi than hoạt tính")),
    ("PROD-RF-SAM-03", "Samsung 285L bottom-freezer refrigerator", "Tủ lạnh Samsung Inverter ngăn đá dưới 285 lít",
     "REFRIGERATOR", "Samsung", 7_990_000, 9_990_000, 24, "Việt Nam", False, _fridge("RB27N4020S9/SV", 285, "Bottom freezer"),
     [("VAR-SAM-285-SV", "RF-SAM-285", "Silver", 12)],
     "Ngăn mát đặt trên tầm mắt, lấy đồ hằng ngày không phải cúi.",
     ("Ngăn đá dưới", "Làm lạnh vòm đa chiều", "Máy nén Digital Inverter")),
    ("PROD-RF-SAM-02", "Samsung 583L side-by-side refrigerator", "Tủ lạnh Samsung Side-by-Side 583 lít", "REFRIGERATOR",
     "Samsung", 12_990_000, 20_480_000, 24, "Trung Quốc", False, _fridge("RS57DG400EM9SV", 583, "Side by side"),
     [("VAR-SAM-583-SV", "RF-SAM-583", "Silver", 3)],
     "Hai cánh mở dọc, 583 lít cho gia đình đông người hay tích trữ đồ.",
     ("Dung tích 583 lít", "Ngăn đá và ngăn mát cạnh nhau", "Giao hàng 2 người chuyên dụng")),
    ("PROD-RF-SAM-04", "Samsung 488L multi-door refrigerator", "Tủ lạnh Samsung nhiều cửa 488 lít", "REFRIGERATOR",
     "Samsung", 20_440_000, 25_590_000, 24, "Thái Lan", False, _fridge("RF48A4010B4/SV", 488, "Multi-door"),
     [("VAR-SAM-488-BK", "RF-SAM-488", "Black", 4)],
     "Bốn cánh kiểu Pháp, ngăn đông mềm chuyển đổi được, hợp bếp hiện đại.",
     ("Bốn cánh tủ", "Làm lạnh kép riêng biệt", "Ngăn chuyển đổi nhiệt độ")),
    ("PROD-RF-LG-01", "LG 374L top-freezer refrigerator", "Tủ lạnh LG Inverter 374 lít", "REFRIGERATOR",
     "LG", 11_990_000, 17_290_000, 24, "Indonesia", False, _fridge("LTD37BLM", 374, "Top freezer"),
     [("VAR-LG-374-BK", "RF-LG-374", "Black", 11)],
     "Tủ ngăn đá trên 374 lít, làm lạnh nhanh từ cửa tủ.",
     ("Smart Inverter Compressor", "DoorCooling+ làm lạnh từ cửa", "Ngăn rau giữ ẩm")),
    ("PROD-RF-LG-02", "LG 617L InstaView refrigerator", "Tủ lạnh LG InstaView nhiều cửa 617 lít", "REFRIGERATOR",
     "LG", 32_390_000, 39_290_000, 24, "Indonesia", True, _fridge("LFB61BLGAI", 617, "Multi-door"),
     [("VAR-LG-617-BK", "RF-LG-617", "Black", 3)],
     "Gõ hai lần lên cửa kính để xem bên trong mà không mở tủ.",
     ("Cửa kính InstaView", "Dung tích 617 lít", "Máy nén Linear Inverter")),
    ("PROD-RF-LG-03", "LG 641L side-by-side refrigerator", "Tủ lạnh LG Side-by-Side 641 lít", "REFRIGERATOR",
     "LG", 24_340_000, 35_090_000, 24, "Indonesia", False, _fridge("LSI63BLMA", 641, "Side by side"),
     [("VAR-LG-641-BK", "RF-LG-641", "Black", 5)],
     "641 lít với ngăn lấy đồ nhanh trên cửa, ít thất thoát hơi lạnh.",
     ("Dung tích 641 lít", "Ngăn lấy đồ nhanh trên cửa", "Máy nén Smart Inverter")),
    ("PROD-RF-LG-04", "LG 315L top-freezer refrigerator", "Tủ lạnh LG Inverter 315 lít", "REFRIGERATOR",
     "LG", 9_640_000, 12_690_000, 24, "Indonesia", False, _fridge("LTB31BLM", 315, "Top freezer"),
     [("VAR-LG-315-BK", "RF-LG-315", "Black", 16)],
     "Tủ 315 lít cho gia đình 2 đến 3 người, tiết kiệm điện.",
     ("Smart Inverter Compressor", "Làm lạnh đa chiều", "Kệ kính chịu lực")),
    ("PROD-RF-PAN-01", "Panasonic 417L bottom-freezer refrigerator", "Tủ lạnh Panasonic Inverter ngăn đá dưới 417 lít",
     "REFRIGERATOR", "Panasonic", 16_140_000, None, 24, "Việt Nam", True,
     _fridge("NR-BX471GPKV", 417, "Bottom freezer", prime_fresh=True),
     [("VAR-PAN-417-BK", "RF-PAN-417", "Black", 5)],
     "Ngăn đá dưới 417 lít, có ngăn cấp đông mềm giữ thịt cá không cần rã đông.",
     ("Ngăn Prime Fresh cấp đông mềm", "Kháng khuẩn nanoe X", "Mặt cửa kính")),
    ("PROD-RF-PAN-02", "Panasonic 550L multi-door refrigerator", "Tủ lạnh Panasonic nhiều cửa 550 lít", "REFRIGERATOR",
     "Panasonic", 24_950_000, 26_500_000, 24, "Việt Nam", False, _fridge("NR-DZ601VGKV", 550, "Multi-door", prime_fresh=True),
     [("VAR-PAN-550-BK", "RF-PAN-550", "Black", 4)],
     "Tủ nhiều cửa 550 lít, chia ngăn riêng cho rau, thịt và đồ uống.",
     ("Ngăn Prime Fresh", "Kháng khuẩn nanoe X", "Cảm biến điều chỉnh làm lạnh")),
    ("PROD-RF-PAN-03", "Panasonic 306L top-freezer refrigerator", "Tủ lạnh Panasonic Inverter 306 lít", "REFRIGERATOR",
     "Panasonic", 11_080_000, 11_480_000, 24, "Việt Nam", False, _fridge("NR-TV341VGMV", 306, "Top freezer"),
     [("VAR-PAN-306-GR", "RF-PAN-306", "Grey", 9)],
     "Tủ 306 lít mặt kính, gọn cho căn hộ.",
     ("Máy nén Inverter", "Kháng khuẩn Ag Clean", "Mặt cửa kính")),
    ("PROD-RF-TOS-01", "Toshiba 240L top-freezer refrigerator", "Tủ lạnh Toshiba Inverter 240 lít", "REFRIGERATOR",
     "Toshiba", 6_090_000, 6_990_000, 24, "Thái Lan", False, _fridge("GR-RT310WE-PMV(68)", 240, "Top freezer"),
     [("VAR-TOS-240-BK", "RF-TOS-240", "Black", 20)],
     "Tủ lạnh 240 lít giá dễ tiếp cận cho gia đình trẻ.",
     ("Máy nén Origin Inverter", "Khử mùi Ag+ Bio", "Ngăn rau giữ ẩm")),
    ("PROD-RF-TOS-02", "Toshiba 338L top-freezer refrigerator", "Tủ lạnh Toshiba Inverter 338 lít", "REFRIGERATOR",
     "Toshiba", 8_770_000, 9_790_000, 24, "Thái Lan", False, _fridge("GR-RT468WE-PMV(58)-MM", 338, "Top freezer"),
     [("VAR-TOS-338-GR", "RF-TOS-338", "Grey", 13)],
     "Tủ 338 lít cho gia đình 3 đến 4 người, ngăn đá rộng.",
     ("Máy nén Origin Inverter", "Làm lạnh đa chiều", "Khử mùi Ag+ Bio")),
    ("PROD-RF-TOS-03", "Toshiba 461L side-by-side refrigerator", "Tủ lạnh Toshiba Side-by-Side 461 lít", "REFRIGERATOR",
     "Toshiba", 12_840_000, 13_790_000, 24, "Trung Quốc", False, _fridge("GR-RS601WE-PMV(06)-MG", 461, "Side by side"),
     [("VAR-TOS-461-GR", "RF-TOS-461", "Grey", 6)],
     "Side-by-side 461 lít giá mềm, vừa hốc tủ bếp thông dụng.",
     ("Hai cánh mở dọc", "Máy nén Inverter", "Ngăn rau giữ ẩm")),
    ("PROD-RF-TOS-04", "Toshiba 474L multi-door refrigerator", "Tủ lạnh Toshiba nhiều cửa 474 lít", "REFRIGERATOR",
     "Toshiba", 15_240_000, 17_630_000, 24, "Trung Quốc", False, _fridge("GR-RF611WI-PGV(22)-XK", 474, "Multi-door"),
     [("VAR-TOS-474-BK", "RF-TOS-474", "Black", 4)],
     "Tủ nhiều cửa 474 lít mặt kính đen, ngăn đông mềm riêng.",
     ("Mặt kính đen", "Ngăn chuyển đổi nhiệt độ", "Máy nén Inverter")),
    # ------------------------------------------------------------------ washing machines
    ("PROD-WM-PAN-02", "Panasonic 12.5 kg top-load washer", "Máy giặt Panasonic Inverter lồng đứng 12.5 kg",
     "WASHING_MACHINE", "Panasonic", 12_360_000, 14_290_000, 24, "Việt Nam", False,
     _washer("NA-FD125X3BV", 12.5, "Top load", True),
     [("VAR-PAN-125-GR", "WM-PAN-125", "Grey", 7)],
     "Lồng đứng 12.5 kg cho gia đình đông người, giặt được chăn mỏng.",
     ("Động cơ Inverter", "Giặt nước nóng diệt khuẩn", "Lồng giặt 12.5 kg")),
    ("PROD-WM-PAN-03", "Panasonic 8.2 kg top-load washer", "Máy giặt Panasonic lồng đứng 8.2 kg", "WASHING_MACHINE",
     "Panasonic", 5_790_000, None, 24, "Việt Nam", False, _washer("NA-F82Y01DRV", 8.2, "Top load", False),
     [("VAR-PAN-82-GR", "WM-PAN-82", "Grey", 22)],
     "Lồng đứng 8.2 kg dễ dùng, hợp gia đình 3 đến 4 người.",
     ("Lồng giặt 8.2 kg", "Chương trình giặt nhanh", "Giá dễ tiếp cận")),
    ("PROD-WM-LG-01", "LG AI DD 10 kg front-load washer", "Máy giặt LG AI DD Inverter lồng ngang 10 kg",
     "WASHING_MACHINE", "LG", 8_990_000, 14_190_000, 24, "Việt Nam", True,
     _washer("FV1410S4M1", 10, "Front load", True, 1400, steam=True),
     [("VAR-LG-10-BK", "WM-LG-10", "Black", 8)],
     "Lồng ngang 10 kg tự nhận biết chất vải, giặt hơi nước diệt khuẩn.",
     ("Truyền động trực tiếp AI DD", "Giặt hơi nước Steam", "Vắt 1400 vòng/phút")),
    ("PROD-WM-LG-02", "LG 13 kg front-load washer", "Máy giặt LG AI DD Inverter lồng ngang 13 kg", "WASHING_MACHINE",
     "LG", 14_390_000, 17_990_000, 24, "Việt Nam", False, _washer("FX1413S5G", 13, "Front load", True, 1400),
     [("VAR-LG-13-GR", "WM-LG-13", "Grey", 6)],
     "Lồng ngang 13 kg cho gia đình đông người, giặt được chăn ga.",
     ("Lồng giặt 13 kg", "Truyền động trực tiếp AI DD", "Vắt 1400 vòng/phút")),
    ("PROD-WM-LG-03", "LG 19 kg top-load washer", "Máy giặt LG Inverter lồng đứng 19 kg", "WASHING_MACHINE",
     "LG", 13_390_000, 15_990_000, 24, "Việt Nam", False, _washer("T2519SX5G", 19, "Top load", True),
     [("VAR-LG-19-GR", "WM-LG-19", "Grey", 5)],
     "Lồng đứng 19 kg giặt chăn bông, rèm cửa ngay tại nhà.",
     ("Lồng giặt 19 kg", "Động cơ Inverter", "Mâm giặt TurboDrum")),
    ("PROD-WM-SAM-01", "Samsung 9.5 kg front-load washer", "Máy giặt Samsung Inverter lồng ngang 9.5 kg",
     "WASHING_MACHINE", "Samsung", 7_990_000, 10_190_000, 24, "Việt Nam", False,
     _washer("WW95TA046AX/SV", 9.5, "Front load", True, 1400, steam=True),
     [("VAR-SAM-95-GR", "WM-SAM-95", "Grey", 10)],
     "Lồng ngang 9.5 kg có giặt hơi nước, giá tốt trong tầm 8 triệu.",
     ("Giặt hơi nước Hygiene Steam", "Động cơ Digital Inverter", "Vắt 1400 vòng/phút")),
    ("PROD-WM-SAM-02", "Samsung 15 kg top-load washer", "Máy giặt Samsung Inverter lồng đứng 15 kg", "WASHING_MACHINE",
     "Samsung", 9_290_000, 12_690_000, 24, "Thái Lan", False, _washer("WA80F15S5CSV", 15, "Top load", True),
     [("VAR-SAM-15-GR", "WM-SAM-15", "Grey", 9)],
     "Lồng đứng 15 kg cho gia đình 5 người trở lên.",
     ("Lồng giặt 15 kg", "Động cơ Digital Inverter", "Tự vệ sinh lồng giặt")),
    ("PROD-WM-SAM-03", "Samsung 12 kg washer-dryer", "Máy giặt sấy Samsung Inverter 12 kg", "WASHING_MACHINE",
     "Samsung", 13_990_000, 22_990_000, 24, "Việt Nam", True,
     _washer("WD12DB7B85GBSV", 12, "Front load", True, 1400, steam=True, dryer_kg=8),
     [("VAR-SAM-12-BK", "WM-SAM-12", "Black", 4)],
     "Giặt 12 kg và sấy 8 kg trong một máy, hợp căn hộ không có chỗ phơi.",
     ("Giặt 12 kg, sấy 8 kg", "AI tự chọn chế độ giặt", "Giặt hơi nước")),
    ("PROD-WM-ELX-01", "Electrolux 10 kg front-load washer", "Máy giặt Electrolux Inverter lồng ngang 10 kg",
     "WASHING_MACHINE", "Electrolux", 9_490_000, 11_790_000, 24, "Thái Lan", False,
     _washer("EWF1024D3WC", 10, "Front load", True, 1200),
     [("VAR-ELX-10-WHT", "WM-ELX-10", "White", 13)],
     "Lồng ngang 10 kg bền, chương trình giặt nhanh 15 phút.",
     ("Động cơ Inverter", "Giặt nhanh 15 phút", "Vắt 1200 vòng/phút")),
    ("PROD-WM-ELX-02", "Electrolux 13 kg front-load washer", "Máy giặt Electrolux Inverter lồng ngang 13 kg",
     "WASHING_MACHINE", "Electrolux", 14_990_000, 17_990_000, 24, "Thái Lan", False,
     _washer("EWF1343P5WC", 13, "Front load", True, 1400),
     [("VAR-ELX-13-WHT", "WM-ELX-13", "White", 5)],
     "Lồng ngang 13 kg cho gia đình lớn, giặt nhẹ giữ form quần áo.",
     ("Lồng giặt 13 kg", "Vắt 1400 vòng/phút", "Thêm đồ khi đang giặt")),
    ("PROD-WM-ELX-03", "Electrolux UltimateCare 11 kg washer", "Máy giặt Electrolux UltimateCare 700 11 kg",
     "WASHING_MACHINE", "Electrolux", 16_990_000, 18_690_000, 24, "Thái Lan", False,
     _washer("EWF1143R7SC", 11, "Front load", True, 1400, steam=True),
     [("VAR-ELX-11-BK", "WM-ELX-11", "Black", 4)],
     "Dòng UltimateCare 700 11 kg, hơi nước giảm nhăn và khử mùi.",
     ("Hơi nước giảm nhăn", "Vắt 1400 vòng/phút", "Động cơ Inverter")),
    ("PROD-WM-TOS-01", "Toshiba 10 kg top-load washer", "Máy giặt Toshiba lồng đứng 10 kg", "WASHING_MACHINE",
     "Toshiba", 5_890_000, 6_860_000, 24, "Thái Lan", False, _washer("AW-M1100PV(MK)", 10, "Top load", False),
     [("VAR-TOS-10-BK", "WM-TOS-10", "Black", 26)],
     "Lồng đứng 10 kg bền bỉ, giá tiết kiệm.",
     ("Mâm giặt Hybrid Powerful", "Tự vệ sinh lồng giặt", "Lồng giặt 10 kg")),
    ("PROD-WM-TOS-02", "Toshiba 12 kg top-load washer", "Máy giặt Toshiba Inverter lồng đứng 12 kg", "WASHING_MACHINE",
     "Toshiba", 7_790_000, 10_190_000, 24, "Thái Lan", False, _washer("AW-DK1300KV(MK)", 12, "Top load", True),
     [("VAR-TOS-12-GR", "WM-TOS-12", "Grey", 11)],
     "Lồng đứng 12 kg dùng động cơ Inverter, vận hành êm.",
     ("Động cơ Inverter", "Lồng giặt 12 kg", "Giặt bọt khí")),
    ("PROD-WM-TOS-03", "Toshiba 9.5 kg front-load washer", "Máy giặt Toshiba Inverter lồng ngang 9.5 kg",
     "WASHING_MACHINE", "Toshiba", 8_090_000, 8_340_000, 24, "Trung Quốc", False,
     _washer("TW-T21BU105UWV(MG)", 9.5, "Front load", True),
     [("VAR-TOS-95-GR", "WM-TOS-95", "Grey", 7)],
     "Lồng ngang 9.5 kg giá vừa phải, có chế độ giặt nước nóng.",
     ("Động cơ Inverter", "Giặt nước nóng", "Lồng giặt 9.5 kg")),
    # ------------------------------------------------------------------ air conditioners
    ("PROD-AC-PAN-01", "Panasonic 1.0 HP Inverter air conditioner", "Máy lạnh Panasonic Inverter 1 HP",
     "AIR_CONDITIONER", "Panasonic", 12_990_000, None, 12, "Malaysia", True, _ac("CU/CS-PU9AKH-8", 9000, air_purifier="nanoe-G"),
     [("VAR-PAN-AC10", "AC-PAN-10", "White", 17)],
     "Máy lạnh 1 HP cho phòng dưới 15 m², lọc bụi mịn nanoe-G.",
     ("Inverter tiết kiệm điện", "Lọc bụi mịn nanoe-G", "Kèm 3 m ống đồng tiêu chuẩn")),
    ("PROD-AC-PAN-02", "Panasonic 1.5 HP Inverter air conditioner", "Máy lạnh Panasonic Inverter 1.5 HP",
     "AIR_CONDITIONER", "Panasonic", 17_690_000, 19_790_000, 12, "Malaysia", False,
     _ac("CU/CS-XU12BKH-8", 12000, air_purifier="nanoe X"),
     [("VAR-PAN-AC15", "AC-PAN-15", "White", 9)],
     "Máy lạnh cao cấp 1.5 HP, nanoe X ức chế vi khuẩn và khử mùi.",
     ("Công nghệ nanoe X", "Inverter tiết kiệm điện", "Điều khiển qua ứng dụng")),
    ("PROD-AC-PAN-03", "Panasonic 2.0 HP Inverter air conditioner", "Máy lạnh Panasonic Inverter 2 HP",
     "AIR_CONDITIONER", "Panasonic", 22_790_000, 24_990_000, 12, "Malaysia", False,
     _ac("CU/CS-PU18CKH-8D", 18000, air_purifier="nanoe-G"),
     [("VAR-PAN-AC20", "AC-PAN-20", "White", 6)],
     "Máy lạnh 2 HP cho phòng khách 20 đến 30 m².",
     ("Công suất 18.000 BTU", "Lọc bụi mịn nanoe-G", "Inverter tiết kiệm điện")),
    ("PROD-AC-PAN-04", "Panasonic 2.5 HP Inverter air conditioner", "Máy lạnh Panasonic Inverter 2.5 HP",
     "AIR_CONDITIONER", "Panasonic", 28_990_000, 29_490_000, 12, "Malaysia", False,
     _ac("CU/CS-PU24CKH-8D", 24000, air_purifier="nanoe-G"),
     [("VAR-PAN-AC25", "AC-PAN-25", "White", 4)],
     "Máy lạnh 2.5 HP cho phòng rộng 30 đến 40 m².",
     ("Công suất 24.000 BTU", "Lọc bụi mịn nanoe-G", "Làm lạnh nhanh")),
    ("PROD-AC-SAM-01", "Samsung 1.0 HP WindFree air conditioner", "Máy lạnh Samsung WindFree Inverter 1 HP",
     "AIR_CONDITIONER", "Samsung", 10_930_000, 12_790_000, 24, "Thái Lan", False, _ac("AR10CYFAAWKNSV", 9000, wind_free=True),
     [("VAR-SAM-AC10", "AC-SAM-10", "White", 2)],
     "Làm mát không gió thổi thẳng, dễ chịu khi ngủ.",
     ("Làm lạnh không gió WindFree", "Digital Inverter", "Điều khiển qua SmartThings")),
    ("PROD-AC-SAM-02", "Samsung 1.5 HP WindFree air conditioner", "Máy lạnh Samsung WindFree Inverter 1.5 HP",
     "AIR_CONDITIONER", "Samsung", 12_820_000, 14_290_000, 24, "Thái Lan", False, _ac("AR13CYFAAWKNSV", 12000, wind_free=True),
     [("VAR-SAM-AC15", "AC-SAM-15", "White", 8)],
     "WindFree 1.5 HP cho phòng 15 đến 20 m², hơi lạnh tỏa đều.",
     ("Làm lạnh không gió WindFree", "Digital Inverter", "Kết nối Wi-Fi")),
    ("PROD-AC-SAM-03", "Samsung 2.0 HP Inverter air conditioner", "Máy lạnh Samsung Inverter 2 HP",
     "AIR_CONDITIONER", "Samsung", 21_390_000, 24_290_000, 24, "Thái Lan", False, _ac("AR70H18D1CWNSV", 18000),
     [("VAR-SAM-AC20", "AC-SAM-20", "White", 6)],
     "Máy lạnh 2 HP làm lạnh nhanh cho phòng khách.",
     ("Công suất 18.000 BTU", "Digital Inverter", "Làm lạnh nhanh Fast Cooling")),
    ("PROD-AC-SAM-04", "Samsung 2.5 HP Inverter air conditioner", "Máy lạnh Samsung Inverter 2.5 HP",
     "AIR_CONDITIONER", "Samsung", 31_990_000, 33_990_000, 24, "Thái Lan", False, _ac("AR70H24D1CWNSV", 24000),
     [("VAR-SAM-AC25", "AC-SAM-25", "White", 3)],
     "Máy lạnh 2.5 HP cho không gian 30 đến 40 m².",
     ("Công suất 24.000 BTU", "Digital Inverter", "Kết nối Wi-Fi")),
    ("PROD-AC-LG-02", "LG 1.0 HP Dual Inverter air conditioner", "Máy lạnh LG Dual Inverter 1 HP",
     "AIR_CONDITIONER", "LG", 10_790_000, 11_590_000, 24, "Thái Lan", False, _ac("IEC09M2", 9000),
     [("VAR-LG-AC10", "AC-LG-10", "White", 15)],
     "Dual Inverter 1 HP cho phòng ngủ, vận hành êm.",
     ("Máy nén Dual Inverter", "Làm lạnh nhanh", "Phù hợp phòng dưới 15 m²")),
    ("PROD-AC-LG-01", "LG 1.5 HP Dual Inverter air conditioner", "Máy lạnh LG Dual Inverter 1.5 HP",
     "AIR_CONDITIONER", "LG", 11_490_000, 14_190_000, 24, "Thái Lan", True, _ac("IEC12M2", 12000),
     [("VAR-LG-AC15", "AC-LG-15", "White", 12)],
     "Dual Inverter 1.5 HP làm lạnh nhanh, tiết kiệm điện.",
     ("Máy nén Dual Inverter", "Làm lạnh nhanh", "Phù hợp phòng 15 đến 20 m²")),
    ("PROD-AC-LG-03", "LG 2.0 HP Dual Inverter air conditioner", "Máy lạnh LG Dual Inverter 2 HP",
     "AIR_CONDITIONER", "LG", 22_390_000, 25_190_000, 24, "Thái Lan", False, _ac("IDC18M2", 18000),
     [("VAR-LG-AC20", "AC-LG-20", "White", 5)],
     "Dual Inverter 2 HP có lọc không khí, hợp phòng khách.",
     ("Máy nén Dual Inverter", "Lọc bụi mịn", "Công suất 18.000 BTU")),
    ("PROD-AC-LG-04", "LG 2.5 HP Inverter air conditioner", "Máy lạnh LG Inverter 2.5 HP",
     "AIR_CONDITIONER", "LG", 19_990_000, 21_790_000, 24, "Thái Lan", False, _ac("IFC24M1", 24000),
     [("VAR-LG-AC25", "AC-LG-25", "White", 4)],
     "Máy lạnh 2.5 HP cho phòng rộng, giá hợp lý trong tầm công suất.",
     ("Công suất 24.000 BTU", "Máy nén Inverter", "Làm lạnh nhanh")),
    ("PROD-AC-TOS-02", "Toshiba 1.0 HP Inverter air conditioner", "Máy lạnh Toshiba Inverter 1 HP",
     "AIR_CONDITIONER", "Toshiba", 9_890_000, 10_990_000, 24, "Thái Lan", False, _ac("RAS-H10P2KCVG-V", 9000),
     [("VAR-TOS-AC10", "AC-TOS-10", "White", 14)],
     "Máy lạnh Inverter 1 HP giá tốt cho phòng ngủ.",
     ("Hybrid Inverter", "Tự làm sạch dàn lạnh", "Phù hợp phòng dưới 15 m²")),
    ("PROD-AC-TOS-03", "Toshiba 1.5 HP Inverter air conditioner", "Máy lạnh Toshiba Inverter 1.5 HP",
     "AIR_CONDITIONER", "Toshiba", 12_290_000, 13_290_000, 24, "Thái Lan", False, _ac("RAS-H13P2KCVG-V", 12000),
     [("VAR-TOS-AC15", "AC-TOS-15", "White", 10)],
     "Máy lạnh Inverter 1.5 HP cho phòng 15 đến 20 m².",
     ("Hybrid Inverter", "Tự làm sạch dàn lạnh", "Chế độ ngủ êm")),
    ("PROD-AC-TOS-01", "Toshiba 2.0 HP Inverter air conditioner", "Máy lạnh Toshiba Inverter 2 HP",
     "AIR_CONDITIONER", "Toshiba", 17_890_000, 18_990_000, 24, "Thái Lan", False, _ac("RAS-H18P2KCVG-V", 18000),
     [("VAR-TOS-AC20", "AC-TOS-20", "White", 0)],
     "Máy lạnh Inverter 2 HP cho phòng khách 20 đến 30 m².",
     ("Công suất 18.000 BTU", "Hybrid Inverter", "Tự làm sạch dàn lạnh")),
    # ------------------------------------------------------------------ kitchen
    ("PROD-KT-PAN-01", "Panasonic 23L grill microwave", "Lò vi sóng có nướng Panasonic 23 lít", "KITCHEN",
     "Panasonic", 3_600_000, None, 12, "Trung Quốc", False,
     {"model": "NN-GT35NBYUE", "capacity_l": 23, "power_w": 800, "grill": True},
     [("VAR-PAN-MW23", "MW-PAN-23", "Black", 18)],
     "Lò vi sóng 23 lít có nướng, hâm và nướng trong một máy.",
     ("Hâm, rã đông và nướng", "Thực đơn tự động", "Khóa trẻ em")),
    ("PROD-KT-SAM-01", "Samsung 30L grill microwave", "Lò vi sóng có nướng Samsung 30 lít", "KITCHEN",
     "Samsung", 3_490_000, 4_010_000, 12, "Malaysia", False,
     {"model": "MG30T5018CK/SV", "capacity_l": 30, "power_w": 900, "grill": True},
     [("VAR-SAM-MW30", "MW-SAM-30", "Black", 16)],
     "Lò 30 lít rộng, nướng được gà nguyên con.",
     ("Dung tích 30 lít", "Lòng lò tráng men dễ lau", "Chế độ nướng")),
    ("PROD-KT-SAM-02", "Samsung 23L microwave", "Lò vi sóng Samsung 23 lít", "KITCHEN",
     "Samsung", 1_590_000, 2_440_000, 12, "Malaysia", False,
     {"model": "MS23K3513AS/SV-N", "capacity_l": 23, "power_w": 800, "grill": False},
     [("VAR-SAM-MW23", "MW-SAM-23", "Silver", 25)],
     "Lò vi sóng cơ bản 23 lít để hâm nóng và rã đông nhanh.",
     ("Hâm và rã đông", "Lòng lò tráng men", "Giá dễ tiếp cận")),
    ("PROD-KT-TOS-02", "Toshiba 20L microwave", "Lò vi sóng Toshiba 20 lít", "KITCHEN",
     "Toshiba", 1_690_000, 1_990_000, 12, "Trung Quốc", False,
     {"model": "MWP-MM20P", "capacity_l": 20, "power_w": 700, "grill": False},
     [("VAR-TOS-MW20-WH", "MW-TOS-20", "White", 14), ("VAR-TOS-MW20-BK", "MW-TOS-20-BK", "Black", 8)],
     "Lò vi sóng nhỏ gọn 20 lít, núm vặn dễ dùng.",
     ("Núm vặn cơ", "5 mức công suất", "Hai màu trắng và đen")),
    ("PROD-KT-ELX-03", "Electrolux 23L grill microwave", "Lò vi sóng có nướng Electrolux 23 lít", "KITCHEN",
     "Electrolux", 2_640_000, 2_990_000, 12, "Trung Quốc", False,
     {"model": "EMG23K22B", "capacity_l": 23, "power_w": 800, "grill": True},
     [("VAR-ELX-MW23", "MW-ELX-23", "Black", 12)],
     "Lò 23 lít có nướng, bảng điều khiển điện tử.",
     ("Chức năng nướng", "Bảng điều khiển điện tử", "Rã đông theo trọng lượng")),
    ("PROD-KT-ELX-02", "Electrolux 5L air fryer", "Nồi chiên không dầu Electrolux 5 lít", "KITCHEN",
     "Electrolux", 3_525_000, None, 12, "Trung Quốc", True,
     {"model": "E6AF1-520K", "capacity_l": 5, "power_w": 1750},
     [("VAR-ELX-AF50", "AF-ELX-50", "Black", 40)],
     "Nồi chiên 5 lít cho gia đình 3 đến 5 người, giỏ chống dính tháo rời.",
     ("Dung tích 5 lít", "Chương trình nấu cài sẵn", "Giỏ chống dính tháo rời")),
    ("PROD-KT-ELX-04", "Electrolux 3L air fryer", "Nồi chiên không dầu Electrolux 3 lít", "KITCHEN",
     "Electrolux", 1_390_000, 2_248_000, 12, "Trung Quốc", False,
     {"model": "E6AF1-220K", "capacity_l": 3, "power_w": 1350},
     [("VAR-ELX-AF30", "AF-ELX-30", "Black", 30)],
     "Nồi chiên 3 lít cho 1 đến 2 người, gọn trên bàn bếp.",
     ("Dung tích 3 lít", "Hẹn giờ và chỉnh nhiệt", "Dễ vệ sinh")),
    ("PROD-KT-TOS-03", "Toshiba 7.4L air fryer", "Nồi chiên không dầu Toshiba 7.4 lít", "KITCHEN",
     "Toshiba", 2_790_000, 3_093_000, 12, "Trung Quốc", False,
     {"model": "AF-74CS2SRVN(B)", "capacity_l": 7.4},
     [("VAR-TOS-AF74", "AF-TOS-74", "Black", 20)],
     "Nồi chiên 7.4 lít có cửa kính, xem được thức ăn khi chiên.",
     ("Dung tích 7.4 lít", "Cửa kính quan sát", "Bảng điều khiển cảm ứng")),
    ("PROD-KT-TOS-01", "Toshiba 1.8L rice cooker", "Nồi cơm điện tử Toshiba 1.8 lít", "KITCHEN",
     "Toshiba", 2_840_000, 2_990_000, 12, "Trung Quốc", False,
     {"model": "RC-18DR2PV(K)", "capacity_l": 1.8, "power_w": 780},
     [("VAR-TOS-RC18", "RC-TOS-18", "Silver", 55)],
     "Nồi cơm điện tử 1.8 lít cho gia đình 4 đến 6 người.",
     ("Nhiều chế độ nấu", "Lòng nồi chống dính", "Hẹn giờ nấu")),
    ("PROD-KT-TOS-04", "Toshiba 1.5L induction rice cooker", "Nồi cơm điện cao tần Toshiba 1.5 lít", "KITCHEN",
     "Toshiba", 3_790_000, 4_390_000, 12, "Trung Quốc", False,
     {"model": "RC-15IP1UVN(K)", "capacity_l": 1.5, "power_w": 1300, "induction": True},
     [("VAR-TOS-RC15", "RC-TOS-15", "Black", 12)],
     "Nồi cao tần 1.5 lít nấu chín đều từ mọi phía.",
     ("Gia nhiệt cao tần IH", "Lòng nồi dày", "Nhiều chế độ nấu")),
    ("PROD-KT-PAN-02", "Panasonic 1.8L rice cooker", "Nồi cơm điện Panasonic 1.8 lít", "KITCHEN",
     "Panasonic", 2_360_000, None, 12, "Trung Quốc", False,
     {"model": "SR-DL184WRA", "capacity_l": 1.8, "power_w": 810},
     [("VAR-PAN-RC18", "RC-PAN-18", "White", 24)],
     "Nồi cơm 1.8 lít dễ dùng, giữ ấm lâu.",
     ("Lòng nồi chống dính", "Giữ ấm tự động", "Thiết kế đơn giản")),
    ("PROD-KT-PAN-03", "Panasonic 1.5L induction rice cooker", "Nồi cơm điện cao tần Panasonic 1.5 lít", "KITCHEN",
     "Panasonic", 4_620_000, None, 12, "Trung Quốc", False,
     {"model": "SR-HN151KRA", "capacity_l": 1.5, "power_w": 1180, "induction": True},
     [("VAR-PAN-RC15", "RC-PAN-15", "Black", 9)],
     "Nồi cao tần 1.5 lít, cơm dẻo và chín đều.",
     ("Gia nhiệt cao tần IH", "Nhiều chế độ nấu", "Hẹn giờ nấu")),
    ("PROD-KT-ELX-01", "Electrolux double induction hob", "Bếp từ đôi Electrolux lắp âm", "KITCHEN",
     "Electrolux", 5_990_000, 7_990_000, 24, "Trung Quốc", False,
     {"model": "EHI7252BF", "zones": 2, "power_w": 5000, "child_lock": True, "installation": "Built-in"},
     [("VAR-ELX-IH02", "IH-ELX-02", "Black", 7)],
     "Bếp từ đôi lắp âm mặt kính 73 cm, hai vùng nấu độc lập.",
     ("Hai vùng nấu độc lập", "Khóa trẻ em và hẹn giờ", "Cần khảo sát vị trí lắp âm")),
    ("PROD-KT-ELX-05", "Electrolux single induction cooker", "Bếp từ đơn Electrolux", "KITCHEN",
     "Electrolux", 2_220_000, 2_340_000, 12, "Trung Quốc", False,
     {"model": "ETD42SKR", "zones": 1, "power_w": 2100, "installation": "Freestanding"},
     [("VAR-ELX-IH01", "IH-ELX-01", "Black", 18)],
     "Bếp từ đơn đặt bàn, tiện nấu lẩu hoặc dùng cho phòng trọ.",
     ("Công suất 2100 W", "Đặt bàn, không cần lắp", "Mặt kính dễ lau")),
    ("PROD-KT-TOS-05", "Toshiba single induction cooker", "Bếp từ đơn Toshiba", "KITCHEN",
     "Toshiba", 2_180_000, 2_290_000, 12, "Trung Quốc", False,
     {"model": "IC-20S1PV", "zones": 1, "power_w": 2000, "installation": "Freestanding"},
     [("VAR-TOS-IH01", "IH-TOS-01", "Black", 15)],
     "Bếp từ đơn 2000 W, nhiều chế độ nấu cài sẵn.",
     ("Công suất 2000 W", "Chế độ nấu cài sẵn", "Khóa an toàn")),
]  # fmt: skip

_SIZE_FIELD = {"TV_AV": ("screen_size_in", "screen", " inch"), "REFRIGERATOR": ("capacity_l", "storage", " L"),
               "WASHING_MACHINE": ("capacity_kg", "storage", " kg"), "KITCHEN": ("capacity_l", "storage", " L")}  # fmt: skip

PRODUCTS: list[dict[str, Any]] = []
VARIANTS: list[dict[str, Any]] = []
for _pid, _name, _vi, _cat, _brand, _price, _list, _warranty, _origin, _featured, _specs, _variants, *_ in _CATALOGUE:
    PRODUCTS.append(
        {
            "product_id": _pid,
            "product_name": _name,
            "category": _cat,
            "brand": _brand,
            "base_price": _price,
            "warranty_months": _warranty,
            "specifications_json": _specs,
        }
    )
    _key, _field, _unit = _SIZE_FIELD.get(_cat, ("", "", ""))
    _size = f"{_specs[_key]:g}{_unit}" if _key in _specs else None
    for _vid, _sku, _color, _stock in _variants:
        VARIANTS.append(
            {
                "variant_id": _vid,
                "product_id": _pid,
                "sku": _sku,
                "color": _color,
                "storage_capacity": _size if _field == "storage" else None,
                "screen_size": _size if _field == "screen" else None,
                "price": _price,
                "stock_quantity": _stock,
            }
        )

# product_id → (short description, list price, origin, featured, highlights); the three base products first
_CONTENT: dict[str, tuple[str, int | None, str, bool, tuple[str, ...]]] = {
    "PROD-TV-SAM-01": ("Mini LED 55 inch sáng và tương phản cao, hệ điều hành Tizen.", 14_900_000, "Việt Nam", True,
                       ("Đèn nền Mini LED", "HDR10+ tương phản động", "Điều khiển giọng nói tiếng Việt", "Lắp chân đế miễn phí")),
    "PROD-TV-LG-01": ("OLED 55 inch đen tuyệt đối, Dolby Vision cho phim ảnh chuẩn rạp.", 35_190_000, "Indonesia", True,
                      ("Điểm ảnh tự phát sáng OLED", "Dolby Vision và Dolby Atmos", "webOS với Magic Remote", "Bảo hành tại nhà 24 tháng")),
    "PROD-WM-PAN-01": ("Lồng ngang 9 kg Inverter, vắt 1400 vòng/phút, giặt sạch sâu.", 11_290_000, "Việt Nam", True,
                       ("Động cơ Inverter bền bỉ", "Lồng giặt 9 kg cho gia đình 4 đến 5 người", "Đấu nối ống cấp thoát nước miễn phí")),
    **{row[0]: (row[12], row[6], row[8], row[9], row[13]) for row in _CATALOGUE},
}  # fmt: skip

# Vietnamese storefront names. The bot keeps the English product_name for English calls.
DISPLAY_NAMES: dict[str, str] = {
    "PROD-TV-SAM-01": "Smart Tivi Samsung Mini LED 4K 55 inch",
    "PROD-TV-LG-01": "Smart Tivi LG OLED 4K 55 inch",
    "PROD-WM-PAN-01": "Máy giặt Panasonic Inverter lồng ngang 9 kg",
    **{row[0]: row[2] for row in _CATALOGUE},
}

_ALL_PRODUCT_NAMES = {row["product_id"]: row["product_name"] for row in [*seed.PRODUCTS, *PRODUCTS]}
PRODUCT_CONTENT: list[dict[str, Any]] = [
    {
        "product_id": product_id,
        "display_name": DISPLAY_NAMES[product_id],
        "short_description": short,
        "description": (
            f"{DISPLAY_NAMES[product_id]}. {short} Sản phẩm chính hãng, hóa đơn đầy đủ, "
            "bảo hành theo chính sách của hãng và hỗ trợ sau bán hàng qua tổng đài VoxCare."
        ),
        "highlights_json": list(highlights),
        "origin_country": origin,
        "list_price": list_price,
        "listing_status": "active",
        "featured": featured,
        "updated_at": ANCHOR_UTC - timedelta(days=20),
    }
    for product_id, (short, list_price, origin, featured, highlights) in _CONTENT.items()
]

CUSTOMERS: list[dict[str, Any]] = [
    {"customer_id": f"CUST-00{n}", "full_name": name, "phone_number": f"+8490000000{n}", "email": email,
     "default_address": address, "created_at": ANCHOR_UTC - timedelta(days=200 - n * 20)}
    for n, name, email, address in (
        (3, "Đặng Quốc Bảo", "bao.dang@example.com", "12 Trần Hưng Đạo, Phường Bến Thành, TP. Hồ Chí Minh"),
        (4, "Ngô Thị Mai", "mai.ngo@example.com", "88 Nguyễn Văn Linh, Phường Tân Mỹ, TP. Hồ Chí Minh"),
        (5, "Bùi Gia Huy", None, "27 Kim Mã, Phường Giảng Võ, Hà Nội"),
        (6, "Hoàng Thanh Trúc", "truc.hoang@example.com", "5 Bạch Đằng, Phường Hải Châu, TP. Đà Nẵng"),
        (7, "Vũ Đình Long", None, "210 Võ Văn Ngân, Phường Thủ Đức, TP. Hồ Chí Minh"),
        (8, "Trịnh Khánh Linh", "linh.trinh@example.com", "63 Phan Xích Long, Phường Cầu Kiệu, TP. Hồ Chí Minh"),
    )
]  # fmt: skip

PROMOTIONS: list[dict[str, Any]] = [
    {"promotion_id": pid, "voucher_code": code, "campaign_name": name, "category": category,
     "min_order_value": minimum, "discount_cap": cap, "valid_from": date(2026, 10, 1), "valid_to": date(2027, 3, 31),
     "is_fictional": True}
    for pid, code, name, category, minimum, cap in (
        ("PROMO-2026-FRIDGE", "VOXCOOL_700K", "Mát lạnh cuối năm", "REFRIGERATOR", 12_000_000, 700_000),
        ("PROMO-2026-WASH", "VOXWASH_400K", "Giặt sạch nhà xinh", "WASHING_MACHINE", 8_000_000, 400_000),
        ("PROMO-2026-AC", "VOXAIR_500K", "Đón gió mới", "AIR_CONDITIONER", 10_000_000, 500_000),
        ("PROMO-2026-KITCHEN", "VOXBEP_150K", "Bếp vui mỗi ngày", "KITCHEN", 2_000_000, 150_000),
    )
]  # fmt: skip

# ----------------------------------------------------------------------------- orders in every status

_PRICE = {row["sku"]: row for row in [*seed.VARIANTS, *VARIANTS]}
_CUSTOMER = {row["customer_id"]: row for row in CUSTOMERS}
_DRIVERS = (("Lâm Văn Phúc", "+8493***21"), ("Đoàn Minh Trí", "+8497***88"), ("Hồ Sỹ Nam", "+8498***13"))

# code, customer, status, payment method, [(sku, qty)], days before the anchor, options
_ORDER_SPECS: list[tuple[str, str, str, str, list[tuple[str, int]], int, dict[str, Any]]] = [
    ("ORD-3001", "CUST-003", "pending_confirmation", "COD", [("RC-TOS-18", 1), ("AF-ELX-50", 1)], 0, {}),
    ("ORD-3002", "CUST-004", "pending_confirmation", "VNPAY_QR", [("RF-SAM-345", 1)], 0, {"unpaid": True}),
    ("ORD-3003", "CUST-005", "confirmed", "VNPAY_QR", [("AC-PAN-10", 2)], 1, {"install": "Pending", "voucher": ("VOXAIR_500K", 500_000)}),
    ("ORD-3004", "CUST-006", "processing", "CREDIT_CARD", [("TV-LG-65", 1), ("SB-SAM-31", 1)], 1, {"voucher": ("VOXCOM_500K", 500_000)}),
    ("ORD-3005", "CUST-003", "processing", "COD", [("WM-ELX-10", 1)], 2, {"install": "Pending"}),
    ("ORD-3006", "CUST-007", "ready_for_pickup", "DOMESTIC_ATM", [("RF-LG-374", 1)], 2, {}),
    ("ORD-3007", "CUST-008", "shipped", "CREDIT_CARD", [("WM-LG-10", 1)], 3, {"carrier": "J&T", "install": "Assigned"}),
    ("ORD-3008", "CUST-004", "out_for_delivery", "COD", [("MW-PAN-23", 1), ("RC-TOS-18", 1)], 3, {"carrier": "GHTK"}),
    ("ORD-3009", "CUST-005", "delivered", "VNPAY_QR", [("TV-SAM-43", 1)], 6, {"carrier": "GHN", "review": (5, "Giao nhanh, hình ảnh đẹp.")}),
    ("ORD-3010", "CUST-006", "delivered", "COD", [("AC-LG-15", 1)], 8, {"carrier": "ViettelPost", "install": "Completed", "review": (4, "Máy chạy êm, thợ lắp cẩn thận.")}),
    ("ORD-3011", "CUST-007", "delivered", "CREDIT_CARD", [("RF-PAN-417", 1)], 10, {"carrier": "GHN", "review": (5, "Ngăn Prime Fresh rất tiện.")}),
    ("ORD-3012", "CUST-008", "delivery_failed", "COD", [("WM-TOS-10", 1)], 4, {"carrier": "SPX"}),
    ("ORD-3013", "CUST-003", "return_requested", "CREDIT_CARD", [("IH-ELX-02", 1)], 9, {"carrier": "GHN", "return": "approved"}),
    ("ORD-3014", "CUST-004", "returned", "VNPAY_QR", [("TV-TOS-50", 1)], 14, {"carrier": "GHTK", "return": "refunded"}),
    ("ORD-3015", "CUST-005", "cancelled", "COD", [("WM-SAM-95", 1)], 5, {"cancel": "changed_mind"}),
    ("ORD-3016", "CUST-006", "cancelled", "VNPAY_QR", [("RF-TOS-240", 1)], 7, {"cancel": "found_better_price", "refund": "REFUND_PENDING"}),
    ("ORD-3017", "CUST-007", "cancelled", "COD", [("AC-SAM-10", 1)], 11, {"cancel": "delivery_too_slow"}),
    ("ORD-3018", "CUST-008", "cancelled", "CREDIT_CARD", [("MW-SAM-30", 1)], 12, {"cancel": "ordered_by_mistake", "refund": "REFUNDED"}),
    ("ORD-3019", "CUST-003", "delivered", "DOMESTIC_ATM", [("TV-SAM-65", 1)], 12, {"carrier": "GHN", "install": "Completed", "review": (5, "Xem bóng đá rất đã.")}),
    ("ORD-3020", "CUST-005", "delivered", "COD", [("AF-ELX-50", 2)], 13, {"carrier": "J&T", "review": (3, "Hộp hơi móp nhưng máy dùng tốt."), "return": "requested"}),
    # Older delivered orders, so the reports have a normal base of completed sales.
    ("ORD-3021", "CUST-004", "delivered", "CREDIT_CARD", [("TV-LG-43", 1)], 16, {"carrier": "GHN", "review": (5, "Hình ảnh nét, cài ứng dụng dễ.")}),
    ("ORD-3022", "CUST-006", "delivered", "COD", [("RF-TOS-338", 1)], 17, {"carrier": "ViettelPost", "review": (4, "Tủ chạy êm, ngăn đá rộng.")}),
    ("ORD-3023", "CUST-008", "delivered", "VNPAY_QR", [("AC-SAM-15", 1)], 18, {"carrier": "GHN", "install": "Completed", "review": (5, "Không bị gió thổi thẳng, ngủ rất dễ chịu.")}),
    ("ORD-3024", "CUST-003", "delivered", "COD", [("MW-TOS-20", 1), ("IH-TOS-01", 1)], 19, {"carrier": "GHTK"}),
    ("ORD-3025", "CUST-007", "delivered", "CREDIT_CARD", [("WM-SAM-12", 1)], 21, {"carrier": "J&T", "install": "Completed", "review": (5, "Sấy khô thật, khỏi phải phơi.")}),
    ("ORD-3026", "CUST-005", "delivered", "DOMESTIC_ATM", [("RF-SAM-285", 1)], 22, {"carrier": "GHN"}),
    ("ORD-3027", "CUST-004", "delivered", "COD", [("AF-ELX-30", 1)], 24, {"carrier": "SPX", "review": (4, "Nhỏ gọn, chiên khoai giòn.")}),
    ("ORD-3028", "CUST-006", "delivered", "VNPAY_QR", [("TV-SAM-75", 1), ("SB-SAM-21", 1)], 25, {"carrier": "GHN", "install": "Completed", "review": (5, "Màn to, màu đẹp, thợ treo tường gọn gàng.")}),
    ("ORD-3029", "CUST-008", "delivered", "COD", [("RC-PAN-18", 1)], 27, {"carrier": "GHTK", "review": (5, "Cơm chín đều, dễ vệ sinh.")}),
    ("ORD-3030", "CUST-003", "delivered", "CREDIT_CARD", [("AC-TOS-15", 2)], 28, {"carrier": "ViettelPost", "install": "Completed", "review": (4, "Lạnh nhanh, lắp đúng hẹn.")}),
    ("ORD-3031", "CUST-007", "delivered", "COD", [("WM-TOS-12", 1)], 30, {"carrier": "J&T", "install": "Completed"}),
    ("ORD-3032", "CUST-005", "delivered", "VNPAY_QR", [("RF-LG-315", 1)], 31, {"carrier": "GHN", "review": (5, "Tiết kiệm điện, đúng như mô tả.")}),
    ("ORD-3033", "CUST-004", "delivered", "CREDIT_CARD", [("TV-TOS-55", 1)], 33, {"carrier": "GHN", "review": (4, "Giá tốt so với màn QLED.")}),
    ("ORD-3034", "CUST-006", "delivered", "COD", [("MW-SAM-23", 1), ("RC-TOS-15", 1)], 35, {"carrier": "SPX"}),
    ("ORD-3035", "CUST-008", "delivered", "DOMESTIC_ATM", [("WM-ELX-13", 1)], 37, {"carrier": "ViettelPost", "install": "Completed", "review": (5, "Giặt sạch, máy rất êm.")}),
    ("ORD-3036", "CUST-003", "delivered", "VNPAY_QR", [("AC-LG-10", 1)], 39, {"carrier": "GHN", "install": "Completed"}),
    ("ORD-3037", "CUST-007", "delivered", "COD", [("AF-TOS-74", 1)], 41, {"carrier": "GHTK", "review": (4, "Cửa kính tiện xem đồ ăn.")}),
    ("ORD-3038", "CUST-005", "delivered", "CREDIT_CARD", [("RF-PAN-306", 1)], 43, {"carrier": "J&T"}),
    ("ORD-3039", "CUST-004", "delivered", "COD", [("TV-TOS-32", 1)], 45, {"carrier": "GHTK", "review": (5, "Vừa phòng ngủ, giao nhanh.")}),
    ("ORD-3040", "CUST-006", "delivered", "VNPAY_QR", [("WM-PAN-82", 1)], 47, {"carrier": "GHN", "install": "Completed"}),
    ("ORD-3041", "CUST-008", "delivered", "CREDIT_CARD", [("SB-SAM-31", 1)], 50, {"carrier": "GHN", "review": (5, "Lời thoại rõ hẳn, bass chắc.")}),
    ("ORD-3042", "CUST-003", "delivered", "COD", [("MW-ELX-23", 1)], 52, {"carrier": "SPX"}),
    ("ORD-3043", "CUST-007", "delivered", "DOMESTIC_ATM", [("AC-PAN-15", 1)], 55, {"carrier": "ViettelPost", "install": "Completed", "review": (5, "Máy êm, không khí trong phòng dễ chịu hơn.")}),
    ("ORD-3044", "CUST-005", "delivered", "COD", [("IH-ELX-01", 1)], 58, {"carrier": "GHTK", "review": (4, "Nấu lẩu tiện, mặt kính dễ lau.")}),
]  # fmt: skip

# Return flow: the customer's request waits at "requested" (order stays delivered); the order moves to
# return_requested when staff approve it. status → (reason, detail, decided_by, decision_note)
_RETURN_INFO: dict[str, tuple[str, str, str | None, str | None]] = {
    "requested": ("damaged_in_transit", "Hộp bị móp, vỏ nồi trầy xước khi nhận hàng.", None, None),
    "approved": ("defect", "Một vùng nấu không nhận nồi.", "STF-005", "Đã duyệt, chờ đơn vị vận chuyển thu hồi hàng."),
    "refunded": ("wrong_item", "Giao nhầm kích cỡ màn hình.", "STF-005", "Đã nhận hàng hoàn, hoàn tiền qua VNPAY."),
}

_DISPATCHED = {"shipped", "out_for_delivery", "delivered", "delivery_failed", "return_requested", "returned"}
_SHIPMENT_STATUS = {
    "shipped": "in_transit",
    "out_for_delivery": "out_for_delivery",
    "delivered": "delivered",
    "delivery_failed": "delivery_failed",
    "return_requested": "delivered",
    "returned": "returned",
}

ORDERS: list[dict[str, Any]] = []
ORDER_ITEMS: list[dict[str, Any]] = []
ORDER_EXTRAS: list[dict[str, Any]] = []
SHIPMENTS: list[dict[str, Any]] = []
SHIPMENT_EVENTS: list[dict[str, Any]] = []
INSTALLATIONS: list[dict[str, Any]] = []
PAYMENTS: list[dict[str, Any]] = []
RETURNS: list[dict[str, Any]] = []
REVIEWS: list[dict[str, Any]] = []


def _event(shipment_id: str, n: int, when: datetime, kind: str, location: str, text: str) -> dict[str, Any]:
    return {
        "event_id": f"EVT-{shipment_id[5:]}-{n}",
        "shipment_id": shipment_id,
        "event_time": when,
        "event_type": kind,
        "location": location,
        "description": text,
    }


def _build_orders() -> None:
    for index, (code, customer_id, status, method, lines, days, opt) in enumerate(_ORDER_SPECS):
        customer = _CUSTOMER[customer_id]
        number = code[4:]
        order_id = order_id_for(code)
        created = ANCHOR_UTC - timedelta(days=days, hours=1 + index % 5, minutes=7 * index % 60)
        subtotal = 0
        for line_no, (sku, quantity) in enumerate(lines, start=1):
            variant = _PRICE[sku]
            price = int(variant["price"])
            subtotal += price * quantity
            ORDER_ITEMS.append(
                {
                    "item_id": f"ITEM-{number}-{line_no}",
                    "order_id": order_id,
                    "variant_id": variant["variant_id"],
                    "product_name": _ALL_PRODUCT_NAMES[variant["product_id"]],
                    "sku": sku,
                    "quantity": quantity,
                    "unit_price": price,
                    "total_price": price * quantity,
                }
            )
        voucher_code, discount = opt.get("voucher", (None, 0))
        total = subtotal - discount
        prepaid = method != "COD"
        if opt.get("refund"):
            payment_status = opt["refund"]
        elif opt.get("return") == "refunded":
            payment_status = "REFUNDED"
        elif opt.get("unpaid") or (not prepaid and status not in {"delivered", "return_requested"}):
            payment_status = "UNPAID"
        else:
            payment_status = "PAID"
        updated = created + timedelta(hours=min(days * 24, 30) or 0)
        ORDERS.append(
            {
                "order_id": order_id,
                "order_code": code,
                "customer_id": customer_id,
                "status": status,
                "payment_method": method,
                "payment_status": payment_status,
                "total_amount": total,
                "shipping_address": customer["default_address"],
                "requested_delivery_time": None,
                "requested_delivery_window_end": None,
                "estimated_delivery_date": (created + timedelta(days=3)).date() if status in _DISPATCHED else None,
                "version": 1 + list(_SHIPMENT_STATUS).index(status) if status in _SHIPMENT_STATUS else 1,
                "created_at": created,
                "updated_at": updated,
            }
        )
        cancelled = opt.get("cancel")
        ORDER_EXTRAS.append(
            {
                "order_id": order_id,
                "channel": "web",
                "recipient_name": customer["full_name"],
                "recipient_phone": customer["phone_number"],
                "subtotal": subtotal,
                "shipping_fee": 0,
                "discount_amount": discount,
                "voucher_code": voucher_code,
                "need_installation": bool(opt.get("install")),
                "customer_note": None,
                "cancel_reason": cancelled,
                "cancel_note": None,
                "cancelled_by": f"customer:{customer_id}" if cancelled else None,
                "cancelled_at": created + timedelta(hours=5) if cancelled else None,
                "delivery_attempts": 1 if status == "delivery_failed" else 0,
                "delivery_zone": "inner",
                "fee_breakdown_json": {"base": 0, "distance": 0, "stairs": 0},
            }
        )
        if prepaid and not opt.get("unpaid"):
            PAYMENTS.append(
                {
                    "txn_id": f"PAY-{number}-1",
                    "order_id": order_id,
                    "method": method,
                    "kind": "charge",
                    "amount": total,
                    "status": "succeeded",
                    "provider_ref": f"SIM-{method[:4]}-{number}",
                    "created_at": created + timedelta(minutes=3),
                    "updated_at": created + timedelta(minutes=4),
                }
            )
            if payment_status in {"REFUND_PENDING", "REFUNDED"}:
                PAYMENTS.append(
                    {
                        "txn_id": f"PAY-{number}-2",
                        "order_id": order_id,
                        "method": method,
                        "kind": "refund",
                        "amount": total,
                        "status": "succeeded" if payment_status == "REFUNDED" else "pending",
                        "provider_ref": None,
                        "created_at": created + timedelta(hours=6),
                        "updated_at": created + timedelta(hours=6),
                    }
                )
        if status in _DISPATCHED:
            shipment_id = f"SHIP-{number}"
            carrier = opt.get("carrier", "GHN")
            driver = _DRIVERS[index % len(_DRIVERS)]
            picked = created + timedelta(hours=20)
            events = [
                _event(
                    shipment_id,
                    1,
                    picked,
                    "ORIGIN_PICKUP",
                    HUB,
                    "Carrier collected the package from the fulfilment centre",
                )
            ]
            if status != "shipped":
                events.append(
                    _event(
                        shipment_id,
                        2,
                        picked + timedelta(hours=9),
                        "HUB_DEPARTURE",
                        "Regional Sorting Hub",
                        "Package forwarded to the local delivery station",
                    )
                )
                events.append(
                    _event(
                        shipment_id,
                        3,
                        picked + timedelta(hours=22),
                        "OUT_FOR_DELIVERY",
                        "Local delivery station",
                        "Courier is on the way to the customer",
                    )
                )
            if status in {"delivered", "return_requested", "returned"}:
                events.append(
                    _event(
                        shipment_id,
                        4,
                        picked + timedelta(hours=26),
                        "DELIVERED",
                        "Customer address",
                        "Delivered to the customer",
                    )
                )
            if status == "delivery_failed":
                events.append(
                    _event(
                        shipment_id,
                        4,
                        picked + timedelta(hours=26),
                        "FAILED_ATTEMPT",
                        "Customer address",
                        "Courier could not reach the customer",
                    )
                )
            if status == "returned":
                events.append(
                    _event(
                        shipment_id,
                        5,
                        picked + timedelta(days=4),
                        "RETURNED_TO_SENDER",
                        HUB,
                        "Parcel returned to VoxCom",
                    )
                )
            SHIPMENT_EVENTS.extend(events)
            SHIPMENTS.append(
                {
                    "shipment_id": shipment_id,
                    "order_id": order_id,
                    "tracking_code": f"{carrier.replace('&', '').upper()[:4]}-VN-{int(number) * 271 % 900000 + 100000}",
                    "carrier_name": carrier,
                    "status": _SHIPMENT_STATUS[status],
                    "driver_name": driver[0],
                    "driver_phone_masked": driver[1],
                    "origin_hub": HUB,
                    "destination_address": customer["default_address"],
                    "current_location": events[-1]["location"],
                    "last_update_time": events[-1]["event_time"],
                }
            )
        if opt.get("install"):
            INSTALLATIONS.append(
                {
                    "installation_id": f"INST-{number}",
                    "order_id": order_id,
                    "scheduled_date": (created + timedelta(days=4)).date(),
                    "time_slot": ("08:00-11:00", "13:00-16:00", "14:00-17:00")[index % 3],
                    "technician_name": None if opt["install"] == "Pending" else "Đỗ Minh Khoa",
                    "status": opt["install"],
                    "notes": "Lắp đặt tiêu chuẩn",
                }
            )
        if opt.get("return"):
            RETURNS.append(
                {
                    "return_id": f"RET-{number}",
                    "order_id": order_id,
                    "customer_id": customer_id,
                    "order_item_id": f"ITEM-{number}-1",
                    "reason_code": _RETURN_INFO[opt["return"]][0],
                    "detail": _RETURN_INFO[opt["return"]][1],
                    "status": opt["return"],
                    "decided_by": _RETURN_INFO[opt["return"]][2],
                    "decision_note": _RETURN_INFO[opt["return"]][3],
                    "created_at": created + timedelta(days=5),
                    "updated_at": created + timedelta(days=6),
                }
            )
        if opt.get("review"):
            rating, comment = opt["review"]
            REVIEWS.append(
                {
                    "review_id": f"REV-{number}",
                    "product_id": _PRICE[lines[0][0]]["product_id"],
                    "customer_id": customer_id,
                    "order_id": order_id,
                    "rating": rating,
                    "comment": comment,
                    "created_at": created + timedelta(days=4),
                }
            )


_build_orders()

# ----------------------------------------------------------------------------- call-center samples


def _ticket(n: int, customer: str, order: str | None, channel: str, reason: str, priority: str, status: str,
            subject: str, summary: str, minutes_ago: int, **extra: Any) -> dict[str, Any]:  # fmt: skip
    created = ANCHOR_UTC - timedelta(minutes=minutes_ago)
    sla = {"URGENT": 5, "HIGH": 15, "NORMAL": 30}[priority]
    return {
        "ticket_id": f"TICK-CS-{n}",
        "handoff_id": f"HND-{created:%Y%m%d}-{created:%H%M}-{n}" if channel == "voice" else None,
        "session_id": f"SES-DEMO-{n}" if channel == "voice" else None,
        "customer_id": customer,
        "order_code": order,
        "channel": channel,
        "trigger_reason": reason,
        "priority": priority,
        "status": status,
        "subject": subject,
        "assigned_to": extra.get("assigned_to"),
        "context_json": {
            "ai_summary": summary,
            "verbatim_transcript": extra.get("transcript", []),
            "symptom_history": extra.get("symptoms", []),
            "recommendation": extra.get("recommendation", ""),
        },
        "created_at": created,
        "sla_due_at": created + timedelta(minutes=sla),
        "first_response_at": created + timedelta(minutes=extra["responded"]) if "responded" in extra else None,
        "resolved_at": created + timedelta(minutes=extra["resolved"]) if "resolved" in extra else None,
        "disposition": extra.get("disposition"),
        "resolution_note": extra.get("note"),
        "callback_at": None,
        "csat": extra.get("csat"),
    }


TICKETS: list[dict[str, Any]] = [
    _ticket(7101, "CUST-008", "ORD-3012", "voice", "COMPLEX_EXCEPTION", "HIGH", "queued",
            "Giao hàng thất bại, khách muốn hẹn lại",
            "Khách cho biết shipper không gọi trước khi báo giao thất bại đơn ORD-3012 và muốn hẹn lại lịch giao.", 9,
            transcript=[{"role": "user", "text": "Shipper báo giao máy giặt không thành công mà không hề gọi cho tôi."},
                        {"role": "assistant", "text": "Đơn ORD-3012 đang ghi nhận một lần giao không thành công. Tôi không tự đặt lại lịch với hãng vận chuyển được, nên đã chuyển yêu cầu của anh/chị cho nhân viên hỗ trợ."},
                        {"role": "user", "text": "Vậy nhờ bên em gọi lại cho tôi sớm nhé."}],
            recommendation="Liên hệ SPX giao lại; xác nhận với khách số điện thoại nhận hàng."),
    _ticket(7102, "CUST-003", "ORD-3013", "voice", "CUSTOMER_REQUESTED_ESCALATION", "NORMAL", "queued",
            "Bếp từ lỗi một vùng nấu, hỏi đổi mới",
            "Khách hỏi bếp từ đơn ORD-3013 có được đổi mới 1 đổi 1 không; một vùng nấu không nhận nồi.", 21,
            transcript=[{"role": "user", "text": "Bếp từ nhà tôi có một vùng nấu không chạy. Tôi đổi cái mới được không?"},
                        {"role": "assistant", "text": "Theo mục 4.1, để đổi mới cần kỹ thuật viên xác nhận lỗi nhà sản xuất trong 30 ngày kể từ ngày nhận hàng. Tôi đã ghi nhận yêu cầu để nhân viên hỗ trợ đặt lịch kiểm tra."}],
            symptoms=[{"turn": 1, "symptom": "một vùng nấu không nhận nồi"}],
            recommendation="Đặt lịch kỹ thuật viên kiểm tra; hàng giao 8 ngày trước nên vẫn trong hạn 30 ngày."),
    _ticket(7103, "CUST-006", "ORD-3016", "web", "REFUND_STATUS", "NORMAL", "assigned",
            "Hỏi tiến độ hoàn tiền đơn đã hủy", "Khách hỏi khi nào nhận lại tiền VNPAY cho đơn ORD-3016 đã hủy.", 55,
            assigned_to="STF-003", responded=6),
    _ticket(7090, "CUST-005", "ORD-3009", "voice", "LOW_CONFIDENCE_THRESHOLD", "NORMAL", "resolved",
            "Hỏi gắn TV lên tường", "Khách hỏi chi phí treo tường TV 43 inch; trợ lý không có bảng giá vật tư phụ để báo.", 1500,
            transcript=[{"role": "user", "text": "Treo cái TV 43 inch lên tường thì tốn thêm bao nhiêu?"},
                        {"role": "assistant", "text": "Giá giá treo và vật tư phụ phụ thuộc loại tường nên tôi chưa báo chính xác được. Tôi chuyển anh/chị sang nhân viên để báo giá cụ thể."}],
            assigned_to="STF-003", responded=4, resolved=19, disposition="resolved_first_contact",
            note="Đã gửi bảng giá vật tư phụ và đặt lịch khảo sát.", csat=5),
    _ticket(7091, "CUST-007", "ORD-3017", "voice", "CUSTOMER_REQUESTED_ESCALATION", "HIGH", "resolved",
            "Phàn nàn giao chậm, đã hủy đơn", "Khách không hài lòng với thời gian giao máy lạnh dự kiến và đã hủy đơn.", 2900,
            transcript=[{"role": "user", "text": "Máy lạnh đặt mấy hôm rồi mà vẫn hẹn tuần sau mới giao, chậm quá."},
                        {"role": "assistant", "text": "Tôi rất tiếc về sự chậm trễ. Đơn ORD-3017 dự kiến giao trong khung giờ đã báo. Anh/chị muốn tôi chuyển sang nhân viên để ghi nhận phản ánh không?"},
                        {"role": "user", "text": "Có, và tôi muốn hủy đơn luôn."}],
            assigned_to="STF-004", responded=11, resolved=38, disposition="complaint_logged",
            note="Xin lỗi khách, ghi nhận phản ánh về thời gian giao khu vực Thủ Đức.", csat=3),
    _ticket(7092, "CUST-004", "ORD-3014", "web", "RETURN_REQUEST", "NORMAL", "resolved",
            "Giao nhầm kích cỡ TV", "Khách nhận TV 50 inch thay vì 55 inch đã đặt, yêu cầu trả hàng hoàn tiền.", 8200,
            assigned_to="STF-004", responded=14, resolved=95, disposition="return_created",
            note="Tạo yêu cầu trả hàng RET-3014, VoxCom chịu phí thu hồi.", csat=4),
]  # fmt: skip

TICKET_MESSAGES: list[dict[str, Any]] = [
    {"message_id": "MSG-7103-1", "ticket_id": "TICK-CS-7103", "sender_kind": "customer", "sender_id": "CUST-006",
     "body": "Tôi hủy đơn ORD-3016 từ tuần trước, khi nào tiền về tài khoản?", "created_at": ANCHOR_UTC - timedelta(minutes=55)},
    {"message_id": "MSG-7103-2", "ticket_id": "TICK-CS-7103", "sender_kind": "agent", "sender_id": "STF-003",
     "body": "Chào chị, em đã chuyển yêu cầu hoàn tiền cho bộ phận kế toán. Em sẽ cập nhật ngay khi lệnh hoàn được gửi sang VNPAY.",
     "created_at": ANCHOR_UTC - timedelta(minutes=49)},
]  # fmt: skip

STAFF_ACTIVITY: list[dict[str, Any]] = [
    {"activity_id": f"ACT-SEED-{n}", "staff_id": staff, "role": "agent", "action": action, "entity_type": "ticket",
     "entity_id": ticket, "ticket_id": ticket, "order_code": order, "outcome": "SUCCESS", "detail_json": detail,
     "activity_at": ANCHOR_UTC - timedelta(minutes=minutes)}
    for n, staff, action, ticket, order, detail, minutes in (
        (1, "STF-004", "TICKET_ACCEPTED", "TICK-CS-7092", "ORD-3014", {}, 8186),
        (2, "STF-004", "TICKET_RESOLVED", "TICK-CS-7092", "ORD-3014", {"disposition": "return_created"}, 8105),
        (3, "STF-004", "TICKET_ACCEPTED", "TICK-CS-7091", "ORD-3017", {}, 2889),
        (4, "STF-004", "TICKET_RESOLVED", "TICK-CS-7091", "ORD-3017", {"disposition": "complaint_logged"}, 2862),
        (5, "STF-003", "TICKET_ACCEPTED", "TICK-CS-7090", "ORD-3009", {}, 1496),
        (6, "STF-003", "TICKET_RESOLVED", "TICK-CS-7090", "ORD-3009", {"disposition": "resolved_first_contact"}, 1481),
        (7, "STF-003", "TICKET_ACCEPTED", "TICK-CS-7103", "ORD-3016", {}, 49),
    )
]  # fmt: skip

# Insert order respects the foreign keys. Applied with ON CONFLICT DO NOTHING (PostgreSQL) / by primary key (memory).
FULL_TABLES: tuple[tuple[str, list[dict[str, Any]]], ...] = (
    ("customer", CUSTOMERS),
    ("product", PRODUCTS),
    ("product_variant", VARIANTS),
    ("product_content", PRODUCT_CONTENT),
    ("promotion", PROMOTIONS),
    ("orders", ORDERS),
    ("order_item", ORDER_ITEMS),
    ("order_extra", ORDER_EXTRAS),
    ("payment_txn", PAYMENTS),
    ("shipment", SHIPMENTS),
    ("shipment_event", SHIPMENT_EVENTS),
    ("installation", INSTALLATIONS),
    ("return_request", RETURNS),
    ("product_review", REVIEWS),
    ("support_ticket", TICKETS),
    ("ticket_message", TICKET_MESSAGES),
    ("staff_activity", STAFF_ACTIVITY),
)

OPS_TABLE_NAMES: tuple[str, ...] = (
    "ops_meta",
    "product_content",
    "order_extra",
    "payment_txn",
    "inventory_movement",
    "return_request",
    "product_review",
    "staff_user",
    "role_permission",
    "customer_credential",
    "support_ticket",
    "ticket_message",
    "qa_review",
    "staff_activity",
)


def full_tables() -> tuple[tuple[str, list[dict[str, Any]]], ...]:
    """``FULL_TABLES`` plus the employees its history refers to.

    The sample tickets, returns and activity log name the demo employees. With ``VOXCOM_DEMO_ACCOUNTS=off``
    those accounts are not created, yet the rows still need them (foreign keys on PostgreSQL). They are then
    seeded disabled with an unusable password hash: they show as the authors of the sample history and
    nobody can sign in as them.
    """
    if demo_accounts_enabled():
        return FULL_TABLES
    created = ANCHOR_UTC - timedelta(days=120)
    authors = [
        {
            "staff_id": account["staff_id"],
            "username": account["username"],
            "full_name": account["full_name"],
            "role": account["role"],
            "password_hash": "!",  # never verifies; an administrator sets a password before enabling
            "status": "disabled",
            "presence": "offline",
            "must_change_password": True,
            "created_at": created,
            "last_login_at": None,
        }
        for account in DEMO_STAFF
        if account["username"] != "admin"
    ]
    return (("staff_user", authors), *FULL_TABLES)


__all__ = [
    "DEFAULT_ROLE_PERMISSIONS",
    "DEMO_CUSTOMER_LOGINS",
    "DEMO_CUSTOMER_PASSWORD",
    "DEMO_STAFF",
    "DISPLAY_NAMES",
    "FULL_TABLES",
    "LOCKED_ADMIN_PERMISSIONS",
    "OPS_TABLE_NAMES",
    "PERMISSIONS",
    "ROLES",
    "base_tables",
    "customer_login_tables",
    "demo_accounts_enabled",
    "full_tables",
]
