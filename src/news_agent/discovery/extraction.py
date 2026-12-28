"""Conservative local rules for structured release passages. Reject ambiguous facts."""

import re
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
    r"(?P<currency>USD |EUR |[$€])(?P<number>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>billion|million|bn|[mbk])?\b",
    re.I,
)
PERIOD = re.compile(r"\b(?:Q[1-4] |FY ?)\d{4}\b", re.I)
NEGATIVE = {"cancellation", "delay", "withdrawal"}
DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
MAY_DATE = re.compile(rf"\b(?:May\s+(?:{DAY}|(?:19|20)\d{{2}})|{DAY}\s+May)\b", re.I)
UNCERTAIN = re.compile(r"\b(?:no|not|never|might|may|expects?|if|could|unless)\b|n['’]t\b", re.I)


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
        if (
            not line
            or len(line.splitlines()) != 1
            or len(line) > min(limit, 2000)
            or not subject.search(line)
            or line.endswith("?")
            or UNCERTAIN.search(MAY_DATE.sub(" ", line))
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
        attributes = {}
        amounts = list(MONEY.finditer(line))
        if len(amounts) == 1 and not re.search(r"\d,\d|~|\d\s*[-–]\s*\d", line):
            money = amounts[0]
            unit = (money["unit"] or "").lower()
            currency = "USD" if money["currency"].strip().upper() in {"$", "USD"} else "EUR"
            multiplier = {
                "k": 1000,
                "million": 10**6,
                "m": 10**6,
                "bn": 10**9,
                "billion": 10**9,
                "b": 10**9,
            }.get(unit, 1)
            attributes = dict(
                amount=str(Decimal(money["number"]) * multiplier),
                currency=currency,
                original=money[0],
            )
        rows.append(
            Passage(
                fragment.start() + len(fragment[0]) - len(fragment[0].lstrip()),
                line,
                actions[0],
                periods[0].upper(),
                attributes,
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
        or Decimal(b.get("amount", "0")) <= 0
    ):
        return None
    return Decimal(a["amount"]) / Decimal(b["amount"])
