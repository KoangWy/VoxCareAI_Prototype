"""Voice rendering helpers: rewrite a grounded answer so text-to-speech reads it well.

The screen keeps the full grounded text. What the caller *hears* is derived by
deterministic rewrites only, so no fact is added: ``2026-10-15`` becomes
"October 15, 2026", ``VND`` becomes "dong", ``ORD-1002`` is spelled out, and
clause ids and SKU parentheticals are dropped. :mod:`.render` builds the voice
variant of every answer with :func:`speakable`; policy answers are shortened
there to one sentence per cited clause plus a pointer to the transcript.

Vietnamese calls (the call locale, :mod:`voxcare.locales`) get Vietnamese readings: every number in words
("11.490.000 đồng" -> "mười một triệu bốn trăm chín mươi nghìn đồng"), dates as "ngày 15 tháng 10 năm 2026"
spelled out, hotlines digit by digit and ``ORD-1002`` as "ô rờ đê một không không hai".
"""

from __future__ import annotations

import calendar
import re

from ..locales import VI, get_locale

_DIGIT_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY_DATE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")  # VN-market clauses write day/month/year
_POLICY_IDS = re.compile(r"\s*\((?:POL-[A-Z]+-\d{3})(?:,\s*POL-[A-Z]+-\d{3})*\)")
_SKU_PAREN = re.compile(r"\s*\((?:[A-Z]{2}-[A-Z0-9]+(?:-[A-Z0-9]+)*)\)")
_ORDER_CODE = re.compile(r"\bORD-(\d{4})\b")
_TICKET = re.compile(r"\bTICK-CS-(\d{4})\b")
_VND_PER = re.compile(r"\bVND/([a-z]+)\b")
_VND = re.compile(r"\bVND\b")
_UNDERSCORE_CODE = re.compile(r"\b([A-Z][A-Z0-9]*)_([A-Z0-9]+)\b")


def _date(year: str, month: str, day: str) -> str | None:
    m, d = int(month), int(day)
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return None
    return f"{calendar.month_name[m]} {d}, {int(year)}"


def _digits(code: str) -> str:
    return " ".join(_DIGIT_WORDS[int(char)] for char in code)


_VI_DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_VI_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_VI_DMY_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_VI_CLAUSE = re.compile(r"\bđiều\s+(\d+)\.(\d+)\b")
_VI_DAY_MONTH = re.compile(r"\bngày (\d{1,2}) tháng (\d{1,2})(?: năm (\d{4}))?")
_DIGIT_GROUPS = re.compile(r"(?<![\w.,])\d{3,4}(?: \d{3,4})+(?!\w|[.,]\d)")  # hotlines such as 1800 1593
_VI_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d{3})+|\d+)(?:,(\d+))?(?!\w|[.,]\d)")
_VI_PER = {"km": "ki lô mét", "floor": "tầng", "order": "đơn", "month": "tháng", "day": "ngày"}
_VI_UNITS = (
    (re.compile(r"(?<=\d)\s*km\b"), " ki lô mét"),
    (re.compile(r"(?<=\d)\s*kg\b"), " ki lô gam"),
    (re.compile(r"(?<=\d)\s*m\b"), " mét"),
    (re.compile(r"(?<=\d)\s*(?:L|lít)\b"), " lít"),
    (re.compile(r"(?<=\d)\s*%"), " phần trăm"),
    (re.compile(r"(?<=\d)-inch\b|(?<=\d)\s*inch\b"), " inh"),
    (re.compile(r"(?<=\d)\s*W\b"), " oát"),
)

# English names in a Vietnamese reply. VieNeu's phonemizer reads an unknown Latin word with English sounds, which
# clashes with the Vietnamese voice ("Panasonic", "tivi"), and reads capitals such as GHTK as English letters. A
# Vietnamese call hears the brand and product words respelled the way Vietnamese speakers say them, and carrier
# abbreviations as the carrier's full name (live test 2026-11-20). The screen keeps the original spelling.
_VI_LETTERS = {
    "A": "a", "B": "bê", "C": "xê", "D": "đê", "E": "e", "F": "ép", "G": "giê", "H": "hát", "I": "i",
    "J": "di", "K": "ca", "L": "lờ", "M": "mờ", "N": "nờ", "O": "ô", "P": "pê", "Q": "quy", "R": "rờ",
    "S": "ét", "T": "tê", "U": "u", "V": "vê", "W": "đắp liu", "X": "ích", "Y": "i dài", "Z": "dét",
}  # fmt: skip
_VI_TRACKING = re.compile(r"\b([A-Z]{2,4})-([A-Z]{2})-(\d{4,})\b")
_VI_DECIMAL_CHANNELS = re.compile(r"\b(\d)\.(\d)(?=\s*kênh\b)")
_VI_DECIMAL_UNIT = re.compile(r"(?<![\d.,])(\d{1,3})\.(\d{1,2})(?=\s*(?:kg|lít|L|HP|inch|-inch|m|km)\b)")
_VI_RESOLUTION = re.compile(r"(?<![\w.,])(\d{1,3})K\b")  # 4K screens, and the 500K in voucher codes
_VI_HORSEPOWER = re.compile(r"(?<=\d)\s*HP\b")
_CARRIERS_VI = (
    (re.compile(r"\bGHTK\b"), "Giao Hàng Tiết Kiệm"),
    (re.compile(r"\bGHN\b"), "Giao Hàng Nhanh"),
    (re.compile(r"\bViettel\s*Post\b|\bVTP\b", re.I), "Vi ét ten Pốt"),
    (re.compile(r"\bJ&T\b"), "Giây en Ti"),
    (re.compile(r"\bSPX\b"), "Ét Pi Ích"),
    (re.compile(r"\bExpress\b"), "Ếch pờ rét"),
)
# Case-sensitive where the lowercase word is Vietnamese ("ai", "neo") or the capitals are a name (LG, TV).
_VI_RESPELL_EXACT = {
    "LG": "Eo Gi", "TV": "ti vi", "AI": "Ây Ai", "DD": "Đi Đi", "Neo": "Nê ô", "OK": "ô kê", "LED": "lét",
}  # fmt: skip
_VI_RESPELL = {
    "Samsung": "Sam sung", "Panasonic": "Pa na sô ních", "Toshiba": "Tô si ba", "Electrolux": "E léc trô lúc",
    "VoxCom": "Vốc Com", "tivi": "ti vi", "Smart": "Xì mát", "Crystal": "Cờ rít tồ", "OLED": "Ô lét",
    "QLED": "Kiu lét", "evo": "e vô", "NanoCell": "Na nô xeo", "Inverter": "In vơ tơ", "Dual": "đu ồ",
    "Side-by-Side": "Xai bai xai", "Ecobubble": "Ê cô báp bồ", "UltimateCare": "An ti mết ke",
    "WindFree": "Uyn phờ ri", "Soundbar": "Xao ba", "Bluetooth": "Bờ lu tút", "Dolby": "Đôn bi",
    "Vision": "Vi giần", "Tizen": "Ti zen", "Mini": "Mi ni", "Wi-Fi": "Oai phai", "WiFi": "Oai phai",
    "hotline": "hót lai", "email": "i meo", "voucher": "vâu chơ", "online": "on lai",
}  # fmt: skip
_VI_RESPELL_EXACT_RE = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, _VI_RESPELL_EXACT)) + r")(?![\w-])")
_VI_RESPELL_RE = re.compile(
    r"(?<![\w-])(" + "|".join(map(re.escape, sorted(_VI_RESPELL, key=len, reverse=True))) + r")(?![\w-])", re.I
)
_VI_RESPELL_LOWER = {key.lower(): value for key, value in _VI_RESPELL.items()}
_VI_CAPITALS = re.compile(r"(?<![\w-])[A-Z]{2,6}(?![\w-])")


def _vi_letters(word: str) -> str:
    return " ".join(_VI_LETTERS[char] for char in word)


def _vi_names(spoken: str) -> str:
    """Brand, carrier and product words, then any leftover capitals, in Vietnamese sounds."""
    spoken = _VI_DECIMAL_CHANNELS.sub(r"\1 chấm \2", spoken)  # a 3.1-channel soundbar: "ba chấm một kênh"
    spoken = _VI_DECIMAL_UNIT.sub(lambda m: m[1] if set(m[2]) == {"0"} else f"{m[1]},{m[2]}", spoken)
    spoken = _VI_RESOLUTION.sub(lambda m: f"{m[1]} ca", spoken)
    spoken = _VI_HORSEPOWER.sub(" ngựa", spoken)
    for pattern, name in _CARRIERS_VI:
        spoken = pattern.sub(name, spoken)
    spoken = _VI_RESPELL_EXACT_RE.sub(lambda m: _VI_RESPELL_EXACT[m[1]], spoken)
    spoken = _VI_RESPELL_RE.sub(lambda m: _VI_RESPELL_LOWER[m[1].lower()], spoken)
    return _VI_CAPITALS.sub(lambda m: _vi_letters(m[0]), spoken)


def _vi_digits(code: str) -> str:
    return " ".join(_VI_DIGITS[int(char)] for char in code if char.isdigit())


def _vi_below_thousand(n: int, *, full: bool) -> str:
    """0 < n < 1000. ``full`` reads a zero hundred ("không trăm") inside a larger number."""
    hundreds, rest = divmod(n, 100)
    tens, units = divmod(rest, 10)
    words: list[str] = []
    if hundreds or full:
        words += [_VI_DIGITS[hundreds], "trăm"]
    if tens == 0:
        if units:
            if words:
                words.append("linh")
            words.append(_VI_DIGITS[units])
        return " ".join(words)
    words += ["mười"] if tens == 1 else [_VI_DIGITS[tens], "mươi"]
    if units == 1 and tens > 1:
        words.append("mốt")
    elif units == 4 and tens > 1:
        words.append("tư")
    elif units == 5:
        words.append("lăm")
    elif units:
        words.append(_VI_DIGITS[units])
    return " ".join(words)


def vi_number(n: int) -> str:
    """Vietnamese words for a non-negative integer: 11500000 -> "mười một triệu năm trăm nghìn"."""
    if n == 0:
        return "không"
    scales = ("", "nghìn", "triệu", "tỷ")
    groups: list[int] = []
    rest = n
    while rest:
        rest, group = divmod(rest, 1000)
        groups.append(group)
    if len(groups) > len(scales):
        return _vi_digits(str(n))
    words: list[str] = []
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        words.append(_vi_below_thousand(group, full=index < len(groups) - 1))
        if scales[index]:
            words.append(scales[index])
    return " ".join(words)


def _vi_number_token(match: re.Match[str]) -> str:
    raw, decimals = match.group(1), match.group(2)
    grouped = "." in raw or ("," in raw and decimals is None)
    if not grouped and len(raw) > 4:
        return _vi_digits(raw)  # phone numbers and long codes: digit by digit
    words = vi_number(int(raw.replace(".", "").replace(",", "")))
    return f"{words} phẩy {_vi_digits(decimals)}" if decimals else words


def _vi_date(year: str | None, month: str, day: str) -> str | None:
    m, d = int(month), int(day)
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return None
    spoken = f"ngày {vi_number(d)} tháng {vi_number(m)}"
    return f"{spoken} năm {vi_number(int(year))}" if year else spoken


_VI_TIME = re.compile(r"(?<![\w.,:])([01]?\d|2[0-3]):([0-5]\d)(?![\w:])")


def _vi_time(match: re.Match[str]) -> str:
    hour, minute = int(match[1]), int(match[2])
    return f"{vi_number(hour)} giờ" + (f" {vi_number(minute)}" if minute else "")


def _speakable_vi(spoken: str) -> str:
    spoken = re.sub(r"\bngày\s+(?=\d{4}-\d{2}-\d{2}\b|\d{1,2}/\d{1,2}/\d{4}\b)", "", spoken)
    spoken = _VI_ISO_DATE.sub(lambda m: _vi_date(m[1], m[2], m[3]) or m[0], spoken)
    spoken = _VI_DMY_DATE.sub(lambda m: _vi_date(m[3], m[2], m[1]) or m[0], spoken)
    spoken = _VI_DAY_MONTH.sub(lambda m: _vi_date(m[3], m[2], m[1]) or m[0], spoken)
    # "điều 3.1" (a clause number) is read "điều ba chấm một", not as a decimal or a thousands group
    spoken = _VI_CLAUSE.sub(lambda m: f"điều {vi_number(int(m[1]))} chấm {vi_number(int(m[2]))}", spoken)
    # "08:00" / "21:30" (policy v3.0 hours) are read "tám giờ" / "hai mươi mốt giờ ba mươi", not "tám:không"
    spoken = _VI_TIME.sub(_vi_time, spoken)
    spoken = _DIGIT_GROUPS.sub(lambda m: _vi_digits(m[0]), spoken)
    spoken = _ORDER_CODE.sub(lambda m: "ô rờ đê " + _vi_digits(m[1]), spoken)
    # GHTK-VN-771204 is a code the caller may read back: letter by letter, then the digits
    spoken = _VI_TRACKING.sub(lambda m: f"{_vi_letters(m[1])}, {_vi_letters(m[2])}, {_vi_digits(m[3])}", spoken)
    spoken = _TICKET.sub(lambda m: "phiếu hỗ trợ " + _vi_digits(m[1]), spoken)
    spoken = _VND_PER.sub(lambda m: "đồng mỗi " + _VI_PER.get(m[1], m[1]), spoken)
    spoken = _VND.sub("đồng", spoken)
    spoken = _UNDERSCORE_CODE.sub(r"\1 \2", spoken)
    spoken = _vi_names(spoken)
    for pattern, word in _VI_UNITS:
        spoken = pattern.sub(word, spoken)
    spoken = _VI_NUMBER.sub(_vi_number_token, spoken)
    spoken = spoken.replace("—", ",")
    return re.sub(r"\s{2,}", " ", spoken).strip()


def speakable(text: str, locale: str | None = None) -> str:
    """Rewrite codes, dates and currency into forms TTS pronounces; meaning is unchanged."""
    spoken = _POLICY_IDS.sub("", text)
    spoken = _SKU_PAREN.sub("", spoken)
    if (locale or get_locale()) == VI:
        return _speakable_vi(spoken)
    spoken = _ISO_DATE.sub(lambda m: _date(m[1], m[2], m[3]) or m[0], spoken)
    spoken = _DMY_DATE.sub(lambda m: _date(m[3], m[2], m[1]) or m[0], spoken)
    spoken = _ORDER_CODE.sub(lambda m: "O R D " + _digits(m[1]), spoken)
    spoken = _TICKET.sub(lambda m: "T I C K, C S, " + _digits(m[1]), spoken)
    spoken = _VND_PER.sub(r"dong per \1", spoken)
    spoken = _VND.sub("dong", spoken)
    spoken = _UNDERSCORE_CODE.sub(r"\1 \2", spoken)
    spoken = spoken.replace("—", ",")
    return re.sub(r"\s{2,}", " ", spoken).strip()


def _sentences(text: str) -> list[str]:
    """Split after . ! ? when the next word starts with a capital in any script ("Đ", "Ô", "T") or "("."""
    stripped = text.strip()
    parts: list[str] = []
    start = 0
    for match in _SENTENCE_BREAK.finditer(stripped):
        following = stripped[match.end() : match.end() + 1]
        if following == "(" or following.isupper():
            parts.append(stripped[start : match.start()])
            start = match.end()
    parts.append(stripped[start:])
    return [part for part in parts if part.strip()]


def first_sentence(text: str) -> str:
    sentences = _sentences(text)
    return sentences[0] if sentences else ""


_STOP = frozenset(
    {
        "what",
        "which",
        "when",
        "where",
        "does",
        "your",
        "with",
        "have",
        "from",
        "that",
        "this",
        "about",
        "there",
        "will",
        "would",
        "could",
        "should",
        "voxcom",
        "policy",
        "policies",
        "tell",
        "know",
        "want",
    }
)


def _stems(text: str) -> set[str]:
    return {word[:5] for word in re.findall(r"[a-z]{4,}", text.lower()) if word not in _STOP}


def relevant_sentence(text: str, question: str) -> str:
    """The sentence of a clause that shares most words with the question; the first one on a tie.

    "Which payment methods do you accept?" was answered with Clause 5.1's first sentence (where orders are placed)
    while its last sentence lists the payment methods (live test 2026-11-15, L5).
    """
    sentences = _sentences(text)
    if not sentences or not question.strip():
        return first_sentence(text)
    asked = _stems(question)
    scores = [len(asked & _stems(sentence)) for sentence in sentences]
    best = max(range(len(sentences)), key=lambda index: (scores[index], -index))
    return sentences[best] if scores[best] > 0 else sentences[0]


def spoken_reply(result) -> str:  # type: ignore[no-untyped-def]
    """What TTS says for a turn: the rendered voice variant, else the speakable transcript text."""
    spoken = getattr(result, "spoken_text", None)
    if spoken:
        return spoken
    return speakable(getattr(result, "assistant_text", "") or "")


__all__ = ["first_sentence", "relevant_sentence", "speakable", "spoken_reply", "vi_number"]
