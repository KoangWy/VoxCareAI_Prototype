"""Call languages: Vietnamese (vi-VN) and English (en-US), chosen by what the caller says first.

A phone call centre has no language menu. With speech configured for both languages the caller's first utterance
is heard by both recognizers and :func:`decide` picks the language whose recognizer heard words of that language
("xin chào" -> vi-VN, "hello" -> en-US). The choice holds for the rest of the call. Typed turns are judged on their
own text by :func:`detect_text_locale`.

The current locale travels in a context variable, so every customer-facing line (:mod:`voxcare.domain.copy`),
the voice rewrites (:mod:`voxcare.session.speech`) and the model prompts follow the call's language without
threading a parameter through every layer.
"""

from __future__ import annotations

import contextlib
import os
import re
import unicodedata
from collections.abc import Iterator
from contextvars import ContextVar

VI = "vi-VN"
EN = "en-US"
SUPPORTED = (VI, EN)

current_locale: ContextVar[str] = ContextVar("voxcare_locale", default=EN)
# The caller's own words for this turn (masked), when the rule layer works on a gloss of them (Vietnamese).
caller_words: ContextVar[str | None] = ContextVar("voxcare_caller_words", default=None)


def normalize_locale(value: str | None, default: str | None = None) -> str | None:
    if not value:
        return default
    lowered = value.strip().lower().replace("_", "-")
    if lowered in {"vi", "vi-vn", "vietnamese", "tieng viet", "tiếng việt"}:
        return VI
    if lowered in {"en", "en-us", "en-gb", "english"}:
        return EN
    return default


def default_locale() -> str:
    """The language for an ambiguous first utterance ("alô", a cough) and for text sessions with no evidence."""
    return normalize_locale(os.getenv("VOXCARE_DEFAULT_LOCALE"), VI) or VI


def fixed_call_locale() -> str | None:
    """``VOXCARE_CALL_LOCALE``: ``auto`` (default) detects the language per call; ``vi-VN`` / ``en-US`` fixes it."""
    raw = (os.getenv("VOXCARE_CALL_LOCALE") or "auto").strip().lower()
    return None if raw in {"", "auto"} else normalize_locale(raw)


def get_locale() -> str:
    return current_locale.get()


def is_vietnamese(locale: str | None = None) -> bool:
    return (locale or current_locale.get()) == VI


@contextlib.contextmanager
def use_locale(locale: str | None) -> Iterator[str]:
    token = current_locale.set(normalize_locale(locale, EN) or EN)
    try:
        yield current_locale.get()
    finally:
        current_locale.reset(token)


# --- language evidence ---------------------------------------------------------------------------------------
# Words each recognizer outputs for its own language at the start of a support call. Articles and fillers
# ("the", "a", "uh") are left out on purpose: the English model emits them for any unfamiliar sound
# (measured: Piper "Alô" -> en "the", vi "thư"; "Xin chào" -> en "the town").
_VI_WORDS = frozenset(
    """
    xin chào chao alô alo lô ơi dạ vâng ạ ạh à ừ nhé nha
    tôi mình em anh chị cô chú bác bạn
    cho hỏi muốn cần giúp xem kiểm tra được không có của là này đó với về bị
    đơn hàng mã giao nhận đổi trả hủy huỷ bảo hành sửa máy giặt tủ lạnh tivi điều hòa hoà lạnh
    sản phẩm chính sách lắp đặt hoàn tiền thanh toán khuyến mãi giá bao nhiêu khi nào đâu sao rồi
    cảm ơn tạm biệt nhân viên tổng đài hỗ trợ
    """.split()
)
_VI_PHRASES = ("xin chào", "chào", "cho hỏi", "cho tôi", "đơn hàng", "bảo hành", "đổi trả", "tôi muốn", "tôi cần")
_EN_WORDS = frozenset(
    """
    hello hi hey hiya morning afternoon evening good
    i i'm im my me you your we our yes no please thanks thank
    want need would like check order orders delivery deliver return refund warranty policy policies cancel
    where what when how why can could is are was does do help speak talk agent person
    tv fridge washer washing machine air conditioner price voucher product products
    """.split()
)
_EN_GREETINGS = frozenset({"hello", "hi", "hey", "hiya", "good"})
_VI_GREETINGS = ("xin chào", "chào", "alô", "alo", "a lô")
_WORD = re.compile(r"[^\W\d_]+(?:'[a-z]+)?", re.UNICODE)


def _words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFC", text).lower())


def language_evidence(text: str, locale: str) -> float:
    """How strongly ``text`` (heard by ``locale``'s recognizer) reads as that language: 0 = none.

    The share of words that belong to the language's call vocabulary, plus a bonus for a greeting at the start,
    which is how callers open ("hello, ..." / "xin chào, ..."). A recognizer forced onto the other language
    produces mostly out-of-vocabulary words, so its share stays low.
    """
    words = _words(text)
    if not words:
        return 0.0
    if locale == VI:
        hits = sum(1 for word in words if word in _VI_WORDS)
        lowered = " ".join(words)
        phrase_bonus = 0.25 * sum(1 for phrase in _VI_PHRASES if phrase in lowered)
        greeting = 1.0 if any(lowered.startswith(item) for item in _VI_GREETINGS) else 0.0
        return hits / len(words) + min(phrase_bonus, 0.75) + greeting
    hits = sum(1 for word in words if word in _EN_WORDS)
    greeting = 1.0 if words[0] in _EN_GREETINGS and (words[0] != "good" or len(words) > 1) else 0.0
    return hits / len(words) + greeting


def decide(heard: dict[str, str], *, default: str | None = None) -> tuple[str, bool]:
    """(locale, decided_on_evidence) from what each language's recognizer heard for the same audio.

    The higher evidence wins; with no evidence either way (or a tie) the default locale is used.
    """
    scores = {locale: language_evidence(text, locale) for locale, text in heard.items()}
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not ranked or ranked[0][1] <= 0.0 or (len(ranked) > 1 and abs(ranked[0][1] - ranked[1][1]) < 1e-9):
        return default or default_locale(), False
    return ranked[0][0], True


# How clearly the winning language's evidence must lead before one utterance may fix the call language. A short or
# hesitant opening scores low in both languages: measured on Piper "Let me think." the English model hears "let me
# think" (1/3: "me") and the Vietnamese model, depending on the synthesis, "loại xịn" (0) or "là suy suyển"
# (1/3: "là"), a tie that would fall to the default language and fail the whole English call. Real openings lead
# by far more ("hello ..." / "xin chào ..." carry the greeting bonus; "hi" vs "hai" is 2.0 vs 0).
CONFIDENT_MARGIN = 0.25  # the winner's lead in evidence
CONFIDENT_RATIO = 2.0  # and the winner scores at least this many times the runner-up


def is_confident(heard: dict[str, str]) -> bool:
    """Whether what the recognizers heard is clear enough to fix the call language now.

    False for a tie, for no evidence at all, and for a narrow lead (:data:`CONFIDENT_MARGIN`,
    :data:`CONFIDENT_RATIO`); :class:`voxcare.providers.asr.LanguageDetectingAsr` then defers the lock and decides on
    the caller's next words as well.
    """
    scores = sorted((language_evidence(text, locale) for locale, text in heard.items()), reverse=True)
    if not scores or scores[0] <= 0.0:
        return False
    runner_up = scores[1] if len(scores) > 1 else 0.0
    return scores[0] - runner_up >= CONFIDENT_MARGIN and scores[0] >= CONFIDENT_RATIO * runner_up


# --- switching language mid-call --------------------------------------------------------------------------------
# A call can change language after the first words fixed it: a Vietnamese caller who opened with "hello" (or whose
# "alô" was too short to read), or a caller who tries the other language. Both recognizers keep listening and each of
# the call recognizer's finals is compared with what the other one heard for the same audio. Switching the voice
# and wording of a call on a misheard line is worse than one answer in the wrong language, so the bar is higher
# than for the first decision. Calibrated on Piper speech through both Vosk models (2026-11-18):
# - a recognizer forced onto the other language produces function words ("like know is that are you" for
#   "Tủ lạnh LG giá bao nhiêu", 0.67 English evidence against 0.0 for the Vietnamese model's "du lịch như xã bằng
#   nhiều"), so the other reading must carry a word with content (an order, a product, a policy, a request);
# - fillers and short answers ("vâng", "dạ được", "ok em", "yes please") never switch: three words at least;
# - every real request in the calibration set switched when spoken in the other language, no misheard one did.
SWITCH_MIN_WORDS = 3
SWITCH_MIN_EVIDENCE = 0.3
_VI_CONTENT = frozenset(
    """
    đơn hàng mã giao nhận đổi trả hủy huỷ bảo hành sửa máy giặt tủ lạnh tivi điều hòa hoà sản phẩm chính sách
    lắp đặt hoàn tiền thanh toán khuyến mãi giá phí vận chuyển muốn cần hỏi giúp kiểm tra nhân viên tổng đài hỗ trợ
    """.split()
)
_EN_CONTENT = frozenset(
    """
    order orders package parcel delivery deliver delivered shipping ship track tracking status
    return returns refund refunds exchange warranty policy policies cancel repair broken install installation
    help speak talk agent person human representative invoice payment pay paid money address account
    tv television fridge refrigerator washer washing machine machines air conditioner conditioners
    price prices cost voucher discount discounts promotion product products
    """.split()
)


def should_switch(current: str, current_text: str, other: str, other_text: str) -> bool:
    """Whether one utterance clearly belongs to ``other`` rather than the call's ``current`` language.

    ``current_text`` is what the call's recognizer heard, ``other_text`` what ``other``'s recognizer heard for the
    same audio. Needs :data:`SWITCH_MIN_WORDS` words with at least one content word of ``other``'s language, at
    least :data:`SWITCH_MIN_EVIDENCE`, and the same lead as the first decision (:data:`CONFIDENT_MARGIN`,
    :data:`CONFIDENT_RATIO`).
    """
    if other == current:
        return False
    words = _words(other_text)
    if len(words) < SWITCH_MIN_WORDS:
        return False
    content = _VI_CONTENT if other == VI else _EN_CONTENT
    if not any(word in content for word in words):
        return False
    theirs = language_evidence(other_text, other)
    ours = language_evidence(current_text, current)
    return theirs >= SWITCH_MIN_EVIDENCE and theirs - ours >= CONFIDENT_MARGIN and theirs >= CONFIDENT_RATIO * ours


_VI_LETTERS = re.compile(r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]", re.I)


def _unmarked(word: str) -> str:
    return unicodedata.normalize("NFKD", word.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode()


# Typed text has no recognizer making up articles, so the words left out of the speech vocabularies count here: an
# English message is mostly function words ("Has ORD-1003 been delivered?", "Any Samsung TVs under 15 million?"
# scored 0 against 0 and fell to the Vietnamese default, call review 2026-11-18). Vietnamese typed without marks
# ("tivi bi soc man hinh thi lam sao", "toi can mua tu lanh") is read by its unmarked forms. A word that is both
# ("can" = cần, "do" = đó, "a" = ạ) counts for both languages and decides nothing.
_EN_TYPED = (
    _EN_WORDS
    | _EN_CONTENT
    | frozenset(
        """
        the a an any some of to for in on at by with from about under over below above than as if or and but so
        has have had been be being am were did done does doesn't don't didn't isn't aren't wasn't won't can't
        it its it's this that these those there here which who whose whom much many more most less few
        show tell give send let know think see got get buy bought sell sold still already yet ever never just also
        new cheap cheaper cheapest best inches million thousand budget model models stock available
        tvs fridges washers microwave microwaves oven ovens rice cooker cookers fryer soundbar
        lot okay ok bye goodbye sorry great thanks thank huh pardon
        """.split()
    )
)
_VI_TYPED = frozenset(_unmarked(word) for word in _VI_WORDS | _VI_CONTENT) | frozenset(
    """
    khong ko k dc duoc gi nao nay kia roi chua nua thi ma nen vay sao lam bi hu hong mua ban bao nhieu
    hang don toi minh ban shop oi nhe nha ah da vang u ok oke cam on loi man hinh tieng nuoc chay kem xin chao alo
    """.split()
)


def _typed_evidence(words: list[str]) -> tuple[float, float]:
    en = sum(1 for word in words if word in _EN_TYPED) / len(words)
    vi = sum(1 for word in words if word in _VI_TYPED) / len(words)
    return en, vi


def text_locale_evidence(text: str) -> str | None:
    """The language a typed message shows, or None when it shows none (a filler such as "uh" or "hmm", a bare code).

    Vietnamese letters or vocabulary -> vi-VN; English vocabulary -> en-US. Fillers both languages type ("uh", "um",
    "hmm", "ok") count for neither: an English caller's "uh" fixed the call in Vietnamese (call review 2026-11-22).
    """
    if _VI_LETTERS.search(text):
        return VI
    words = _words(text)
    typed_en, typed_vi = _typed_evidence(words) if words else (0.0, 0.0)
    # the speech evidence keeps its greeting bonus ("hello ..." / "xin chao ...")
    vi = language_evidence(text, VI) + typed_vi
    en = language_evidence(text, EN) + typed_en
    if en > vi:
        return EN
    if vi > en:
        return VI
    return None


def has_vietnamese_letters(text: str) -> bool:
    """Whether ``text`` has a Vietnamese letter (ă â đ ê ô ơ ư or a tone mark): Vietnamese words in it for sure."""
    return bool(_VI_LETTERS.search(text))


_VI_CONTENT_UNMARKED = frozenset(_unmarked(word) for word in _VI_CONTENT)
TYPED_SWITCH_SHARE = 0.6  # the other language's share of the words in a typed line that changes the call language
TYPED_SWITCH_OWN_MAX = 0.25  # and the call language's share at most


def should_switch_typed(current: str, text: str) -> bool:
    """Whether a typed line is written in the other language, clearly enough to change the call language.

    The typed counterpart of :func:`should_switch`, with the same bar: :data:`SWITCH_MIN_WORDS` words, a content
    word of the other language, and most words in it (:data:`TYPED_SWITCH_SHARE`) with few of the call's own
    (:data:`TYPED_SWITCH_OWN_MAX`). Mixed lines stay in the call language: "Tôi muốn check order ORD-1002" in a
    Vietnamese call, "I want to hủy order ORD-1001" in an English one; so do short answers ("ok", "thanks, bye").
    """
    words = _words(text)
    if len(words) < SWITCH_MIN_WORDS:
        return False
    marked = [word for word in words if _VI_LETTERS.search(word)]
    vi_words = [word for word in words if word in marked or word in _VI_TYPED]
    en_words = [word for word in words if word not in marked and word in _EN_TYPED]
    if current == VI:
        other, own = en_words, vi_words
        content = any(word in _EN_CONTENT for word in en_words)
    else:
        other, own = vi_words, en_words
        content = any(word in _VI_CONTENT or _unmarked(word) in _VI_CONTENT_UNMARKED for word in vi_words)
    return content and len(other) >= TYPED_SWITCH_SHARE * len(words) and len(own) <= TYPED_SWITCH_OWN_MAX * len(words)


# --- the caller's number ---------------------------------------------------------------------------------------
# A phone call arrives with the caller's number before anyone speaks, so the opening can be said in the language
# the number suggests: a Vietnamese number (+84, or the national 0xxxxxxxxx form some trunks send) hears the
# Vietnamese opening, another country's number the English one. It is only a hint: the caller's first words still
# decide the call language (an English speaker on a Vietnamese SIM is answered in English), and it settles a tie.
# Twilio sends a withheld number as "+266696687" ("ANONYMOUS" on a keypad) or "anonymous": no hint.
_WITHHELD_NUMBERS = frozenset({"+266696687", "266696687", "anonymous", "restricted", "unknown", "private"})


def caller_number_locale(number: str | None) -> str | None:
    """The language a caller's number suggests, or None (no number, withheld, or ``VOXCARE_CALLER_LANGUAGE=off``)."""
    if not number or (os.getenv("VOXCARE_CALLER_LANGUAGE") or "on").strip().lower() in {"off", "0", "false", "no"}:
        return None
    compact = re.sub(r"[\s().\-]", "", str(number)).lower()
    if compact in _WITHHELD_NUMBERS:
        return None
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if not re.fullmatch(r"\+?\d{6,15}", compact):
        return None
    if compact.startswith("+84") or re.fullmatch(r"0\d{9}", compact):
        return VI
    if compact.startswith("+"):
        return EN
    return None


def detect_text_locale(text: str, *, default: str | None = None) -> str:
    """The language of a typed message (:func:`text_locale_evidence`), ``default`` when it shows none."""
    return text_locale_evidence(text) or default or default_locale()


__all__ = [
    "CONFIDENT_MARGIN",
    "CONFIDENT_RATIO",
    "EN",
    "SUPPORTED",
    "VI",
    "caller_number_locale",
    "caller_words",
    "current_locale",
    "decide",
    "default_locale",
    "detect_text_locale",
    "fixed_call_locale",
    "get_locale",
    "has_vietnamese_letters",
    "is_confident",
    "is_vietnamese",
    "language_evidence",
    "normalize_locale",
    "should_switch",
    "should_switch_typed",
    "text_locale_evidence",
    "use_locale",
]
