"""An English gloss of a Vietnamese caller turn, for the rule layer and the offline planner.

The deterministic layers (:mod:`voxcare.session.intents`, :mod:`voxcare.providers.keyword`, the guards) match
English. A Vietnamese call keeps the caller's own words for history, the transcript and the model; the rules read
this gloss instead: known phrases become the English the rules expect ("đơn hàng ORD-1002 ở đâu" -> "order
ORD-1002 where"), spoken order codes become ``ORD-####`` ("ô rờ đê một không không hai"), codes, numbers and
brand names are kept, and every other Vietnamese word is dropped. It is a keyword gloss, not a translation
(implementation choice): the model, when configured, answers from the caller's own words.
"""

from __future__ import annotations

import re
import unicodedata

_DIGIT_WORDS = {
    "không": "0", "linh": "0", "lẻ": "0",
    "một": "1", "mốt": "1",
    "hai": "2",
    "ba": "3",
    "bốn": "4", "tư": "4",
    "năm": "5", "lăm": "5",
    "sáu": "6",
    "bảy": "7", "bẩy": "7",
    "tám": "8",
    "chín": "9",
    # unmarked spelling (typed without diacritics)
    "khong": "0", "le": "0", "mot": "1", "bon": "4", "nam": "5", "lam": "5", "sau": "6", "bay": "7", "tam": "8",
    "chin": "9",
}  # fmt: skip
_ZERO_PARTICLE = frozenset({"không", "khong"})  # also the question particle that ends a turn
_DIGIT_TOKEN = re.compile(r"[\s,.-]*(\d|[^\W\d_]+)", re.UNICODE)
# "ô rờ đê" (how ORD is read aloud), "o r d", "ord"; or "đơn (hàng) (số|là)" / "mã đơn (hàng) (số|là)".
_VI_CODE_PREFIX = re.compile(
    r"(?<!\w)(?:(?:ô|o|ồ)\s*(?:rờ|rơ|r|rô)\s*(?:đê|đe|dê|d|đờ)|ord"
    r"|(?P<order>(?:(?:mã|ma)\s+)?(?:đơn|don)(?:\s+(?:hàng|hang))?(?:\s+(?:số|so|là|la|mã|ma))?))(?!\w)",
    re.IGNORECASE,
)


def _spoken_code_digits(text: str, start: int) -> tuple[str, int] | None:
    """Exactly four digits (spoken one by one, or written) from ``start``; a fifth digit means it is not a code.

    A trailing "không" after the four digits is the question particle ("... một không không hai không?").
    """
    digits, pos = "", start
    while len(digits) < 4:
        match = _DIGIT_TOKEN.match(text, pos)
        if match is None:
            return None
        token = match.group(1).lower()
        if token.isdigit():
            digits += token
        elif token in _DIGIT_WORDS:
            digits += _DIGIT_WORDS[token]
        else:
            return None
        pos = match.end()
    following = _DIGIT_TOKEN.match(text, pos)
    if following is not None:
        word = following.group(1).lower()
        if word.isdigit() or (word in _DIGIT_WORDS and word not in _ZERO_PARTICLE):
            return None
        if word in _ZERO_PARTICLE:
            after = _DIGIT_TOKEN.match(text, following.end())
            if after is not None and (after.group(1).isdigit() or after.group(1).lower() in _DIGIT_WORDS):
                return None
    return digits, pos


_NUMBER_WORD = re.compile(r"[\s,.-]*([^\W\d_]+)", re.UNICODE)
_THOUSAND = frozenset({"nghìn", "ngàn", "nghin", "ngan"})
_HUNDRED = frozenset({"trăm", "tram"})
_TENS = frozenset({"mươi", "muoi"})
_ODD = frozenset({"lẻ", "linh", "le"})


def _spoken_code_number(text: str, start: int) -> tuple[str, int] | None:
    """Four digits read as one number ("một nghìn lẻ hai" -> 1002, "hai nghìn không trăm mười lăm" -> 2015).

    Callers read codes this way as often as digit by digit (scenario VA7, 2026-11-22); 1000 to 9999 only.
    """
    words: list[tuple[str, int]] = []
    pos = start
    while len(words) < 8 and (match := _NUMBER_WORD.match(text, pos)):
        words.append((match.group(1).lower(), match.end()))
        pos = match.end()

    def word(i: int) -> str:
        return words[i][0] if i < len(words) else ""

    def digit(i: int) -> int | None:
        value = _DIGIT_WORDS.get(word(i))
        return None if value is None or word(i) in _ODD else int(value)

    thousands = digit(0)
    if not thousands or word(1) not in _THOUSAND:
        return None
    value, i = thousands * 1000, 2
    if digit(i) is not None and word(i + 1) in _HUNDRED:
        value, i = value + digit(i) * 100, i + 2
    if word(i) in _ODD and digit(i + 1) is not None:
        value, i = value + digit(i + 1), i + 2
    elif word(i) == "mười":
        value, i = value + 10, i + 1
        if digit(i) is not None and word(i) not in _ZERO_PARTICLE:
            value, i = value + digit(i), i + 1
    elif digit(i) and word(i + 1) in _TENS:
        value, i = value + digit(i) * 10, i + 2
        if digit(i) is not None and word(i) not in _ZERO_PARTICLE:
            value, i = value + digit(i), i + 1
    if word(i) in _THOUSAND | _HUNDRED | _TENS | {"đồng", "dong", "đ", "vnd"}:  # a sum of money, not a code
        return None
    return f"{value:04d}", words[i - 1][1]


def normalize_vietnamese_order_codes(text: str) -> tuple[str, tuple[str, ...]]:
    """Rewrite spoken order codes in Vietnamese to ``ORD-####``.

    "đơn hàng một không không hai" -> "đơn hàng ORD-1002".
    """
    parts: list[str] = []
    codes: list[str] = []
    pos = 0
    for prefix in _VI_CODE_PREFIX.finditer(text):
        if prefix.start() < pos:
            continue
        # a written code right after the prefix is already fine ("đơn hàng ORD-1002")
        if re.match(r"\s*ORD-\d{4}", text[prefix.end() :], re.IGNORECASE):
            continue
        spoken = _spoken_code_digits(text, prefix.end()) or _spoken_code_number(text, prefix.end())
        if spoken is None:
            continue
        digits, end = spoken
        code = f"ORD-{digits}"
        parts.append(text[pos : prefix.start()])
        parts.append(f"{prefix.group('order')} {code}" if prefix.group("order") else code)
        codes.append(code)
        pos = end
    if not codes:
        return text, ()
    parts.append(text[pos:])
    return "".join(parts), tuple(codes)


# Phrase -> English the rules read. Longer phrases win over shorter ones (the regex is built longest first).
_PHRASES: dict[str, str] = {
    # greetings, politeness, closing
    "xin chào": "hello", "chào bạn": "hello", "chào em": "hello", "chào anh": "hello", "chào chị": "hello",
    "chào": "hello", "alô": "hello", "alo": "hello", "a lô": "hello",
    # "may I ask": politeness only; a stray "i" in front of the question spoils the policy search
    "cho tôi hỏi": "", "cho em hỏi": "", "cho mình hỏi": "", "cho hỏi": "", "cho tớ hỏi": "",
    "tôi muốn hỏi": "", "em muốn hỏi": "", "mình muốn hỏi": "", "tôi hỏi chút": "", "hỏi chút": "",
    "cảm ơn": "thank you", "cám ơn": "thank you", "cảm ơn nhiều": "thank you very much",
    "tạm biệt": "goodbye", "chào tạm biệt": "goodbye",
    "vậy thôi": "that's all", "thế thôi": "that's all", "hết rồi": "that's all", "vậy là đủ": "that's all",
    "không còn gì": "nothing else", "không cần gì thêm": "nothing else", "không có gì thêm": "nothing else",
    # orders and delivery
    "đơn hàng": "order", "mã đơn hàng": "order", "mã đơn": "order", "đơn của tôi": "my order",
    "đơn hàng của tôi": "my order", "các đơn": "my orders", "những đơn": "my orders",
    "đơn trước": "previous orders", "đơn cũ": "previous orders", "lịch sử mua hàng": "purchase history",
    "lịch sử": "history", "đã mua": "bought", "mua trước đây": "bought before",
    "ở đâu": "where is", "đâu rồi": "where is", "đến đâu rồi": "where is",
    "khi nào": "when", "bao giờ": "when", "lúc nào": "when", "mấy giờ": "what time",
    "theo dõi": "track", "kiểm tra": "check", "tra cứu": "check", "trạng thái": "status", "tình trạng": "status",
    "giao hàng": "delivery", "giao": "deliver", "được giao": "delivered", "nhận hàng": "receive the delivery",
    "nhận được": "received", "chưa nhận được": "not received", "vận chuyển": "shipping",
    "phí giao hàng": "delivery fee", "phí vận chuyển": "shipping fee", "phí ship": "shipping fee",
    "miễn phí": "free", "phí": "fee", "cầu thang": "stairs",
    "hủy đơn": "cancel the order", "huỷ đơn": "cancel the order", "hủy": "cancel", "huỷ": "cancel",
    "khôi phục": "reinstate", "đặt lại": "reinstate",
    "đổi lịch": "reschedule", "đổi ngày giao": "reschedule the delivery", "dời lịch": "reschedule",
    "dời ngày": "reschedule", "dời": "move", "lùi": "move",
    "đổi địa chỉ": "change the address", "thay đổi địa chỉ": "change the address", "sửa địa chỉ": "change the address",
    "địa chỉ mới là": "my new address is", "địa chỉ mới": "new address", "địa chỉ": "address",
    # returns, refunds, warranty, repair
    "đổi trả": "return", "trả hàng": "return", "trả lại": "return", "hoàn tiền": "refund",
    "hoàn lại tiền": "refund", "lấy lại tiền": "money back", "đổi sang": "exchange for", "đổi máy": "exchange",
    "đổi mới": "exchange for a new one", "một đổi một": "one-for-one", "1 đổi 1": "one-for-one",
    "bảo hành": "warranty", "sửa chữa": "repair", "sửa": "repair", "kỹ thuật viên": "technician",
    "thợ": "technician", "hỏng": "broken", "bị hỏng": "broken", "hư": "broken", "bị hư": "broken",
    "không hoạt động": "not working", "không chạy": "not working", "lỗi": "faulty",
    "đổi ý": "changed my mind", "không thích": "don't like it", "không muốn nữa": "no longer want",
    "trầy": "scratched", "trầy xước": "scratched", "xước": "scratched", "móp": "dented", "bể": "broken",
    "hộp bị rách": "box torn", "hộp bị móp": "box dented",
    "không lên nguồn": "won't turn on", "không bật được": "won't turn on", "không mở được": "won't turn on",
    "không lên": "won't turn on", "mất nguồn": "no power", "không có hình": "no picture",
    "mất hình": "no picture", "màn hình đen": "black screen", "không có tiếng": "no sound",
    "mất tiếng": "no sound", "rò nước": "leak", "rỉ nước": "leak", "chảy nước": "leak", "rò rỉ": "leak",
    "không lạnh": "not cooling", "không mát": "not cooling", "kém lạnh": "not cooling",
    "nhấp nháy": "flickering", "chớp": "flickering", "không xả nước": "won't drain", "không thoát nước": "won't drain",
    "không vắt": "won't spin", "không quay": "won't spin", "kêu to": "loud noise", "tiếng ồn": "noise",
    "ồn": "noise", "kêu": "noise", "mã lỗi": "error code", "báo lỗi": "error code",
    # policies
    "chính sách": "policy", "quy định": "policy", "điều kiện": "conditions",
    "lắp đặt": "install", "lắp": "install", "treo tường": "wall mounting",
    "thanh toán": "payment methods", "trả góp": "installment payments", "chuyển khoản": "pay by bank transfer",
    "thẻ tín dụng": "pay by card", "bảo mật": "privacy", "dữ liệu cá nhân": "personal data",
    "thông tin cá nhân": "personal information", "bao lâu": "how long", "mất bao lâu": "take how long",
    "bao nhiêu ngày": "how many days", "bao nhiêu tiền": "how much", "bao nhiêu": "how much",
    "giá bao nhiêu": "price how much", "có được không": "can i", "được không": "can i",
    "tôi có thể": "can i", "có thể": "can", "cho phép": "allowed", "là robot": "are you a robot",
    "là máy": "are you a machine", "là người thật": "are you a real person",
    # vouchers
    "khuyến mãi": "promotions", "khuyến mại": "promotions", "mã giảm giá": "voucher", "giảm giá": "discount",
    "voucher": "voucher", "ưu đãi": "offers", "đang có": "available", "hiện có": "available",
    # products and buying
    "tivi": "TV", "ti vi": "TV", "tv": "TV", "truyền hình": "TV", "tủ lạnh": "fridge", "máy giặt": "washing machine",
    "điều hòa": "air conditioner", "điều hoà": "air conditioner", "máy lạnh": "air conditioner",
    "lò vi sóng": "microwave", "lò nướng": "oven", "sản phẩm": "products", "mẫu": "model", "dòng": "model",
    "so sánh": "compare", "khác nhau": "difference", "khác gì": "difference", "với": "versus",
    "giá": "price", "rẻ": "cheap", "rẻ nhất": "cheapest", "dưới": "under", "tầm": "around", "khoảng": "around",
    "triệu": "million", "nghìn": "thousand", "ngàn": "thousand", "inch": "inch", "in": "inch",
    "thông tin": "information", "tư vấn": "information", "tìm": "looking for", "loại nào": "which options",
    "có những": "which", "có loại": "which models", "có loại nào": "which models", "bán": "sell",
    "mua": "buy", "đặt mua": "place an order", "đặt hàng": "place an order", "lên đơn": "place an order",
    "thêm vào giỏ": "add to cart", "tôi muốn mua": "i want to buy", "muốn mua": "want to buy",
    "lấy cái": "i'll take", "lấy cái này": "i'll take it", "lấy cái đó": "i'll take it", "mua cái": "buy",
    # people. "nhân viên" alone is a member of staff ("nhân viên giao hàng" is the courier); only asking to meet,
    # talk to or be put through to one is a request for a person (comprehension review 2026-11-18).
    "nhân viên": "staff", "tổng đài viên": "a representative", "tư vấn viên": "a representative",
    "người thật": "speak to a real person", "người hỗ trợ": "a representative", "quản lý": "supervisor",
    "gặp người": "speak to a person", "nói chuyện với người": "speak to a person", "chuyển máy": "connect me",
    "gặp nhân viên": "speak to an agent", "gặp tổng đài viên": "speak to an agent",
    "gặp tư vấn viên": "speak to an agent",
    "gặp người thật": "speak to a real person", "gặp quản lý": "speak to a supervisor",
    "gặp người phụ trách": "speak to a supervisor", "nói chuyện với nhân viên": "speak to an agent",
    "nói chuyện với": "speak to", "nói chuyện": "talk", "kết nối với nhân viên": "connect me to an agent",
    "chuyển cho nhân viên": "connect me to an agent", "chuyển sang nhân viên": "connect me to an agent",
    "chuyển máy cho nhân viên": "connect me to an agent", "kết nối": "connect",
    "nhân viên tư vấn": "a representative", "nhân viên hỗ trợ": "a representative",
    "nhân viên chăm sóc khách hàng": "a representative", "nhân viên cskh": "a representative",
    "chăm sóc khách hàng": "customer care",
    "nhân viên giao hàng": "the delivery staff", "nhân viên giao": "the delivery staff",
    "người giao hàng": "the delivery staff", "shipper": "the delivery staff", "anh giao hàng": "the delivery staff",
    "anh shipper": "the delivery staff", "lắp đặt luôn": "install it too", "lắp luôn": "install it too",
    "nhân viên lắp đặt": "technician", "nhân viên kỹ thuật": "technician", "nhân viên bảo hành": "technician",
    "thợ lắp đặt": "technician", "thợ lắp": "technician",
    # time
    "sang": "to", "qua": "to", "hôm nay": "today", "ngày mai": "tomorrow", "ngày kia": "the day after tomorrow",
    "tuần sau": "next week",
    "tuần tới": "next week", "thứ hai": "monday", "thứ ba": "tuesday", "thứ tư": "wednesday",
    "thứ năm": "thursday", "thứ sáu": "friday", "thứ bảy": "saturday", "chủ nhật": "sunday",
    "buổi sáng": "morning", "buổi chiều": "afternoon", "buổi tối": "evening",
    # pronouns that the rules rely on
    "tôi": "i", "mình": "i", "em": "i", "của tôi": "my", "của mình": "my", "của em": "my",
    "muốn": "want to", "cần": "need", "giúp": "help", "hỗ trợ": "help",
    "nó": "it", "cái này": "this one", "cái đó": "that one", "cái kia": "the other",
    "cái đầu tiên": "the first", "cái thứ hai": "the second", "cái rẻ hơn": "the cheaper",
    # --- realistic-call review 2026-11-17 ------------------------------------------------------------------------
    # thanks / goodbye said to the assistant ("cảm ơn em" read "thank you i" and missed the closing rules)
    "cảm ơn em": "thank you", "cảm ơn anh": "thank you", "cảm ơn chị": "thank you", "cảm ơn bạn": "thank you",
    "cảm ơn nhé": "thank you", "cảm ơn nha": "thank you", "cám ơn em": "thank you", "cám ơn nhé": "thank you",
    "cảm ơn em nhé": "thank you", "cảm ơn nhiều nhé": "thank you very much", "tạm biệt nhé": "goodbye",
    "tạm biệt em": "goodbye", "chào em nhé": "goodbye", "bye": "bye", "bai": "bye",
    # ending the call in words, and "đặt (hẹn) một cái <product>" for buying one (live log 2026-11-20: "kết thúc
    # cuộc trò chuyện ở đây" read "no need i want to"; "đặt hẹn một cái tủ lạnh mới" read "i want to fridge")
    "kết thúc cuộc trò chuyện": "end the call", "kết thúc cuộc gọi": "end the call",
    "kết thúc tại đây": "end the call", "kết thúc ở đây": "end the call", "dừng cuộc gọi": "end the call",
    "cúp máy": "end the call", "gác máy": "end the call",
    "đặt một cái": "buy", "đặt hẹn một cái": "buy", "đặt cái": "buy", "mua một cái": "buy",
    # choosing among the models just read out ("lấy cái thứ hai" read "i'll take monday")
    "lấy cái đầu tiên": "i'll take the first", "lấy cái thứ hai": "i'll take the second",
    "lấy cái thứ ba": "i'll take the third", "lấy cái rẻ nhất": "i'll take the cheapest",
    "cái thứ ba": "the third", "cái rẻ nhất": "the cheapest", "mẫu đầu tiên": "the first",
    "mẫu thứ hai": "the second", "mẫu thứ ba": "the third", "mẫu rẻ nhất": "the cheapest",
    # order follow-ups ("kiểm tra đơn hàng" with no code; "khi nào thì giao tới?")
    "kiểm tra đơn hàng": "check my order", "kiểm tra đơn": "check my order", "tra cứu đơn hàng": "check my order",
    "tra cứu đơn": "check my order", "xem đơn hàng": "check my order",
    "giao tới": "arrive", "giao đến": "arrive", "tới nơi": "arrive", "đến nơi": "arrive", "giao tới nơi": "arrive",
    "gồm những gì": "what items", "gồm gì": "what items", "có những món gì": "what items",
    "tổng cộng": "total", "tổng tiền": "total", "tổng": "total", "mã vận đơn": "tracking number",
    "vận đơn": "tracking number",
    # complaints
    "trễ": "late", "chậm": "late", "muộn": "late", "trễ hẹn": "late", "bực mình": "upset", "bực": "upset",
    "khó chịu": "upset", "tức là": "", "tức giận": "upset", "thất vọng": "disappointed", "khiếu nại": "complaint",
    "phàn nàn": "complaint", "quá tệ": "terrible", "tệ quá": "terrible", "tệ": "bad", "thái độ": "attitude",
    "thô lỗ": "rude", "hỗn láo": "rude", "hỗn": "rude", "láo": "rude", "chửi bới": "rude", "chửi": "rude",
    "quát": "rude", "mắng": "rude", "quấy rối": "complaint harassment", "sàm sỡ": "complaint harassment",
    # out of scope
    "thời tiết": "weather", "tin tức": "news", "bóng đá": "football", "xổ số": "lottery",
    "điện thoại": "phone", "điện thoại di động": "phone", "máy tính xách tay": "laptop", "máy tính": "computer",
    "xe máy": "motorbike", "quần áo": "clothes",
    # policy wording
    "là người hay là máy": "are you a robot", "là người hay máy": "are you a robot", "người hay máy": "are you a robot",
    "người thật hay máy": "are you a robot", "là người thật hay": "are you a robot", "là robot à": "are you a robot",
    "khuyến mãi gì": "what promotions", "khuyến mại gì": "what promotions", "ưu đãi gì": "what promotions",
    "chương trình khuyến mãi": "promotions", "mở cửa": "opening hours", "giờ mở cửa": "opening hours",
    "giờ làm việc": "business hours", "đóng cửa": "closing time",
    "mất phí": "fee", "tốn phí": "fee", "tính phí": "fee", "có mất phí không": "is there a fee",
    "có tính phí không": "is there a fee", "thanh toán khi nhận hàng": "cash on delivery",
    "trả tiền khi nhận hàng": "cash on delivery", "nhận hàng rồi trả tiền": "cash on delivery",
    "bên mình": "you", "bên em": "you", "bên bạn": "you", "bên shop": "you", "cửa hàng": "the store",
    "thì sao": "what about", "còn hàng": "in stock", "hết hàng": "out of stock",
    # TV faults ("không lên hình" read "won't turn on")
    "không lên hình": "no picture", "không hiện hình": "no picture", "không có hình ảnh": "no picture",
    "không lên tiếng": "no sound", "không ra tiếng": "no sound",
    # --- comprehension review 2026-11-18 (the same questions asked in Vietnamese and in English) ----------------------
    # refunds ("Bao lâu thì tôi nhận được tiền hoàn?" lost the refund; "mất bao lâu" is how long it takes)
    "tiền hoàn": "refund", "tiền hoàn lại": "refund", "tiền được hoàn": "refund", "trả lại tiền": "refund",
    "hoàn trả tiền": "refund", "hoàn trả": "refund", "nhận lại tiền": "get a refund", "được hoàn tiền": "get a refund",
    "tài khoản": "account", "tài khoản ngân hàng": "bank account", "mất mấy ngày": "take how many days",
    "mấy ngày": "how many days", "nếu": "if", "sau khi": "after", "trong vòng": "within",
    # paid? ("đã thanh toán chưa" read "payment methods")
    "đã thanh toán chưa": "has it been paid", "thanh toán chưa": "has it been paid",
    "đã trả tiền chưa": "has it been paid", "trả tiền chưa": "has it been paid", "đã thanh toán": "paid",
    "đã trả tiền": "paid", "phương thức thanh toán": "payment methods", "hình thức thanh toán": "payment methods",
    "thanh toán bằng": "pay by",
    # the order's status and contents ("giúp tôi" before a verb is politeness, not a request for help)
    "tình trạng đơn hàng": "my order status", "trạng thái đơn hàng": "my order status",
    "tình trạng đơn": "my order status", "trạng thái đơn": "my order status", "đơn hàng sao rồi": "my order status",
    "đơn hàng thế nào rồi": "my order status", "đơn của tôi sao rồi": "my order status",
    "giúp tôi": "", "giúp em": "", "giúp mình": "", "giúp anh": "", "giúp chị": "", "hộ tôi": "", "hộ em": "",
    "hộ mình": "", "giúp tôi với": "help me", "giúp em với": "help me", "giúp đỡ": "help",
    "gồm những sản phẩm gì": "what items are in the order", "gồm những sản phẩm nào": "what items are in the order",
    "gồm sản phẩm gì": "what items are in the order", "gồm những món gì": "what items are in the order",
    "gồm món gì": "what items are in the order", "gồm những mặt hàng gì": "what items are in the order",
    # which promotions ("chương trình khuyến mãi" won over "khuyến mãi gì")
    "chương trình khuyến mãi gì": "what promotions", "chương trình khuyến mại gì": "what promotions",
    "chương trình khuyến mãi nào": "which promotions", "chương trình ưu đãi gì": "what promotions",
    "chương trình ưu đãi nào": "which promotions", "khuyến mãi nào": "which promotions",
    "khuyến mại nào": "which promotions", "ưu đãi nào": "which promotions", "mã giảm giá nào": "any voucher",
    "có mã giảm giá nào": "any voucher", "giảm giá nào": "any discounts", "voucher nào": "any voucher",
    "có voucher nào": "any voucher", "mã khuyến mãi": "voucher", "mã ưu đãi": "voucher",
    # exchanges, returns for a reason that is not a fault
    "mẫu khác": "a different model", "loại khác": "a different model", "máy khác": "a different model",
    "model khác": "a different model", "sản phẩm khác": "a different product", "cái khác": "a different one",
    "không ưng": "don't like it", "không ưng ý": "don't like it", "không vừa ý": "don't like it",
    "không hài lòng": "unhappy", "không vừa chỗ": "doesn't fit", "không vừa": "doesn't fit",
    # handed to the carrier ("đã giao cho bên vận chuyển" read "deliver shipping": the shipping policy)
    "đã giao cho bên vận chuyển": "has shipped", "giao cho bên vận chuyển": "has shipped",
    "đã giao cho đơn vị vận chuyển": "has shipped", "giao cho đơn vị vận chuyển": "has shipped",
    "đã bàn giao cho bên vận chuyển": "has shipped", "đã gửi đi": "has shipped", "đã gửi hàng": "has shipped",
    "đã xuất kho": "has shipped", "bên vận chuyển": "the carrier", "đơn vị vận chuyển": "the carrier",
    "thế nào": "how", "như thế nào": "how", "ra sao": "how",
    "giao muộn": "delivered late", "giao trễ": "delivered late", "giao chậm": "delivered late",
    "muộn quá": "too late", "trễ quá": "too late", "chậm quá": "too late",
    # free-form questions (comprehension review 2026-11-18, second pass)
    "sọc màn hình": "lines on the screen", "màn hình bị sọc": "lines on the screen", "bị sọc": "lines on the screen",
    "sọc ngang": "lines on the screen", "sọc dọc": "lines on the screen", "bị sọc màn hình": "lines on the screen",
    "thì làm sao": "what should i do", "phải làm sao": "what should i do", "làm sao": "how", "mua về": "bought",
    "giao hàng tận nhà": "home delivery", "giao tận nhà": "home delivery", "tận nhà": "home delivery",
    "bao lâu thì nhận được hàng": "how long does delivery take", "nhận được hàng": "receive the delivery",
    "bao lâu thì nhận được": "how long does delivery take", "bao lâu thì giao": "how long does delivery take",
    "có giao hàng tận nhà": "do you offer home delivery", "có giao tận nhà": "do you offer home delivery",
    "có hỗ trợ trả góp": "do you offer installment payments", "có trả góp": "do you offer installment payments",
    "có được": "can i", "có cho": "do you allow", "có cho trả góp": "do you offer installment payments",
    "cho trả góp": "offer installment payments",
    "hỗ trợ trả góp": "offer installment payments",
    "mua trả góp": "buy with installment payments", "thanh toán bằng thẻ": "pay by card", "bằng thẻ": "by card",
    "quẹt thẻ": "pay by card", "thẻ": "card", "tiền mặt": "cash",
    "kiểm tra hàng": "inspect the goods", "kiểm hàng": "inspect the goods", "đồng kiểm": "inspect the goods",
    "trước khi nhận": "before paying for the delivery", "trước khi nhận hàng": "before paying for the delivery",
    "trước khi thanh toán": "before paying", "trước khi": "before", "xem hàng": "inspect the goods",
    "có mã giảm giá không": "any voucher", "có mã giảm giá": "any voucher", "có khuyến mãi không": "any promotions",
    "có khuyến mãi gì không": "any promotions", "có ưu đãi gì không": "any promotions",
    "có giảm giá không": "any discounts",
    "thôi không cần đâu": "no thanks that's all", "không cần đâu": "no thanks that's all",
    "thôi không cần": "no thanks that's all", "thôi khỏi": "no thanks that's all",
    "gia đình": "family", "tiết kiệm điện": "energy saving",
    "đổi được không": "can i exchange it", "có đổi được không": "can i exchange it", "được đổi": "exchange",
    "sản phẩm bị lỗi": "the product is defective", "sản phẩm lỗi": "the product is defective",
    "hàng bị lỗi": "the product is defective", "hàng lỗi": "the product is defective",
    "bị lỗi thì": "if it is faulty", "lỗi thì": "if it is faulty", "mất bao nhiêu ngày": "take how many days",
    "giảm giá không": "any discounts", "gì giảm giá": "any discounts", "nào giảm giá": "any discounts",
    "đang giảm giá": "on discount", "đang khuyến mãi": "on promotion",
    "không thấy giao": "not received", "chưa thấy giao": "not received", "chưa thấy hàng": "not received",
    "chưa thấy đâu": "not received", "mà chưa thấy": "but not received", "không thấy hàng": "not received",
    # scenario review 2026-11-18: questions the English set answers that the gloss left without their topic
    "yêu cầu bảo hành": "warranty claim", "yêu cầu sửa chữa": "repair request", "phiếu bảo hành": "warranty card",
    "treo tivi lên tường": "wall mounting the TV", "treo ti vi lên tường": "wall mounting the TV",
    "treo lên tường": "wall mounting", "treo tivi": "wall mounting the TV", "treo ti vi": "wall mounting the TV",
    "ống đồng": "copper pipe", "thêm ống đồng": "extra copper pipe", "dài thêm": "extra",
    "có tính tiền không": "is it charged", "có tính thêm tiền không": "is it charged extra", "tính tiền": "charge",
    "đặt lịch lắp đặt": "book an installation appointment", "hẹn lịch lắp đặt": "book an installation appointment",
    "lịch lắp đặt": "installation appointment", "đặt lịch hẹn": "book an appointment",
    "đặt lịch": "book an appointment", "lịch hẹn": "appointment",
    "chung cư": "apartment", "không có thang máy": "no elevator", "thang máy": "elevator",
    "khiêng": "carry", "vác": "carry", "lên lầu": "up the stairs", "lên tầng": "up the stairs",
    "đơn vị vận chuyển nào": "which carriers", "bên vận chuyển nào": "which carriers",
    "hãng vận chuyển nào": "which carriers", "hãng vận chuyển": "the carrier", "giao qua": "deliver via",
    "gửi qua": "ship via",
    "không có nhà": "not home", "không ở nhà": "not home", "vắng nhà": "not home",
    "lúc giao": "for the delivery", "lúc giao hàng": "for the delivery",
    "đặt rồi": "after i order", "đặt hàng rồi": "after i order", "sau khi đặt": "after i order",
    "giá có thay đổi không": "will the price change", "có thay đổi không": "will it change",
    "thay đổi giá": "price change", "đổi giá": "price change", "thay đổi": "change",
    "sao phải cung cấp": "why do you need", "tại sao phải cung cấp": "why do you need",
    "vì sao phải cung cấp": "why do you need", "tại sao": "why", "vì sao": "why",
    "cung cấp": "provide", "số điện thoại": "phone number",
    "có bán": "do you sell", "nồi cơm điện": "rice cooker", "nồi cơm": "rice cooker",
    "nồi chiên không dầu": "air fryer", "nồi chiên": "air fryer", "bếp từ": "induction hob",
    "bếp điện từ": "induction hob", "loa thanh": "soundbar",
    "đổi cái mới": "exchange it for a new one", "đổi cái khác": "exchange it for another one",
    "xuất hóa đơn": "issue an invoice", "xuất hoá đơn": "issue an invoice",
    "hóa đơn": "invoice", "hoá đơn": "invoice", "hóa đơn đỏ": "VAT invoice", "hoá đơn đỏ": "VAT invoice",
    # "Lấy cho tôi cái đầu tiên" read "i the first" and was not taken as choosing a model
    "lấy cho tôi": "i'll take", "lấy cho em": "i'll take", "lấy cho mình": "i'll take",
    "lấy cho tôi xem": "show me", "lấy cho em xem": "show me", "lấy cho mình xem": "show me",
    # --- scenario review 2026-11-20: turns whose gloss lost the question ------------------------------------------
    # "Gói hàng của tôi đâu rồi?" read "my where is?"; "Đơn ORD-1001 sao rồi?" read "ORD-1001?"
    "gói hàng": "package", "kiện hàng": "package", "bưu kiện": "package", "món hàng": "package",
    "sao rồi": "what's the status", "thế nào rồi": "what's the status",
    # "đơn hàng ... trong quá khứ" read "check my order" and asked for an order code
    "trong quá khứ": "in the past", "quá khứ": "past", "trước đây": "before", "đã từng mua": "bought before",
    # "được sửa tại nhà hay phải mang đến?" read "repair mang?"
    "tại nhà": "at home", "sửa tại nhà": "repaired at home", "tận nơi": "at home",
    "bảo hành tại nhà": "in-home warranty",
    "mang đến": "bring it in", "mang tới": "bring it in", "mang ra": "bring it in", "mang lên": "bring it in",
    "trung tâm bảo hành": "service center", "trạm bảo hành": "service center",
    # "Nếu shipper không liên lạc được với tôi thì sao?" read "if the delivery staff versus i what about?"
    "không liên lạc được": "cannot reach me", "không liên hệ được": "cannot reach me",
    "không liên lạc được với tôi": "cannot reach me", "không liên hệ được với tôi": "cannot reach me",
    "không gọi được cho tôi": "cannot reach me", "không gọi được tôi": "cannot reach me",
    "không gọi được": "cannot reach me", "gọi không được": "cannot reach me", "liên lạc": "contact",
    "liên hệ": "contact",
    # "Máy giặt cũ bị vỡ ống nước, nước chảy lênh láng ra sàn" read "washing machine ra"
    "vỡ ống nước": "the pipe is broken and it leaks", "bị vỡ ống nước": "the pipe is broken and it leaks",
    "ống nước": "water hose", "nước chảy": "leak", "lênh láng": "", "ra sàn": "on the floor", "vỡ": "broken",
    "bị vỡ": "broken",
    # "thu cũ đổi mới" (trade-in) read "thu exchange for a new one"
    "thu cũ đổi mới": "trade-in", "thu cũ": "trade-in", "đổi cũ lấy mới": "trade-in", "bán lại máy cũ": "trade-in",
    # "Bạn có thông tin chi tiết về sản phẩm không?" read "information products?"
    "thông tin chi tiết": "more details", "chi tiết": "details", "nói thêm": "tell me more",
    "cho biết thêm": "tell me more", "kể thêm": "tell me more", "thông số": "specifications",
    "thông số kỹ thuật": "specifications",
    # "còn bao nhiêu cái trong kho?" read "how much kho?"
    "trong kho": "in stock", "tồn kho": "in stock", "còn bao nhiêu cái": "how many are in stock",
    "còn bao nhiêu": "how many are in stock",
    # --- policy v3.0 (policy table 3.0, 22 November 2026): topics of the new clauses 2.4, 2.5, 3.5, 4.6, 4.7 ---------
    "hàng trưng bày": "showroom display unit", "máy trưng bày": "showroom display unit",
    "trưng bày": "showroom display unit",
    "thiếu phụ kiện": "missing accessories", "mất phụ kiện": "missing accessories", "phụ kiện": "accessories",
    "quà tặng": "gifts", "mất quà": "lost gift",
    "khảo sát": "site survey", "giá treo": "wall bracket", "cầu dao": "circuit breaker",
    "khoan tường": "drilling the wall",
    "tháo máy lạnh": "removing the air conditioner", "tháo ra lắp lại": "removal and reinstallation",
    "tháo lắp": "removal and reinstallation", "di dời": "relocation",
    "lỗi lắp đặt": "installation workmanship fault", "bảo hành lắp đặt": "installation workmanship warranty",
    "sửa bao lâu": "how long does the repair take", "sửa lâu": "the repair takes too long",
    "phí đổi": "exchange fee", "mở hộp": "box opened",
    "tổng đài": "hotline", "hotline": "hotline",
    "tổng đài mấy giờ": "hotline hours", "tổng đài làm việc mấy giờ": "hotline hours",
    "giờ làm việc của tổng đài": "hotline hours", "tổng đài làm việc đến mấy giờ": "hotline hours",
}  # fmt: skip
_PHRASE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(p) for p in sorted(_PHRASES, key=len, reverse=True)) + r")(?!\w)",
    re.IGNORECASE,
)
# A date said in Vietnamese: "ngày 15 tháng 10" / "15/10" -> "october 15".
_MONTHS = (
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
)  # fmt: skip
_VI_DATE = re.compile(r"(?:ngày\s+)?(\d{1,2})\s+tháng\s+(\d{1,2})(?:\s+năm\s+(\d{4}))?", re.IGNORECASE)
_SLASH_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\d/])")

# Whole-turn answers: yes/no at the start of the turn. "Có" opens questions too ("có TV nào ...?"), so it counts
# as yes only when the turn is short or the word stands alone; the clear words count everywhere at the start.
_FILLER = r"(?:dạ|à|ừm|ờ|ơ|thì|vâng\s+ạ)?\s*,?\s*"
_YES_CLEAR = re.compile(
    r"^\s*" + _FILLER + r"(?:vâng|đúng\s+rồi|đúng\s+vậy|đúng|đồng\s+ý|ok(?:ay)?|oke|được\s+rồi|chắc\s+chắn|"
    r"xác\s+nhận|làm\s+đi|cứ\s+làm|tiến\s+hành)(?!\w)",
    re.IGNORECASE,
)
_YES_SHORT = re.compile(
    r"^\s*" + _FILLER + r"(?:có|được|ừ|dạ)(?:\s+(?:ạ|rồi|nhé|nha|đi|chứ))*\s*(?:[,.!]|$)", re.IGNORECASE
)
_NO_CLEAR = re.compile(
    r"^\s*" + _FILLER + r"(?:không\s+cần|không\s+phải|thôi|khỏi|đừng|không\s+đâu|không\s+ạ|không\s+nhé)(?!\w)",
    re.IGNORECASE,
)
_NO_SHORT = re.compile(r"^\s*" + _FILLER + r"không(?:\s+(?:ạ|đâu|nhé|nha|rồi))*\s*(?:[,.!]|$)", re.IGNORECASE)
_CODE = re.compile(
    r"\bORD-\d{4}\b|\bTICK-[A-Z]{2,4}-\d{3,}\b|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|\b[A-Z]{2}-[A-Z]{2,4}-\d{2,3}(?:-[A-Z]{2})?\b"
    r"|\bE\d{1,3}\b|\b(?:GHN|GHTK|VTP|SPX|JT)-VN-\d{4,}\b",
    re.IGNORECASE,
)
_TOKEN = re.compile(
    r"(?P<placeholder>\x00\d+\x00)|(?P<num>\d+(?:[.,]\d+)*)|(?P<word>[^\W\d_]+(?:'[a-z]+)?)|(?P<punct>[?!.,])"
)
# ASCII words that are Vietnamese, not English (written without diacritics they would read as English words).
_VI_ASCII = frozenset(
    "a anh ban cho chi co con cua de di do gi hay khi kia la lam ma minh nao nay nha nhe nhi o oi roi sao the thi "
    "toi va ve xem xin vay voi nhung cac mot hai ba bon sau bay tam chin muoi tram trong theo nhanh tin ca cao "
    "nam an tai shop".split()
)
# "7 ngày đầu" -> "first 7 days" (after the dates, so "15 tháng 10" stays a date).
_VI_SPAN = re.compile(
    r"(?<!\w)(\d+)\s+(ngày|ngay|tuần|tuan|tháng|thang|năm|nam|giờ|gio)(\s+(?:đầu|dau)(?:\s+(?:tiên|tien))?)?(?!\w)",
    re.IGNORECASE,
)
_SPAN_UNITS = {"ngay": "day", "tuan": "week", "thang": "month", "nam": "year", "gio": "hour"}
# A capacity said with its unit ("máy giặt 9 ký", "máy lạnh 1 ngựa", "tủ lạnh 380 lít"), kept so a model can be
# picked by it; "ngựa" (horsepower) is how HP is said in the south.
_VI_CAPACITY = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(kg|ký|ki lô|kí lô|kilogram|hp|ngựa|ngua|mã lực|lít|lit|l)(?!\w)",
    re.IGNORECASE,
)
_CAPACITY_UNITS = {
    "ngựa": "HP",
    "ngua": "HP",
    "mã lực": "HP",
    "hp": "HP",
    "lít": "liters",
    "lit": "liters",
    "l": "liters",
}


def _strip_accents(word: str) -> str:
    """Vietnamese letters without their marks ("đơn hàng" -> "don hang")."""
    word = word.replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode()


# Shorthand people type in chat ("ko đc", "bn tiền", "dưới 10tr", "phí 500k"), written out before anything else is
# read (comprehension review 2026-11-18). It runs only on a Vietnamese call's turns, so the single letters ("k", "j",
# "r", "v", "e") are read as Vietnamese shorthand. Ambiguous ones are left out: "kh" (không / khách hàng), "hong"
# (hông / hỏng), "tl" (tủ lạnh / trả lời).
_SHORTHAND = {
    "ko": "không", "k": "không", "kg": "không", "hk": "không", "khg": "không", "kô": "không", "hông": "không",
    "hok": "không", "hem": "không", "khum": "không", "hum": "không",
    "đc": "được", "dc": "được", "đk": "được", "dk": "được", "dduoc": "được",
    "j": "gì", "ji": "gì", "bn": "bao nhiêu", "bnh": "bao nhiêu", "bh": "bảo hành", "bhanh": "bảo hành",
    "sp": "sản phẩm", "vs": "với", "mk": "mình", "mik": "mình", "mh": "mình", "e": "em", "ntn": "như thế nào",
    "r": "rồi", "z": "vậy", "v": "vậy", "zậy": "vậy", "dzậy": "vậy", "nv": "nhân viên",
    "cskh": "chăm sóc khách hàng", "sđt": "số điện thoại", "sdt": "số điện thoại", "đt": "điện thoại",
    "đ/c": "địa chỉ", "đchi": "địa chỉ", "dchi": "địa chỉ", "trc": "trước", "lun": "luôn", "thui": "thôi",
    "nhìu": "nhiều", "cx": "cũng", "ng": "người", "hnay": "hôm nay", "hqua": "hôm qua", "bít": "biết",
    "wa": "qua", "qá": "quá", "tks": "thanks", "thks": "thanks", "ty": "thanks",
    "oki": "ok", "okie": "ok", "okela": "ok",
    "ship": "giao hàng", "đhòa": "điều hòa", "đhoà": "điều hòa",
}  # fmt: skip
_SHORTHAND_WORD = re.compile(
    r"(?<![\w/])(?:" + "|".join(re.escape(w) for w in sorted(_SHORTHAND, key=len, reverse=True)) + r")(?![\w/])",
    re.IGNORECASE,
)
# "10tr", "10 tr", "10 củ", "15tr5" -> triệu; "500k" -> nghìn. Before the single "k" (không).
_SHORT_MILLION = re.compile(r"(?<![\w.,])(\d+)(?:[.,](\d+))?\s*(?:tr|củ|cu)(\d)?(?!\w)", re.IGNORECASE)
_SHORT_THOUSAND = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*k(?!\w)", re.IGNORECASE)
_SHORT_WHEN = re.compile(r"(?<!\w)(bao|mấy|may)\s+h(?!\w)", re.IGNORECASE)
# "đh" / "dh" is đơn hàng before a code, a number or an order verb, and điều hòa before a product word.
_SHORT_DH = re.compile(r"(?<!\w)[đd]h(?!\w)(?=\s*(?P<next>[^\W_]+|#)?)", re.IGNORECASE)
_DH_PRODUCT = frozenset(
    "dưới duoi giá gia loại loai inverter btu nào nao tầm tam khoảng khoang hp panasonic lg samsung toshiba "
    "electrolux daikin mấy may cũ cu mới moi nhà nha phòng phong".split()
)


def expand_shorthand(text: str, *, marked: bool = True, letters: bool = True) -> str:
    """Typed shorthand written out ("ko đc" -> "không được"); unmarked (no diacritics) when ``marked`` is false,
    and the one-letter forms ("k", "j", "r", "v", "e") only when ``letters`` is true."""

    def spell(value: str) -> str:
        return value if marked else _strip_accents(value)

    def million(match: re.Match[str]) -> str:
        whole, fraction = match.group(1), match.group(2) or match.group(3)
        return f"{whole}.{fraction} {spell('triệu')}" if fraction else f"{whole} {spell('triệu')}"

    text = _SHORT_MILLION.sub(million, text)
    text = _SHORT_THOUSAND.sub(lambda m: f"{m.group(1)} {spell('nghìn')}", text)
    text = _SHORT_WHEN.sub(lambda m: f"{m.group(1)} {spell('giờ')}", text)

    def order_or_aircon(match: re.Match[str]) -> str:
        following = (match.group("next") or "").lower()
        return spell("điều hòa") if following in _DH_PRODUCT else spell("đơn hàng")

    text = _SHORT_DH.sub(order_or_aircon, text)

    def word(match: re.Match[str]) -> str:
        found = match.group(0)
        if found.lower() == "kg" and re.search(r"\d\s*$", match.string[: match.start()]):
            return found  # "máy giặt 9 kg" is kilograms, not the typed "không"
        return spell(_SHORTHAND[found.lower()]) if letters or len(found) > 1 else found

    return _SHORTHAND_WORD.sub(word, text)


# Vietnamese typed without its marks ("toi muon huy don ORD-1001"), as people often type it: the phrases above are
# matched in their unmarked spelling too. Every phrase of two or more syllables is used; a single syllable only
# when its unmarked spelling reads one way ("huy" is hủy, but "ban" is bạn, bán or bàn) (implementation choice).
_UNMARKED_SINGLE = frozenset(
    "chao alo huy sua tray xuoc mop keu giao trieu nghin tim mua gia toi minh em muon giup tre neu phi".split()
)


def _unmarked_phrases() -> dict[str, str]:
    table: dict[str, str] = {}
    clashes: set[str] = set()
    for phrase, english in _PHRASES.items():
        folded = _strip_accents(phrase).lower()
        if " " not in folded and folded not in _UNMARKED_SINGLE:
            continue
        if folded in table and table[folded] != english:
            clashes.add(folded)
        table.setdefault(folded, english)
    # spellings shared by phrases that mean different things are left out, unless one reading is the usual one
    usual = {"muon": "want to"}  # muốn, far more often than muộn
    keep = clashes - set(usual)
    return {folded: usual.get(folded, english) for folded, english in table.items() if folded not in keep}


_UNMARKED_PHRASES = _unmarked_phrases()
_UNMARKED_PHRASE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(p) for p in sorted(_UNMARKED_PHRASES, key=len, reverse=True)) + r")(?!\w)",
    re.IGNORECASE,
)
# Unmarked Vietnamese syllables, dropped from an unmarked turn once the phrases are read. English words that are
# also unmarked Vietnamese syllables do not count as evidence that a turn is Vietnamese.
_UNMARKED_WORDS = (
    frozenset(_strip_accents(word).lower() for phrase in _PHRASES for word in phrase.split() if not word.isascii())
    | _UNMARKED_SINGLE
    | _VI_ASCII
    | frozenset("duoc khong chua nhieu lau dau roi luon nua lai hang don tra doi hoan tien nhan dat hoi biet".split())
)
_UNMARKED_EVIDENCE = _UNMARKED_WORDS - frozenset(
    "a an the do to in on me no can may hang tin bay ban tam sang em i it is at by tv inch voucher bye".split()
)
# The yes/no leads in their unmarked spelling; bare "dung" is left out (đúng is yes, đừng is no).
_FOLDED_YES = tuple(
    re.compile(_strip_accents(pattern.pattern).replace("|dung|", "|"), re.IGNORECASE)
    for pattern in (_YES_CLEAR, _YES_SHORT)
)
_FOLDED_NO = tuple(
    re.compile(_strip_accents(pattern.pattern).replace("|dung|", "|"), re.IGNORECASE)
    for pattern in (_NO_CLEAR, _NO_SHORT)
)


def _unmarked_vietnamese(text: str) -> bool:
    """True for Vietnamese typed without diacritics: no marked letter, and mostly Vietnamese syllables."""
    if not text.isascii():
        return False
    words = re.findall(r"[a-z]+", text.lower())
    if len(words) <= 3 and any(pattern.match(text) for pattern in (*_FOLDED_YES, *_FOLDED_NO)):
        return True  # a short answer: "khong can", "dung roi", "co"
    hits = sum(word in _UNMARKED_EVIDENCE for word in words)
    return hits >= 2 and hits * 2 >= len(words)


# VoxCom's brands as Vietnamese callers say them and the Vietnamese recognizer spells them ("sam sung", "pa na sô
# níc"): written back as the brand so the gloss, the catalogue search and the model see it. Only syllable runs that
# are not ordinary Vietnamese phrases are listed (implementation choice, 2026-11-18).
_A = "[aăâàằầáắấảẳẩãẵẫạặậ]"
_O = "[oôơòồờóốớỏổởõỗỡọộợ]"
_I = "[iìíỉĩị]"
_U = "[uưùừúứủửũữụự]"
_E = "[eêèềéếẻểẽễẹệ]"
_VI_BRANDS = (
    ("Samsung", re.compile(rf"(?<!\w)[sx]{_A}m\s*[sx]{_U}(?:ng|m)(?!\w)", re.IGNORECASE)),
    ("Panasonic", re.compile(rf"(?<!\w)p{_A}\s*n{_A}\s*[sx]{_O}\s*n{_I}c?k?(?!\w)", re.IGNORECASE)),
    ("Toshiba", re.compile(rf"(?<!\w)t{_O}\s*(?:sh|s|x){_I}\s*b{_A}(?!\w)", re.IGNORECASE)),
    ("Electrolux", re.compile(rf"(?<!\w){_E}?\s*l{_E}ch?\s*tr{_O}\s*l{_U}c?k?s?(?!\w)", re.IGNORECASE)),
    ("LG", re.compile(r"(?<!\w)(?:lờ|en|eo|el)\s+(?:giê|ghi|gi|zi|dê)(?!\w)", re.IGNORECASE)),
    # the offline recognizer hears "tivi Samsung" as "vi sàm sỡ" (offline voice run 2026-11-18): read as the brand
    # only right after a product or warranty word, where the ordinary meaning of "sàm sỡ" cannot be meant
    (
        r"\g<lead>Samsung",
        re.compile(
            r"(?<!\w)(?P<lead>(?:ti\s?vi|vi|tủ\s+lạnh|máy\s+giặt|điều\s+hòa|bảo\s+hành|hãng|của\s+hãng)\s+)"
            r"[sx][aàầ]m\s*[sx][ỡởơ](?!\w)",
            re.IGNORECASE,
        ),
    ),
    # Deepgram's Vietnamese model clips or swaps "Panasonic" ("mua một cái pnic", "máy giặt Panda", "máy giặt
    # axonic"; live log 2026-11-20): read as the brand only right after a product word or "mua (một) cái"
    (
        r"\g<lead>Panasonic",
        re.compile(
            r"(?<!\w)(?P<lead>(?:ti\s?vi|tủ\s+lạnh|máy\s+giặt|máy\s+lạnh|điều\s+hòa|điều\s+hoà|hãng|"
            r"mua\s+(?:một\s+|1\s+)?cái)\s+)"
            r"(?:p\s?nic|pa\s?nic|panda|pana|a?xonic|axo\s?nic|panaso)(?!\w)",
            re.IGNORECASE,
        ),
    ),
)
# "vi" left over from a clipped "ti vi" in front of a brand ("bảo hành vi Samsung")
_CLIPPED_TV = re.compile(r"(?<!ti )(?<!\w)vi(?=\s+(?:Samsung|LG|Panasonic|Toshiba|Electrolux)(?!\w))", re.IGNORECASE)
_VI_DOMAIN = re.compile(
    r"(?<!\w)(?:samsung|lg|panasonic|toshiba|electrolux|ti\s?vi|tủ lạnh|máy giặt|điều ho[àa]|máy lạnh|đơn hàng|"
    r"đơn|bảo hành|đổi trả|trả hàng|hoàn tiền|giao hàng|giao|vận chuyển|khuyến m[ãạ]i|mã giảm giá|voucher|"
    r"lắp đặt|địa chỉ|hủy|huỷ|nhân viên|chính sách|giá|mua|đặt hàng)(?!\w)",
    re.IGNORECASE,
)


def normalize_vietnamese_brands(text: str) -> str:
    """Write the brands a Vietnamese recognizer spelled out syllable by syllable ("sam sung") as brands."""
    for brand, pattern in _VI_BRANDS:
        text = pattern.sub(brand, text)
    return _CLIPPED_TV.sub("tivi", text)


def vi_domain_score(text: str) -> int:
    """How much of a Vietnamese transcript reads as a VoxCom request (for the recognizer's n-best choice)."""
    fixed = normalize_vietnamese_brands(unicodedata.normalize("NFC", text or ""))
    _, codes = normalize_vietnamese_order_codes(fixed)
    return 3 * len(codes) + len(_VI_DOMAIN.findall(fixed))


# "... chưa em?", "... không anh?": the caller addressing the assistant at the end of a question, not "I"
# ("Đơn ORD-1001 đã thanh toán chưa em?" glossed "has it been paid i?"; scenario review 2026-11-18)
_TRAILING_ADDRESS = re.compile(
    r"(?<!\w)(không|chưa|nào|gì|sao|vậy|thế|được|nhỉ|hả|à|rồi|khong|chua|nao|gi|vay|the|duoc|nhi|ha|roi)"
    r"\s+(?:em|anh|chị|chi|bạn|ban|shop)(?:\s+(?:ơi|oi|ạ|nhé|nhe|nha))?(?=[\s?!.]*$)",
    re.IGNORECASE,
)


# "đổi giúp tôi địa chỉ", "hủy hộ em đơn": politeness between the verb and its object splits the phrase the rules
# read ("đổi địa chỉ" -> "change the address"; scenario VH1, 2026-11-22)
_POLITE_AFTER_VERB = re.compile(
    r"(?<!\w)(?P<verb>thay đổi|đổi|sửa|hủy|huỷ|dời|kiểm tra|tra cứu|xem)\s+(?:giúp|hộ|dùm|giùm)\s+"
    r"(?:tôi|em|mình|anh|chị)(?!\w)",
    re.IGNORECASE,
)

# "đổi sang thứ hai", "delivery date đổi sang ngày 20": "đổi sang" before a day moves the delivery ("dời sang"), it is
# not an exchange for another product (mixed-language call review, 2026-11-22)
_CHANGE_TO_A_DAY = re.compile(
    r"(?<!\w)đổi\s+sang\s+(?=(?:thứ|chủ nhật|ngày|mai|tuần|tháng|hôm|sáng|chiều|tối)(?!\w))", re.IGNORECASE
)


def gloss_vietnamese(text: str) -> tuple[str, tuple[str, ...]]:
    """(English gloss, normalization notes) for a Vietnamese turn; see the module docstring."""
    source = unicodedata.normalize("NFC", text or "")
    notes: list[str] = []
    expanded = expand_shorthand(source, marked=not source.isascii())
    if source.isascii() and not _unmarked_vietnamese(expanded):
        # English typed in a Vietnamese call ("r u there"): the one-letter forms are left as they are
        expanded = expand_shorthand(source, marked=False, letters=False)
    # typed "sam sung" / "pa na sô níc" too, not only what the recognizer heard
    source = normalize_vietnamese_brands(expanded)
    source, codes = normalize_vietnamese_order_codes(source)
    notes.extend(f"→ {code}" for code in codes)
    source = _TRAILING_ADDRESS.sub(r"\1", source)
    source = _POLITE_AFTER_VERB.sub(r"\g<verb>", source)
    source = _CHANGE_TO_A_DAY.sub("dời sang ", source)

    unmarked = _unmarked_vietnamese(source)
    yes_leads, no_leads = (_FOLDED_YES, _FOLDED_NO) if unmarked else ((_YES_CLEAR, _YES_SHORT), (_NO_CLEAR, _NO_SHORT))
    lead = ""
    if any(pattern.match(source) for pattern in yes_leads):
        lead = "yes"
    elif any(pattern.match(source) for pattern in no_leads):
        lead = "no"

    kept: list[str] = []

    def keep(value: str) -> str:
        kept.append(value)
        return f" \x00{len(kept) - 1}\x00 "

    working = _CODE.sub(lambda m: keep(m.group(0).upper()), source)

    def vi_date(match: re.Match[str]) -> str:
        day, month = int(match.group(1)), int(match.group(2))
        if not (1 <= day <= 31 and 1 <= month <= 12):
            return match.group(0)
        year = f" {match.group(3)}" if match.group(3) else ""
        return keep(f"{_MONTHS[month - 1]} {day}{year}")

    working = _VI_DATE.sub(vi_date, working)
    working = _SLASH_DATE.sub(vi_date, working)

    def vi_span(match: re.Match[str]) -> str:
        count, unit = match.group(1), _SPAN_UNITS[_strip_accents(match.group(2)).lower()]
        first = "first " if match.group(3) else ""
        return keep(f"{first}{count} {unit}{'' if count == '1' else 's'}")

    working = _VI_SPAN.sub(vi_span, working)
    working = _VI_CAPACITY.sub(
        lambda m: keep(f"{m.group(1).replace(',', '.')} {_CAPACITY_UNITS.get(m.group(2).lower(), 'kg')}"), working
    )
    if unmarked:
        working = _UNMARKED_PHRASE.sub(lambda m: keep(_UNMARKED_PHRASES[m.group(0).lower()]), working)
    working = _PHRASE.sub(lambda m: keep(_PHRASES[m.group(0).lower()]), working)

    parts: list[str] = [lead] if lead else []
    for token in _TOKEN.finditer(working):
        if token.group("placeholder"):
            value = kept[int(token.group("placeholder").strip("\x00"))]
            if (lead and not parts[1:] and value in {"yes", "no"}) or not value:
                continue
            if lead and not parts[1:] and value.split()[0] == lead:
                parts.clear()  # the phrase says it again ("thôi không cần đâu" -> "no thanks that's all")
            parts.append(value)
        elif token.group("num"):
            parts.append(token.group("num"))
        elif token.group("punct"):
            if parts and token.group("punct") in "?!." and parts[-1] not in "?!.,":
                parts.append(token.group("punct"))
        else:
            word = token.group("word")
            # English words and brand names said inside a Vietnamese sentence are kept; Vietnamese is dropped.
            dropped = _UNMARKED_WORDS if unmarked else _VI_ASCII
            if word.isascii() and word.lower() not in dropped and len(word) > 1:
                parts.append(word)
    gloss = " ".join(parts)
    gloss = re.sub(r"\s+([?!.,])", r"\1", gloss).strip()
    if not gloss:
        # nothing the rules know: the plain letters, so a filler ("ờ ờ") reads as unclear and is asked again
        gloss = re.sub(r"\s+", " ", _strip_accents(source)).strip()
    if gloss != source.strip():
        notes.append(f"gloss: {gloss}")
    return gloss, tuple(notes)


__all__ = [
    "expand_shorthand",
    "gloss_vietnamese",
    "normalize_vietnamese_brands",
    "normalize_vietnamese_order_codes",
    "vi_domain_score",
]
