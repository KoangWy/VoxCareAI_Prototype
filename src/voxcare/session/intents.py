"""Deterministic intent detectors for the sub-dialogues the model never drives.

The model plans *read* tool calls. Four kinds of turn are decided by rules
instead, because the design fixes their wording or forbids model control:

- confirmations and withdrawals of a previewed write (writes are never exposed to the LLM);
- the open-policy-decision topics, whose fallback line is the **only** permitted answer (D§8.4);
- the bounded after-sales diagnosis (D§9.3), whose questions are verbatim;
- explicit requests for a person, and the UC-23 resume question.

All patterns run on the masked transcript (implementation choice).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from ..domain.rules import brands_in, product_categories_in

ORDER_CODE_IN_TEXT = re.compile(r"\bORD-\d{4}\b", re.I)
TRACKING_CODE_IN_TEXT = re.compile(r"\b(?:GHN|GHTK|VTP)-VN-\d{4,}\b", re.I)

YES = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|sure|correct|confirm(?:ed)?|i\s+confirm|please\s+do|go\s+ahead|do\s+it|ok(?:ay)?|"
    r"that'?s\s+right|right|absolutely|please|(?:i\s+)?agreed?)\b",
    re.I,
)
DONT_KNOW = re.compile(
    r"^\s*(?:no|nope|nah|i\s+(?:don'?t|do\s+not)\s+know|not\s+sure|no\s+idea|i'?m\s+not\s+sure|"
    r"nothing|it\s+just\s+(?:doesn'?t|does\s+not|won'?t)\s+work)\b[\s.!?]*$",
    re.I,
)
_GIBBERISH_TOKEN = re.compile(r"^[^aeiouy]{3,}$|[^aeiouy\W\d]{4,}")
_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")


def _gibberish(word: str) -> bool:
    if len(word) == 1:
        return True
    if len(word) >= 3 and any(word in row or word[::-1] in row for row in _KEYBOARD_ROWS):
        return True
    return bool(_GIBBERISH_TOKEN.search(word)) and word not in {"hmm", "hmmm", "shh", "psst"}


def unclear_text(text: str) -> bool:
    """Keyboard mash or no words at all ("jsdlf", "ákdjl", "???"): not an answer to anything (heuristic)."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z]+", plain)
    if not words:
        return True
    return len(words) <= 3 and all(_gibberish(word) for word in words)


NO = re.compile(
    r"^\s*(?:no|nope|nah|don'?t|do\s+not|stop|wait|never\s*mind|not\s+now|leave\s+it|cancel\s+(?:that|it)|"
    r"keep\s+it)\b",
    re.I,
)
WITHDRAW = re.compile(
    r"\b(?:wait|stop|hold\s+on|don'?t\s+(?:cancel|change|move|do)|do\s+not\s+(?:cancel|change|move|do)|"
    r"never\s*mind|withdraw|call\s+(?:it|that)\s+off|keep\s+(?:it|my\s+order))\b",
    re.I,
)
HUMAN = re.compile(
    r"\b(?:speak|talk|connect|put\s+me\s+through|transfer\s+me|let\s+me\s+speak)\b.{0,40}\b(?:human|person|agent|"
    r"representative|supervisor|manager|someone|somebody|operator|staff)\b|\b(?:human|real\s+person|live\s+agent|"
    r"representative|supervisor)\s*(?:please|now|right\s+now)?\s*[!.?]*\s*$"
    # "i need some representative to help me with this problem" (live log SES-2c52b930, turn 9)
    r"|\b(?:need|want)\s+(?:an?\s+|some\s+|your\s+|the\s+)?(?:human(?:\s+agent)?|representative|real\s+person|"
    r"live\s+agent|supervisor|operator)\b",
    re.I,
)
RMA_STATUS = re.compile(
    r"\b(?:status|update|progress|where\s+is)\b.{0,40}\b(?:rma|repair|warranty\s+claim|service\s+(?:ticket|request)|"
    r"technician\s+visit|replacement\s+request)\b|"
    # the claim named first: "my warranty claim, where is it?" and the Vietnamese gloss "warranty claim my where is"
    r"\b(?:rma|repair\s+request|warranty\s+claim|service\s+(?:ticket|request)|replacement\s+request)\b.{0,40}"
    r"\b(?:status|progress|where\s+is)\b",
    re.I,
)

CANCEL = re.compile(r"\bcancel(?:l?ing|l?ed|lation)?\b", re.I)
REINSTATE = re.compile(r"\b(?:reinstate|re-?activate|restore|un-?cancel|undo\s+(?:the\s+)?cancel\w*)\b", re.I)
RESCHEDULE = re.compile(
    r"\b(?:reschedule|re-schedule|move|push|postpone|change)\b.{0,40}\b(?:deliver\w*|slot|window|date|day|to\s+"
    r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|next))\b|\breschedule\b",
    re.I,
)
ADDRESS_CHANGE = re.compile(r"\b(?:change|update|correct)\b.{0,30}\b(?:delivery\s+)?address\b", re.I)

OPD_REFUND_TURNAROUND = re.compile(
    r"\b(?:when|how\s+long|how\s+many\s+days|how\s+soon)\b.{0,50}\brefund|\brefund\b.{0,40}\b(?:take|arrive|come\s+back|"
    r"processed|reach|land|turnaround)\b",
    re.I,
)
OPD_VOLUNTARY_RETURN = re.compile(
    r"\b(?:change(?:d)?\s+(?:of\s+|my\s+)mind|don'?t\s+(?:like|want|need)\s+it|no\s+longer\s+(?:want|need)|voluntar\w+|"
    r"not\s+defective|(?:does|do|did)\s*n[o']?t\s+fit)\b",
    re.I,
)
OPD_COSMETIC = re.compile(
    r"\b(?:scratch(?:ed|es)?|dent(?:ed|s)?|cosmetic|scuff(?:ed)?|(?:box|packaging|carton)(?:\s+\w+){0,2}?\s+"
    r"(?:damaged|torn|crushed|broken|dented)|damaged\s+(?:box|packaging|carton))\b",
    re.I,
)
OPD_BEYOND_30KM = re.compile(
    r"\b(?:3[1-9]|[4-9]\d|\d{3,})\s*(?:km|kms|kilomet\w+)\b|\b(?:beyond|more\s+than|over|outside)\s+30\s*(?:km|kilomet\w+)",
    re.I,
)
RETURN_WORDS = re.compile(r"\b(?:return|send\s+(?:it\s+)?back|refund)\w*\b", re.I)

DIAG_EXCHANGE = re.compile(r"\b(?:exchange|replace\w*|swap|1[- ]for[- ]1|one[- ]for[- ]one|new\s+one)\b", re.I)
DIAG_RETURN = re.compile(r"\b(?:return|refund|money\s+back)\b", re.I)
DIAG_REPAIR = re.compile(r"\b(?:repair|fix|warranty|technician)\b", re.I)
WASHER_CONTEXT = re.compile(r"\b(?:washer|washing\s+machine|laundry|drum|spin)\b", re.I)

# Repair intake: a fault or repair request about a product, without a recognised symptom yet.
REPAIR_REQUEST = re.compile(
    r"\b(?:repair\w*|fix(?:ed|ing)?|broken|breaks?\s+down|not\s+working|(?:does\s*n[o']?t|won'?t)\s+(?:work|start|"
    r"turn\s+on|spin|drain)|stopped\s+working|faulty|malfunction\w*)\b",
    re.I,
)
# Policy vocabulary: used only when the model proposed no tool (a fallback, never ahead of the model).
POLICY_TOPIC = {
    # "serviced at home or do I bring it in?" asks where warranty service happens (scenario review 2026-11-20)
    "WARRANTY": re.compile(
        r"\b(?:warrant\w*|guarantee\w*|serviced|service\s+cent(?:er|re)s?|in-home|(?<!not\s)at\s+home|"
        r"home\s+(?:service|repair)|bring\s+(?:it|them)\s+in)\b",
        re.I,
    ),
    "RETURNS": re.compile(r"\b(?:returns?|returning|refunds?|exchanges?|replacements?|send\s+(?:it\s+)?back)\b", re.I),
    "SHIPPING": re.compile(
        r"\b(?:shipping|freight)\b|\b(?:charges?|pay|costs?|fees?|free)\b.{0,25}\bdeliver\w*|"
        r"\bdeliver\w*\b.{0,25}\b(?:fees?|costs?|charges?|free|policy|polic(?:y|ies))\b|"
        r"\b(?:can(?:not|'t)\s+(?:reach|contact)\s+me|unreachable)\b",
        re.I,
    ),
    "INSTALLATION": re.compile(r"\b(?:install(?!ments?\b)\w*|mounting|set\s*up)\b", re.I),
    "ORDERS": re.compile(
        r"\bcancel\w*\b.{0,20}\b(?:polic(?:y|ies)|rules?|allowed|possible|after)\b|\bpayment\s+methods?\b|"
        r"\bpay\s+(?:by|with)\b|\bvoucher\s+(?:rules?|terms|conditions)\b",
        re.I,
    ),
    "SUPPORT": re.compile(
        r"\b(?:privacy|personal\s+(?:data|information)|my\s+data|data\s+protection)\b|"
        r"\bare\s+you\s+(?:a\s+)?(?:robot|bot|machine|real\s+person|human|an?\s+ai)\b",
        re.I,
    ),
}
POLICY_WORD = re.compile(r"\b(?:polic(?:y|ies)|rules?|terms|conditions)\b", re.I)
VOUCHER_LIST = re.compile(
    r"\b(?:vouchers?|promo(?:tion)?s?|discounts?|coupons?|deals?|offers?)\b.{0,40}\b(?:available|current\w*|have|"
    r"any|list|now|running)\b|\b(?:what|which|any)\b.{0,25}\b(?:vouchers?|promo(?:tion)?s?|discounts?|coupons?)\b",
    re.I,
)
# not the privacy mask's own tokens ("deliver to my home" -> "deliver to [REDACTED_ADDRESS]")
VOUCHER_CODE_IN_TEXT = re.compile(r"\b(?!REDACTED_)[A-Z][A-Z0-9]+_[A-Z0-9_]+\b")

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = (
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
)  # fmt: skip


# Purchase requests. Placing an order is out of scope for the assistant (supervisor feedback of 2026-09-21 and
# 2026-09-28): the request is recorded for VoxCom staff. An explicit order phrase always counts; "I want to buy"
# counts only when a product is named or was just discussed, so "I want to buy a TV, what do you have?" stays a
# pre-purchase question the assistant answers.
PURCHASE_EXPLICIT = re.compile(
    r"\b(?:place|make|put\s+in|submit)\s+(?:an?\s+)?(?:new\s+)?order\b"
    r"|\badd\b.{0,40}\bto\s+(?:my\s+)?(?:cart|basket)\b"
    r"|\bcheckout\b",
    re.IGNORECASE,
)
# A commitment that points at a product ("I'll take it", "buy that one"): needs a product named or just shown.
PURCHASE_COMMIT = re.compile(
    r"\bi(?:'ll|\s+will)\s+(?:take|buy|order|go\s+with)\b"
    r"|\b(?:buy|order|purchase)\s+(?:it|this|that|them|this\s+one|that\s+one)\b",
    re.IGNORECASE,
)
PURCHASE_WANT = re.compile(
    r"\b(?:i(?:'d|\s+would)?|we(?:'d|\s+would)?)\s+(?:like|want|need)\s+to\s+(?:order|buy|purchase)\b"
    r"|\b(?:can|could|may)\s+(?:i|we)\s+(?:order|buy|purchase)\b"
    r"|\bi\s+want\s+(?:to\s+)?(?:buy|order)\b",
    re.IGNORECASE,
)
# "I want to buy" with nothing else named; "I want order status for ORD-1002" is not one (scenario review 2026-11-20)
PURCHASE_BARE = re.compile(
    r"^\W*(?:(?:okay|ok|so|um|uh|well|hi|hello|yes|yeah)\W+)*"
    r"(?:i(?:'d|\s+would)?|we(?:'d|\s+would)?)\s+(?:like|want|need)\s+(?:to\s+)?(?:order|buy|purchase)"
    r"(?:\s+(?:something|a\s+product|some\s+products|from\s+you|now|please))*\W*$",
    re.IGNORECASE,
)
_ASKS_HOW = re.compile(
    r"\bhow\s+(?:do|does|can|could|should|would)\s+(?:i|we|you|one|customers?)\b|\bhow\s+to\b|"
    r"\bwhat(?:'s|\s+is)\s+the\s+(?:process|way|procedure)\b|"
    # "Đặt hàng như thế nào?" glosses as "place an order how?": the question word comes last in Vietnamese
    r"\bhow\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_PURCHASE_DEICTIC = re.compile(r"\b(?:it|this|that|them|one|the\s+(?:first|second|cheaper|other))\b", re.IGNORECASE)
_PAST_PURCHASE = re.compile(r"\b(?:before|earlier|previous(?:ly)?|last\s+(?:time|month|year)|already)\b", re.IGNORECASE)


def purchase_request(text: str, *, products_in_context: bool = False) -> bool:
    """True when the caller asks to buy, rather than asking about a past purchase or browsing."""
    if ORDER_CODE_IN_TEXT.search(text) or _PAST_PURCHASE.search(text):
        return False
    if PURCHASE_EXPLICIT.search(text):
        # "How do I place an order?" asks how ordering works (clause 5.1), it does not ask for a sales callback
        return not _ASKS_HOW.search(text)
    if not (PURCHASE_WANT.search(text) or PURCHASE_COMMIT.search(text)):
        return False
    sku_named = re.search(r"\b[A-Z]{2}-[A-Z]{2,4}-\d{2,3}(?:-[A-Z]{2})?\b", text, re.IGNORECASE)
    named = bool(brands_in(text)) or bool(sku_named)
    return named or (products_in_context and bool(_PURCHASE_DEICTIC.search(text)))


def policy_category(text: str) -> str | None:
    """The policy category a question names (ALL when it names several), or ``None``."""
    topics = [name for name, pattern in POLICY_TOPIC.items() if pattern.search(text)]
    if not topics:
        return "ALL" if POLICY_WORD.search(text) else None
    return topics[0] if len(topics) == 1 else "ALL"


_VAGUE_FILLER = re.compile(
    r"\b(?:what|which|are|is|the|your|you|voxcom'?s?|me|tell|about|all|can|could|please|i|want|to|know|would|like|"
    r"hello|hi|hey|do|have|any|show|list|give|explain|polic(?:y|ies)|rules?|terms|conditions|and|of|store|shop)\b|[?.!,']",
    re.I,
)


def vague_policy_question(text: str) -> bool:
    """'Tell me your policies': a policy word and nothing that names a topic, product or brand."""
    if not POLICY_WORD.search(text) or any(pattern.search(text) for pattern in POLICY_TOPIC.values()):
        return False
    if product_categories_in(text):
        return False
    return not _VAGUE_FILLER.sub(" ", text).strip()


def repair_request(text: str) -> bool:
    """A repair/fault request about a product that is not a policy question (those go to the policy tool).

    "my TV is not working", "I need some support with my television", "I have some problems with my own TV",
    "my washing machine's pipe is broken and water is leaking" (log SES-b084bbd8, turns 2, 3, 12).
    """
    # "it is faulty, can I exchange it for a new one?" asks the return terms (scenario review 2026-11-18)
    if POLICY_WORD.search(text) or POLICY_TOPIC["WARRANTY"].search(text) or POLICY_TOPIC["RETURNS"].search(text):
        return False
    if not (REPAIR_REQUEST.search(text) or PRODUCT_PROBLEM.search(text) or fault_in(text)):
        return False
    return bool(product_categories_in(text))


# "support with my television", "problems with my own TV", "an issue with the fridge"
PRODUCT_PROBLEM = re.compile(
    r"\b(?:problems?|issues?|trouble|faults?|support|help|something\s+wrong)\b.{0,25}\b(?:with|on|in)\s+"
    r"(?:my|the|our|this|that)\b|"
    # "I need help with my TV" / "Tôi cần hỗ trợ về cái tivi" -> "i need help TV" (scenario review 2026-11-20)
    r"\b(?:need|want)\s+(?:some\s+)?(?:help|support)\s+(?:with\s+|for\s+|about\s+)?(?:my\s+|the\s+|our\s+|a\s+)?"
    r"(?:tvs?|televisions?|fridges?|refrigerators?|washers?|washing\s+machines?|air\s*con\w*)\b",
    re.I,
)

# Faults the bounded diagnosis (washer E4/spin only) does not cover: recognised so the caller is not asked to
# describe them again, then offered a technician request (implementation choice; log SES-b084bbd8).
_FAULTS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "NO_POWER",
        "your {product} not turning on",
        re.compile(
            r"\b(?:(?:won'?t|will\s+not|does\s*n[o']?t|do\s*n[o']?t|is\s*n[o']?t|not|can'?t|cannot)\s+"
            r"(?:\w+\s+)?(?:turn(?:ing)?|switch(?:ing)?|go(?:ing)?|come?(?:ing)?|power(?:ing)?|start(?:ing)?)\s+on|"
            r"no\s+power|(?:is|it'?s)\s+dead|won'?t\s+start|does\s*n[o']?t\s+start)\b",
            re.I,
        ),
    ),
    (
        "NO_PICTURE",
        "the picture problem on your {product}",
        re.compile(
            r"\b(?:no\s+(?:picture|image|display)|(?:black|blank)\s+screen|screen\s+is\s+(?:black|blank)|"
            r"(?:lines?|stripes?)\s+(?:on|across)\s+(?:the|my)(?:\s+(?:tv|television))?\s+screen)\b",
            re.I,
        ),
    ),
    (
        "NO_SOUND",
        "the sound problem on your {product}",
        re.compile(r"\b(?:no\s+(?:sound|audio)|can'?t\s+hear|mute[ds]?)\b", re.I),
    ),
    (
        "LEAK",
        "the water leak from your {product}",
        re.compile(
            r"\b(?:leak\w*|water\s+(?:is\s+)?(?:all\s+)?(?:over|on)\s+the\s+floor|"
            r"(?:pipe|hose)\s+(?:is\s+|has\s+)?(?:broken|burst|cracked|split)|(?:broken|burst|cracked)\s+(?:pipe|hose))",
            re.I,
        ),
    ),
    (
        "NOT_COOLING",
        "your {product} not cooling",
        re.compile(r"\b(?:not|isn'?t|doesn'?t|stopped)\s+(?:cool|cold|freez)\w*|\bwarm\s+inside\b", re.I),
    ),
    ("FLICKER", "the flickering screen on your {product}", re.compile(r"\bflicker\w*", re.I)),
    ("NOT_DRAINING", "your {product} not draining", re.compile(r"\b(?:won'?t|not|doesn'?t)\s+drain\w*", re.I)),
    (
        "NOISE",
        "the noise from your {product}",
        re.compile(r"\b(?:nois\w*|loud\s+sound|rattl\w*|bang(?:s|ing)?\b|grind\w*|vibrat\w*)", re.I),
    ),
    (
        "ERROR_CODE",
        "the error on your {product}",
        re.compile(r"\b(?:error(?:\s+code)?|shows?\s+(?:an?\s+)?code)\b", re.I),
    ),
)


def fault_in(text: str) -> tuple[str, str] | None:
    """(code, phrase template) of a recognised fault outside the diagnosis tree, or None."""
    for code, phrase, pattern in _FAULTS:
        if pattern.search(text):
            return code, phrase
    return None


# A whole-turn goodbye or "no thanks" (log SES-b084bbd8, turns 8 and 15: "no", "no thank you" after "anything else?"
# had been planned as a new handoff request).
CLOSING = re.compile(
    # an opening "hello," may come first ("Hello, thanks, bye"); "no, goodbye" closes as well (call review 2026-11-17)
    r"^\s*(?:(?:hello|hi|hey)\s*,?\s*)?"
    r"(?:(?:no|nope|nah)(?:\s*,?\s*(?:thanks?|thank\s+you(?:\s+(?:so|very)\s+much)?|that'?s\s+(?:all|it)|"
    r"that\s+is\s+(?:all|it)|i'?m\s+(?:good|fine|ok(?:ay)?)|nothing\s+(?:else|more)|bye|goodbye))*|"
    r"(?:that'?s|that\s+is)\s+(?:all|it|everything)(?:\s*,?\s*thanks?|\s*,?\s*thank\s+you)?|"
    r"nothing\s+(?:else|more)(?:\s*,?\s*thanks?|\s*,?\s*thank\s+you)?|"
    # "thanks a lot", "thank you for your help", "many thanks" (scenario review 2026-11-18)
    r"(?:ok(?:ay)?|great|perfect|alright|all\s+right|good)?\s*,?\s*(?:many\s+)?(?:thanks?|thank\s+you)"
    r"(?:\s+(?:so|very)\s+much|\s+a\s+(?:lot|bunch|ton)|"
    r"\s+for\s+(?:your|the|all\s+your)\s+help|\s+for\s+helping(?:\s+me)?)?"
    r"(?:\s*,?\s*(?:bye|goodbye))?|"
    # "no need, I want to end the call here" ("Không cần, tôi muốn kết thúc cuộc trò chuyện ở đây"; live log
    # 2026-11-20, read as declining a resume offer and answered with the help menu)
    r"(?:(?:no(?:\s+(?:need|thanks?|thank\s+you))?|ok(?:ay)?|alright|all\s+right)\s*,?\s*)?(?:(?:i\s+(?:want|would\s+like)\s+to|"
    r"let'?s|please)\s+)?(?:end|finish|stop)\s+(?:the|this)\s+(?:call|conversation|chat)(?:\s+(?:here|now))?|"
    r"(?:(?:ok(?:ay)?|alright|all\s+right|yes|yeah|yep)\s*,?\s*)?(?:bye|goodbye)(?:\s+(?:bye|now))?)[\s.!,]*$",
    re.I,
)
# "as I said in earlier response" (log SES-b084bbd8, turn 13): the answer is in an earlier turn
REFERS_BACK = re.compile(
    r"\b(?:as\s+i\s+(?:said|told\s+you|mentioned|explained)|i\s+(?:already\s+)?(?:said|told\s+you|mentioned)|"
    r"(?:said|told\s+you|mentioned)\s+(?:it\s+)?(?:earlier|before|already)|in\s+my\s+(?:last|earlier|previous)|"
    r"earlier\s+(?:response|message|answer))\b",
    re.I,
)
# "record it", "log them", "please file the request": a yes to "Would you like me to record a request?"
RECORD_IT = re.compile(
    r"\b(?:record|log|file|submit|create|open|raise|book)\s+(?:it|them|that|one|the\s+request|a\s+request|the\s+ticket)\b",
    re.I,
)
THANKS = re.compile(r"\b(?:thanks?|thank\s+you)\b", re.I)
# "ORD-1003 says delivered but I never got it" (scenario review 2026-11-18): a delivery dispute, not a status check
NOT_RECEIVED = re.compile(
    r"\b(?:never|not|haven'?t|hasn'?t|didn'?t|have\s+not|has\s+not|did\s+not)\s+(?:yet\s+)?"
    r"(?:got|gotten|get|receive[ds]?|arrived?|come)\b|\bnothing\s+(?:has\s+)?(?:arrived|came)\b",
    re.I,
)
BYE = re.compile(r"\b(?:(?:good)?bye|(?:end|finish|stop)\s+(?:the|this)\s+(?:call|conversation|chat))\b", re.I)

# --- everyday call turns (realistic-call review 2026-11-17) -------------------------------------------------------
# "Alô" / "Xin chào" / "hello" on its own: a greeting back, not "I didn't understand".
GREETING_ONLY = re.compile(
    r"^\s*(?:(?:hello|hi|hey|good\s+(?:morning|afternoon|evening))[\s,.!?]*)+(?:(?:there|voxcom|voxcare)[\s,.!?]*)?$|"
    # "Hi, is this VoxCom?" (scenario review 2026-11-18): the opening check, answered like a greeting
    r"^\s*(?:(?:hello|hi|hey)[\s,.!?]*)?(?:is\s+(?:this|that|it)|am\s+i\s+(?:speaking|talking)\s+(?:to|with))\s+"
    r"(?:the\s+)?(?:voxcom|voxcare)(?:\s+(?:shop|store))?[\s,.!?]*$",
    re.I,
)
# "yes" / "ok" / "no" with no question pending (after "nothing needs to change", after a ticket was read out).
BARE_ACK = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|ok(?:ay)?|sure|alright|all\s+right|right|correct|got\s+it|i\s+see|understood|no|nope|"
    r"nah)(?:[\s,.!]+(?:yes|ok(?:ay)?|sure|thanks?|thank\s+you|got\s+it|i\s+see|understood))*[\s,.!]*$",
    re.I,
)
COMPLAINT = re.compile(
    r"\b(?:late|delayed|upset|angry|furious|frustrated|disappointed|complain\w*|terrible|awful|horrible|unacceptable|"
    r"rude|worst|fed\s+up|bad\s+service)\b",
    re.I,
)
ARE_YOU_A_BOT = re.compile(
    r"\bare\s+you\s+(?:an?\s+)?(?:robot|bot|machine|human|person|real(?:\s+person)?|ai|automated|computer)\b"
    r"|\b(?:am\s+i|is\s+this)\s+(?:talking|speaking)?\s*(?:to|with)?\s*(?:an?\s+)?(?:robot|bot|machine|real\s+person|"
    r"human)\b",
    re.I,
)
_ASKS_FOR_PERSON = re.compile(r"\b(?:speak|talk|connect|transfer|put\s+me|let\s+me)\b", re.I)
OUT_OF_DOMAIN = re.compile(
    r"\b(?:weather|news|football|soccer|lottery|stock\s+market|horoscope|joke|politics|recipe|movie|song)s?\b", re.I
)
UNSUPPORTED_PRODUCT = re.compile(
    r"\b(?:iphones?|smartphones?|mobile\s+phones?|cell\s*phones?|laptops?|macbooks?|ipads?|tablets?|computers?|"
    r"cameras?|motorbikes?|cars|clothes|shoes)\b"
    r"|\b(?:sell|buy|have|carry|price\s+of)\b[^.?!]{0,30}\bphones?\b(?!\s+numbers?)",
    re.I,
)
OPENING_HOURS = re.compile(
    r"\b(?:opening\s+hours|business\s+hours|closing\s+time|hours\s+of\s+operation|hotline\s+hours|"
    r"(?:what\s+time|when)\s+(?:is|does)\s+the\s+hotline\s+(?:open|close)|"
    r"what\s+time\s+(?:do|does|are|is)\s+(?:you|the\s+store|it|voxcom)\s+(?:open|close)|"
    r"when\s+(?:do|does|are|is)\s+(?:you|the\s+store|voxcom)\s+(?:open|close))\b",
    re.I,
)


def are_you_a_bot(text: str) -> bool:
    """ "Are you a real person?" is a question about the assistant, not a request for an agent."""
    return bool(ARE_YOU_A_BOT.search(text)) and not _ASKS_FOR_PERSON.search(text)


ANYTHING_ELSE = re.compile(r"(?:\banything\s+else\b|\bhỗ\s+trợ\s+gì\s+thêm\b|\bgì\s+khác\b)[^.?!]*\?\s*$", re.I)

# "some information on washing machines", "what TVs do you have": with a product category, a catalog search
# (live test 2026-11-15, O8: the model asked instead of searching, then promised a search it never ran)
BROWSE_WORDS = re.compile(
    r"\b(?:information|info|details?|options?|range|selection|best|what\s+(?:\w+\s+)?do\s+you\s+(?:have|sell)|"
    r"looking\s+for|interested\s+in|tell\s+me\s+about)\b",
    re.I,
)

# A turn that names something to look up: the keyword planner may run on it even when the model chose to ask a
# question instead (otherwise the model's question is kept; log SES-b084bbd8, turns 2-3).
EXPLICIT_LOOKUP = re.compile(
    r"\b(?:ORD-\d{4}|price\w*|cost\w*|how\s+much|cheap\w*|budget|show\s+me|list|compare|comparison|recommend\w*|"
    r"models?|in\s+stock|available|buy|track\w*|where\s+is|order\s+status|voucher|discount|promo\w*|VOXCOM_\w+)\b",
    re.I,
)


def order_code_in(text: str) -> str | None:
    match = ORDER_CODE_IN_TEXT.search(text)
    return match.group(0).upper() if match else None


def opd_topic(text: str) -> str | None:
    """The OPD row a question falls under, if any (D§8.4). OPD-03 is decided in the write flow."""
    if OPD_REFUND_TURNAROUND.search(text):
        return "OPD-02"
    if OPD_VOLUNTARY_RETURN.search(text) and RETURN_WORDS.search(text):
        return "OPD-01"
    if OPD_COSMETIC.search(text):
        return "OPD-05"
    if OPD_BEYOND_30KM.search(text):
        return "OPD-06"
    return None


def write_intent(text: str) -> str | None:
    """Cancel | Reinstate | Reschedule | AddressChange, for a request naming (or implying) an order."""
    if REINSTATE.search(text):
        return "Reversal"
    if ADDRESS_CHANGE.search(text):
        return "AddressChange"
    if RESCHEDULE.search(text) and not CANCEL.search(text):
        return "Reschedule"
    if CANCEL.search(text) and not re.search(r"\bcancel\w*\s+(?:policy|fee|fees|rules?)\b", text, re.I):
        return "Cancel"
    return None


def parse_target_date(text: str, today: date) -> date | None:
    """ "next Monday" / "Monday" / "tomorrow" / "October 19" / "19 October" / "2026-10-19" against the anchor."""
    lowered = text.lower()
    iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", lowered)
    if iso:
        return date(int(iso[1]), int(iso[2]), int(iso[3]))
    if re.search(r"\btomorrow\b", lowered):
        return today + timedelta(days=1)
    for index, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", lowered):
            delta = (index - today.weekday()) % 7 or 7
            return today + timedelta(days=delta)
    for index, name in enumerate(_MONTHS, start=1):
        match = re.search(
            rf"\b{name}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b|\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{name}\b", lowered
        )
        if match:
            day = int(match.group(1) or match.group(2))
            candidate = date(today.year, index, day)
            return candidate if candidate >= today else date(today.year + 1, index, day)
    match = re.search(r"\bthe\s+(\d{1,2})(?:st|nd|rd|th)\b", lowered)
    if match:
        day = int(match.group(1))
        candidate = date(today.year, today.month, day)
        if candidate <= today:
            month = today.month % 12 + 1
            candidate = date(today.year + (today.month == 12), month, day)
        return candidate
    return None


_ADDRESS_IS = re.compile(
    r"\b(?:new\s+)?(?:delivery\s+)?address\s+(?:is|will\s+be|should\s+be)\s+(.+?)(?:,?\s+(?:please|and|so|could|can)\b|"
    r"[.?!]*$)",
    re.I,
)
ADDRESS_SHAPE = re.compile(
    r"\d.*\b(?:st(?:reet)?|road|rd|ward|district|phuong|quan|lane|alley|hem|duong)\b|\d+\s+\w+.*,", re.I
)


def new_address_in(text: str) -> str | None:
    """The new address in "...address to X" or "my (new) address is X, please...", else ``None``."""
    match = re.search(r"\baddress\b.{0,20}?\bto\s+(.+?)[.?!]*$", text, re.I) or _ADDRESS_IS.search(text)
    return match.group(1).strip(" ,") if match else None


# A Vietnamese address is read from the caller's own (masked) words: the English gloss keeps only the numbers of
# "12 Nguyễn Huệ, Quận 1" (realistic-call review 2026-11-17).
_VI_ADDRESS_TO = re.compile(
    r"\bđịa\s+chỉ\s+(?:giao\s+hàng\s+)?(?:mới\s+)?(?:sang|thành|là|qua|tới|đến|về)\s+(.+?)[.?!]*$", re.I
)
# "Địa chỉ của tôi là X, đổi giúp tôi ...": the Vietnamese form of "my address is X, please ..." (scenario VH1,
# 2026-11-22)
_VI_ADDRESS_IS = re.compile(
    r"\bđịa\s+chỉ\s+(?:mới\s+)?(?:của\s+(?:tôi|em|mình|anh|chị)\s+)?là\s+(.+?)"
    r"(?:,?\s+(?:hãy|đổi|thay|sửa|giúp|nhờ|làm\s+ơn|vui\s+lòng|xin)\b|[.?!]*$)",
    re.I,
)
VI_ADDRESS_SHAPE = re.compile(
    r"\d.*\b(?:quận|phường|đường|hẻm|ngõ|ngách|huyện|xã|thành\s+phố|tp)\b|\d+[a-z]?\s+\w+.*,", re.I
)
_VI_MASKED_ADDRESS_ONLY = re.compile(
    r"^\s*(?:dạ|vâng|à|ừ)?[\s,]*(?:địa\s+chỉ\s+(?:mới\s+)?(?:là\s+)?)?\[REDACTED_ADDRESS\][\s.,!?ạ]*$", re.I
)


def vi_address_in(text: str, *, bare: bool = False) -> str | None:
    """The new address in "đổi địa chỉ sang X"; with ``bare``, an answer that is only an address."""
    match = _VI_ADDRESS_TO.search(text) or _VI_ADDRESS_IS.search(text)
    if match:
        return match.group(1).strip(" ,")
    if bare and _VI_MASKED_ADDRESS_ONLY.search(text):
        # "45 Lê Lợi, Phường 3, Quận 1" alone is masked whole to "[REDACTED_ADDRESS]", which has no digits left for
        # the shape check (scenario review 2026-11-20)
        return "[REDACTED_ADDRESS]"
    if bare and VI_ADDRESS_SHAPE.search(text):
        return re.sub(r"^\s*(?:dạ|vâng|à|ừ)?[\s,]*(?:địa\s+chỉ\s+(?:mới\s+)?(?:là\s+)?)?", "", text, flags=re.I).strip(
            " ,.?!"
        )
    return None


def diagnosis_choice(text: str) -> str | None:
    """UC-14 exchange, UC-15 return and refund, UC-16 repair under warranty."""
    if DIAG_EXCHANGE.search(text):
        return "EXCHANGE"
    if DIAG_RETURN.search(text):
        return "RETURN_REFUND"
    if DIAG_REPAIR.search(text):
        return "REPAIR"
    return None


__all__ = [
    "ADDRESS_CHANGE",
    "ANYTHING_ELSE",
    "ARE_YOU_A_BOT",
    "BARE_ACK",
    "BROWSE_WORDS",
    "BYE",
    "CANCEL",
    "CLOSING",
    "COMPLAINT",
    "EXPLICIT_LOOKUP",
    "GREETING_ONLY",
    "HUMAN",
    "NO",
    "NOT_RECEIVED",
    "OPENING_HOURS",
    "OUT_OF_DOMAIN",
    "POLICY_TOPIC",
    "PRODUCT_PROBLEM",
    "RECORD_IT",
    "REFERS_BACK",
    "REPAIR_REQUEST",
    "RMA_STATUS",
    "THANKS",
    "UNSUPPORTED_PRODUCT",
    "VI_ADDRESS_SHAPE",
    "VOUCHER_CODE_IN_TEXT",
    "VOUCHER_LIST",
    "WASHER_CONTEXT",
    "WITHDRAW",
    "YES",
    "are_you_a_bot",
    "diagnosis_choice",
    "fault_in",
    "new_address_in",
    "opd_topic",
    "order_code_in",
    "parse_target_date",
    "policy_category",
    "repair_request",
    "vague_policy_question",
    "vi_address_in",
    "write_intent",
]
