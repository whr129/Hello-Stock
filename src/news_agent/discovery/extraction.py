"""Conservative local rules for structured release passages. Reject ambiguous facts."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

ACTIONS = {
    "withdrawal": r"withdrew|withdrawn|retracted",
    "cancellation": r"cancelled|canceled|terminated",
    "delay": r"delayed|postponed",
    "correction": r"corrected|amended",
    "trial": r"trial orders?|trial",
    "shipment": r"shipped|shipments?",
    "commissioning": r"commissioned|commissioning",
    "construction": r"construction",
    "guidance": r"guidance|forecasts?",
    "backlog": r"backlog",
    "revenue": r"recognized revenue",
    "order": r"orders?|awarded",
}
MONEY = re.compile(
    r"(?<![\w$€])(?P<currency>USD |EUR |US\$|[$€])(?P<number>\d+(?:\.\d+)?)"
    r"(?:\s*(?P<unit>billion|million|bn|[mbk]))?\b",
    re.I,
)
PERIOD = re.compile(r"\b(?:Q[1-4] |FY ?)\d{4}\b", re.I)
NEGATIVE = {"cancellation", "delay", "withdrawal"}
DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
MAY_DATE = re.compile(rf"\b(?:May\s+(?:{DAY}|(?:19|20)\d{{2}})|{DAY}\s+May)\b", re.I)
UNCERTAIN = re.compile(
    r"\b(?:no|not|never|might|may|expects?|if|could|unless|den(?:y|ies|ied)|"
    r"(?:has|have|had) yet to)\b|n['’]t\b",
    re.I,
)
PROSPECTIVE = re.compile(
    r"\b(?:anticipates?|plans? to|will|would|subject to|pending approval)\b", re.I
)
# One bounded or approximate figure cannot establish a precise quantity.
AMBIGUOUS_AMOUNT = re.compile(
    r"\d,\d|[~≈<>]|\d\s*[-–—]\s*\d|\b(?:about|around|roughly|approximately|nearly|"
    r"over|under|between|up to|at (?:least|most)|(?:less|more|greater|fewer) than|"
    r"exceed(?:s|ed|ing)?|CAD|AUD|HKD|NZD|SGD|TWD|JPY|CNY|GBP)\b",
    re.I,
)
MULTIPLIERS = {"k": 1000, "million": 10**6, "m": 10**6, "bn": 10**9, "billion": 10**9, "b": 10**9}


def _amount(line: str) -> dict[str, str]:
    matches = list(MONEY.finditer(line))
    if len(matches) != 1 or AMBIGUOUS_AMOUNT.search(" ".join(line.split())):
        return {}
    money = matches[0]
    # An unsupported currency still counts as a second figure in the same sentence.
    outside = line[: money.start()] + " " + line[money.end() :]
    if any(unicodedata.category(char) == "Sc" for char in outside):
        return {}
    # Reject a partial match at the start of a range, unsupported scale or rate.
    if line[: money.start()].rstrip().endswith(("-", "−", "–", "—", "+", "(")):
        return {}
    tail = line[money.end() :].strip()
    if tail and not re.match(r"(?:[.!?]$|(?:in|for|of|during)\b)", tail, re.I):
        return {}
    currency = "USD" if money["currency"].strip().upper() in {"$", "US$", "USD"} else "EUR"
    multiplier = MULTIPLIERS.get((money["unit"] or "").lower(), 1)
    return dict(
        amount=str(Decimal(money["number"]) * multiplier), currency=currency, original=money[0]
    )


@dataclass(frozen=True)
class Passage:
    offset: int
    excerpt: str
    action: str
    period: str
    attributes: dict[str, str]

    @property
    def fields(self) -> tuple[str, ...]:
        return ("action", "period", "product", *self.attributes)


def extract(body: str, *, product: str, limit: int = 2000) -> list[Passage]:
    """Preserve the full sentence or row. No extrapolation from clipped fragments."""
    if not product.strip():
        return []
    subject = re.compile(rf"(?<!\w){re.escape(product.strip())}(?!\w)", re.I)
    rows = []
    # Preserve complete sentences on separate lines. Hold an unterminated span
    # across lines rather than dropping a qualifier or joining unrelated rows.
    for fragment in re.finditer(r"(?:[^.!?]|\.(?=\d))+[.!?]?", body):
        line = fragment[0].strip()
        words = " ".join(line.split())
        if (
            not line
            or len(line.splitlines()) != 1
            or len(line) > min(limit, 2000)
            or not subject.search(line)
            or line.endswith("?")
            or UNCERTAIN.search(MAY_DATE.sub(" ", words))
        ):
            continue
        periods = PERIOD.findall(line)
        if len(periods) != 1:
            continue
        actions = [key for key, expr in ACTIONS.items() if re.search(rf"\b({expr})\b", line, re.I)]
        if not actions or (
            len(actions) > 1 and actions[0] not in NEGATIVE | {"trial", "correction"}
        ):
            continue
        # "Withdrew a conditional order" still reverses the earlier claim.
        # "Plans to withdraw" cannot establish that a reversal took place.
        reversal = actions[0] in NEGATIVE | {"correction"}
        if re.search(r"\bconditional\b", words, re.I) and not reversal:
            continue
        prospect = PROSPECTIVE.search(words)
        if prospect:
            action = actions[0]
            if not reversal or not re.search(
                rf"\b(?:{ACTIONS[action]})\b", words[: prospect.start()], re.I
            ):
                continue
        rows.append(
            Passage(
                fragment.start() + len(fragment[0]) - len(fragment[0].lstrip()),
                line,
                actions[0],
                periods[0].upper(),
                _amount(line),
            )
        )
    return rows


def comparable_share(amount: Passage, total: Passage, *, same_scope: bool) -> Decimal | None:
    a, b = amount.attributes, total.attributes
    if (
        not same_scope
        or amount.period != total.period
        or amount.action != total.action
        or a.get("currency") != b.get("currency")
        or not a.get("amount")
        or not a.get("currency")
        or not 0 < Decimal(a["amount"]) <= Decimal(b.get("amount", "0"))
    ):
        return None
    return Decimal(a["amount"]) / Decimal(b["amount"])
