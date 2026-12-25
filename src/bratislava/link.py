"""Who pays under a contract, from the city's point of view."""

import re

from bratislava.normalise import Party, fold

# The city lends, pledges or ends something and nobody pays under the contract itself.
_NO_PAYMENT = re.compile(
    r"zalozn\w* prav|zaloznej zmluv|zmluva o zp\b|bezodplat|vypozic|zveren\w+ (?:nehnutel\w+ )?majetku|do spravy|kolektivn\w+ zmluv|mlcanlivost|"
    r"osobnych udajov|^(?:dohoda|dohody) o (?:ukonc|skonc|zrusen)|\bmemorandum"
)
# The stated amount is a value of works, a guarantee or a plan, and the text does not say who pays it.
_NOT_A_PAYMENT = re.compile(r"spoluprac|investicnej cinnosti|investicna cinnost|buduc\w+ zmluv|okvzosf|zamenn\w+ zmluv")
_CITY_GIVES = re.compile(r"\bdotaci|\bgrant|financneho prispevku|financnych prostriedkov|\bfpp\b")
_FUNDERS = re.compile(
    r"ministerstvo|urad vlady|\bfond\b|samospravny kraj|agentura|europsk|european|\burad\b|nadacia|asociacia|bloomberg|commission|"
    r"slovenska republika|univerzit"
)


def direction(subject: str, parties: list[Party], city_side: str) -> str:
    """'spending', 'income', 'neither' or 'unclear'.

    The city's list says on which side the city is. The buyer pays, unless the subject shows something else.
    """
    text = fold(subject)
    if _NO_PAYMENT.search(text):
        return "neither"
    if city_side == "buyer":
        return "spending"
    if _CITY_GIVES.search(text) and not any(_FUNDERS.search(fold(p.name)) for p in parties if not p.is_private):
        return "unclear"  # a grant from a company to the city, or the sides are swapped
    return "unclear" if _NOT_A_PAYMENT.search(text) else "income"


def prepare(contracts: list[dict]) -> list[dict]:
    """Add the direction and the names of persons, which must be removed from every text."""
    return [
        contract | {
            "direction": direction(contract["subject"], contract["parties"], contract["city_side"]),
            "private_names": [p.name for p in contract["parties"] if p.is_private],
        }
        for contract in contracts
    ]
