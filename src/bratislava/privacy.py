"""Decide who may be named and remove what could identify a private person.

Whoever has an IČO does business or acts as an organisation, so they are named, sole
traders included. A person without one is hidden. A record with a hidden party keeps its
date, type, topic and amount, because the totals need them, and loses the rest. So does a
record whose subject is about the life of one person, such as a lawsuit of an employee.
"""

import hashlib
import hmac
import re
import secrets
from collections import Counter
from pathlib import Path

from bratislava import CITY_ICO
from bratislava.normalise import (REDACTED, WITHHELD, Party, fold, is_organisation_name, redact)
from bratislava.registers import NATURAL_PERSON

# Common Slovak first names, used to find persons who are mentioned only in a text.
_FIRST_NAMES = """
adam adrian adriana agata agnesa albert albin alena alexander alexandra alfonz alica alojz alzbeta anastazia andrea andrej
anna anton antonia augustin barbora beata blanka blazej bohumil bohus boris bozena branislav cecilia dagmar dalibor dana
daniel daniela darina david denis denisa diana dominik dominika dorota drahomir dusan edita eduard elena eliska emil
emilia erik erika ernest eugen eva filip filoména frantisek frantiska gabriel gabriela gejza gustav hana hedviga helena
henrieta igor ignac imrich ingrid irena iveta ivan ivana ivica izabela jakub jan jana jarmila jaromir jaroslav jaroslava
jolana jozef jozefa jozefina julia julius juraj kamil kamila karla karol karolina katarina klaudia kornelia kristian kristina
kvetoslava ladislav lea lenka leopold linda lubica lubomir lubomira lubos lucia ludmila ludovit lukas lydia magdalena
marcel marcela marek marka margareta margita maria marian mariana marianna marika mario marta martin martina matej matus
maximilian michaela michal milada milan milena miloslav milos miriam miroslav miroslava monika nadezda natalia nina
norbert oldrich olga oliver oliver ondrej otto patricia patrik paulina pavel pavla pavol peter petra radoslav radovan
rastislav renata richard robert roman romana rudolf samuel sandra silvester silvia simon simona slavomir sofia stanislav
stanislava stefan stefania svetlana tamara tatiana tereza terezia tibor tomas vaclav valentin valeria vendelin vera
veronika viera viktor viktoria viliam vincent viola vladimir vladimira vlasta vojtech zdenek zdenka zdenko zita zlatica
zofia zora zuzana
""".split()

_ENDING = re.compile(r"(?:ovej|ovou|ovu|ova|ovi|ovia|om|ou|ho|mu|ej|a|e|i|o|u|y)$")
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_LETTERS = re.compile(r"[^\W\d_]+")
_TITLE = r"(?:Ing|Mgr|MgA|JUDr|MUDr|MVDr|MDDr|PhDr|PhMr|PharmDr|PaedDr|RNDr|RSDr|ThDr|ThLic|Bc|BcA|Dr|doc|Doc|prof|Prof|akad|arch|art)"
# "Ing. arch. Jana Vzorová", "p. Vzorová", "pani Vzorovej". Three capitalised words at most.
_TITLED = re.compile(
    rf"(?:(?<!\w){_TITLE}\.\s?(?:{_TITLE}\.\s?)*|(?<![\w.])(?<![šŠsSonr]\.\s)[Pp]\.\s?|(?<!\w)[Pp](?:ani|án|ána|ánom|ánovi|aní|anej)\s)"
    r"((?:[^\W\d_a-záäčďéíĺľňóôŕšťúýž][^\W\d_]*[a-záäčďéíĺľňóôŕšťúýž][^\W\d_]*[\s,-]*){1,3})"
)
_CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+"  # e-mail
    r"|(?<!\d)(?:\+421|00421|0)[\s/]?9\d{2}[\s/]?\d{3}[\s/]?\d{3}(?!\d)"  # mobile phone
    r"|(?<![^\W_])(?:SK)+\d{2}(?:\s?\d{4}){5}(?!\d)"  # IBAN
    r"|(?<!\d)\d{2}[0156]\d[0-3]\d\s?/\s?\d{3,4}(?!\d)"  # birth number
    r"|(?<!\d)(?:\d{1,6}-)?\d{6,10}/(?!19\d\d|20\d\d)\d{4}(?!\d)"  # bank account
)
# Streets, schools and theatres carry names of historical persons.
_PLACE = re.compile(r"^(?:ul|ulic\w*|nam|namest\w*|skol\w*|zs|ms|gymnaz\w*|divadl\w*|galeri\w*|stredisk\w*|kniznic\w*|univerzit\w*|sv|svat\w*|cen\w*|pamatnik\w*|park\w*)$")


def _stem(word: str) -> str:
    folded = fold(word)
    short = _ENDING.sub("", folded)
    return short if len(short) >= 2 else folded  # Eva, Evy, Evou


_FIRST = {_stem(name) for name in _FIRST_NAMES}
_LINES = [line for line in Path(__file__).with_name("words.txt").read_text(encoding="utf-8").split("\n") if line[:1] != "#"]
_APPROVED = {line for line in _LINES if line[:1] not in "~="}
_STREETS = {line[1:] for line in _LINES if line[:1] in ("~", "=")}
_SHORT_A = {line[1:] for line in _LINES if line[:1] == "~"}  # "Kollárova", but not the surname "Kollárová"
# A name of a street is published only where the text says that it is one: "Hradská 140", "na Vajnorskej ul.".
_BEFORE_STREET = re.compile(r"(?:^|[^a-z])(?:ul|ulic[aeiyou]*|uliciach|nam|namest\w*|krizovat\w*|kriz|zastavk\w*|most\w*|cest[aeyou]*|tried[aeyou]*|nabr\w*|radial\w*|stanic\w*|sidlisk\w*|mc|cast\w*|parkovisk\w*)[. ]*$")
_AFTER_STREET = re.compile(r"[ ,.]*(?:c\.? ?(?:d\.? ?)?)?\d+(?!\d| ?x|\. ?\d|\.? ?- ?\d+\.)|[ .]*(?:ul\b|ulic|nam\b|namest|cest|tried|nabr|radial|most|zastavk|krizovat|sidlisk|stanic)")
# Lists of people: "školenie 3xMAG (Vzorová, Skúšobný)". Everything inside goes.
_ATTENDEES = re.compile(r"(?<![^\W\d_])((?:\d+\s?x\s?)?(?:MAG|MsP|OSV|zam\w*|osob\w*|účast\w*|ucast\w*)\b[\s.:-]*)[(\[][^)\]]*(?:[)\]]|$)")
_LISTED = r"(?:[^\W\d_]{1,2}\.\s?)*(?:[^\W\d_][\w-]*|\[skryté\])"
_NAME_LIST = re.compile(rf"(?<![\w\[]){_LISTED}(?:\s?(?:,|;|/|\+| a )\s?{_LISTED})+(?![\w\]])")
_LOGIN = re.compile(r"file:\S+|\b[A-Za-z]:[\\/](?!/)\S*|[\\/]+[Uu]sers[\\/]+\S*")
_DOTTED = re.compile(r"(?<![\w.@])([^\W\d_]{3,})\.[^\W\d_]{3,}\w*")  # "jana.vzorova", a login
_PLATE = re.compile(r"\b[A-Z]{2}[\s-]{0,3}\d{3}[\s-]{0,2}[A-Z]{2}\b|\b(?:[A-Z]{2}[\s-]{1,3}|BA)[A-Z]{2}[\s-]{0,3}\d{3}(?!\d)|\bBA[\s-]{0,3}\d{3}[\s-]\d{2}(?!\d)|\bBA-[A-Z] ?\d{3}(?!\d)")
# The life of one person: lawsuits of employees, children in the crisis centre, psychological examinations, deceased persons.
_ONE_PERSON = re.compile(
    r"neplatn\w* (?:skonc|vypov)|nahrad\w* mzd|(?:skonc|ukonc|urcen)\w* prac\w* pomer|pracovnopravn\w* spor|sikan|mobbing|"
    r"psycholog\w* (?:vysetr|posud|test)|psychotest|psychodiagn|zosnul|neboh|zomrel|pozostal|"
    r"(?:dieta|dietat|dietet|malolet|chlapc|chlapec|dievca|dievcat|dvojcat|surodenc)\w*.*(?:krizov|repuls|okuliar|tabor|sud|umiestn|lek|zdrav)|"
    r"(?:krizov|repuls|okuliar|tabor|umiestn).*(?:dieta|dietat|dietet|malolet|chlapc|chlapec|dievca|dievcat|surodenc)|"
    r"(?:okuliar|liek|lieky|zdravotn\w* pomock|strojcek)\w* (?:pre|k|na) "
)
# With a hidden name in the text, the number of the record would still lead to a debtor, a patient, a tenant or a deceased person.
_NOT_EVEN_NUMBER = re.compile(r"exekuc|exekut|\bex\.? ?(?:c\.? ?)?\d+/\d|\bpovinny\b|ockovan|zaloba|smutocn|pohreb|\bvenie?c|"
    r"\bliek(?:y|ov)?\b|\binternat|zomrel|cintorin\w* sluzb|\btabor|\buraz|\bv byte\b|\bbyt\w* c\b|\bbytu\b|najomc|vypratan|\bmzd[ay]?\b")
_REPEATED = re.compile(rf"(?:\b[^\W\d_]{{1,2}}\.\s?)?{re.escape(REDACTED)}(?:[\s,-]+{re.escape(REDACTED)})*")


def _street_names() -> dict[str, list[list[str]]]:
    """Streets by their first word: "Hany Meličkovej" and also "H. Meličkovej"."""
    found: dict[str, list[list[str]]] = {}
    for line in Path(__file__).with_name("streets.txt").read_text(encoding="utf-8").splitlines():
        words = [] if line.startswith("#") else [fold(word) for word in _LETTERS.findall(line)]
        for first in {words[0], words[0][0]} if words else ():
            found.setdefault(first, []).append(words[1:])
    for rest in found.values():
        rest.sort(key=len, reverse=True)
    return found


_STREET_NAMES = _street_names()


def _split_streets(text: str) -> list[tuple[str, bool]]:
    """Pieces of the text. True marks the full name of a street, such as "Hany Meličkovej"."""
    words = [(fold(m[0]), m.start(), m.end()) for m in _LETTERS.finditer(text)]
    pieces, last, i = [], 0, 0
    while i < len(words):
        for rest in _STREET_NAMES.get(words[i][0], ()):
            end = i + len(rest)
            # Only a dot, a hyphen and spaces may stand between the words.
            if [w for w, _, _ in words[i + 1:end + 1]] == rest and all(
                not text[words[k][2]:words[k + 1][1]].strip(" .-") for k in range(i, end)
            ) and all(text[start].isupper() for _, start, _ in (words[i], words[end])):
                pieces += [(text[last:words[i][1]], False), (text[words[i][1]:words[end][2]], True)]
                last, i = words[end][2], end
                break
        i += 1
    return [*pieces, (text[last:], False)]


def key(root: Path) -> bytes:
    """Secret for the addresses of hidden records, so they stay the same and do not reveal the number.

    The date and the amount are published, so a hidden record can still be found in the city's own list.
    """
    path = root / "record.key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip().encode()


def blocked(root: Path) -> set[str]:
    """IČOs hidden on request, one per line. The file stays with the raw data and is never published."""
    path = root / "blocked.txt"
    return {line.zfill(8) for line in _private_lines(path)}


def _private_lines(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [line.split("#")[0].strip() for line in lines if line.split("#")[0].strip()]


def overrides(root: Path) -> dict[tuple[str, str], set[str]]:
    """Records changed on request, from `hide.txt` in the data folder.

    "faktura 1234567890" withholds the whole record, "faktura 1234567890 Vzorová" only that word.
    The file is never published, because it names people.
    """
    found: dict[tuple[str, str], set[str]] = {}
    for line in _private_lines(root / "hide.txt"):
        kind, number, *words = line.split()
        found.setdefault((kind, number), set()).update(map(_stem, words))
    return found


def may_be_named(party: Party, hidden: set[str]) -> bool:
    """A party without an IČO is private unless its name shows an organisation, see `make_party`."""
    return not party.is_private and party.ico not in hidden


def _public_name(party: Party, companies: dict[str, dict]) -> Party:
    """The source can add an address to a name, and a contact person to the name of an organisation."""
    form = companies.get(party.ico, {}).get("form")
    is_person = form in NATURAL_PERSON if form else not is_organisation_name(party.name)
    for separator in (",", " - "):
        own, found, rest = party.name.partition(separator)
        address = separator == "," and re.search(r"\w \d+|\d{3} ?\d{2}\b", rest)
        contact = not is_person and (persons(rest) or _TITLED.search(rest))
        if found and own.strip() and (address or contact):
            return Party(party.ico, own.strip(), False)
    return party


# Mayors are named in the years when they held the office: (name, first year, last year).
_MAYORS = [
    (re.compile(rf"(?<!\w)(?:(?:{first}\w*|{first[0]}\.)\s?)?{last}(?!\w)(?:\s{first}\w*)?", re.IGNORECASE), since, until)
    for first, last, since, until in (
        ("Milan", r"Ft[áa][čc]ni(?:k|ka|kovi|kom)", 2010, 2014),
        ("Ivo", r"Nesrovnal(?:a|ovi|om)?", 2014, 2018),
        ("Mat[úu]š", r"Vall(?:o|a|ovi|om)", 2018, 9999),
    )
]


def _keep_mayor(text: str, year: int | None) -> tuple[str, list[str]]:
    """Replace the mayor with a sign that no other rule touches."""
    names: list[str] = []
    for pattern, since, until in _MAYORS:
        if year and since <= year <= until:
            text = pattern.sub(lambda m: names.append(m[0]) or chr(0xE000 + len(names) - 1), text)
    return text, names


def persons(text: str) -> list[tuple[str, str]]:
    """Neighbouring capitalised words of which one is a first name. Names of places are left alone."""
    words = [(m[0], m.start(), m.end()) for m in _WORD.finditer(text)]

    def follows(i: int) -> bool:
        """Word i + 1 continues word i with another capitalised word."""
        if i + 1 >= len(words):
            return False
        (a, _, end), (b, start, _) = words[i], words[i + 1]
        return a[0].isupper() and b[0].isupper() and len(a) > 2 and len(b) > 2 and not text[end:start].strip()

    found = []
    for i in range(len(words)):
        if not follows(i):
            continue
        a, b = words[i][0], words[i + 1][0]
        # "Vzorová Jana", but not the first two words of "Koncert Jana Vzorová"
        is_name = _stem(a) in _FIRST or (_stem(b) in _FIRST and not follows(i + 1))
        around = [fold(w) for w, _, _ in words[max(0, i - 1):i + 1]]
        if is_name and not any(map(_PLACE.match, around)):
            found.append((a, b))
    return found


def pairs(names: list[str]) -> set[frozenset[str]]:
    """Stems of first and last names of hidden persons, in any order."""
    return {frozenset(map(_stem, pair)) for name in names for pair in persons(name)}


def _hide_lists(text: str) -> str:
    """In a list where one name is hidden, the other single words are probably names too."""
    return _NAME_LIST.sub(lambda m: REDACTED if REDACTED in m[0] and sum(c.isupper() for c in m[0]) else m[0], text)


def scrub(text: str, known: set[frozenset[str]], party: str = "", unknown: Counter | None = None,
          forbidden: set[str] = frozenset()) -> str:
    """Remove persons and contact details from the text of a record between organisations.

    A list of names can never be complete, so a capitalised word is published only
    when it is in words.txt or in the name of the organisation. The others are
    counted in `unknown`, so that a human can approve them.
    """
    for pattern in (_CONTACT, _LOGIN, _PLATE):
        text = pattern.sub(REDACTED, text)
    text = _DOTTED.sub(lambda m: REDACTED if _stem(m[1]) in _FIRST else m[0], text)
    text = _ATTENDEES.sub(lambda m: m[1] + REDACTED, text)
    pieces = _split_streets(text)
    hidden = "".join(piece if is_street else _scrub(piece, known, party, unknown, forbidden) for piece, is_street in pieces)
    return _REPEATED.sub(REDACTED, _hide_lists(_REPEATED.sub(REDACTED, hidden)))


def _scrub(text: str, known: set[frozenset[str]], party: str, unknown: Counter | None, forbidden: set[str]) -> str:
    outer = re.match(r"\s*", text)[0], re.search(r"\s*$", text)[0]
    if not text.strip():
        return text
    text = _TITLED.sub(REDACTED + " ", text).strip()
    words = _WORD.findall(text)
    own = {fold(word) for word in _LETTERS.findall(party)}
    mentioned = [pair for pair in zip(words, words[1:]) if frozenset(map(_stem, pair)) in known] + persons(text)
    text = redact(text, [" ".join(pair) for pair in mentioned if not own.issuperset(map(fold, pair))])

    def check(match: re.Match) -> str:
        word = match[0]
        if _stem(word) in forbidden and fold(word) not in own:
            return REDACTED
        # Short words in capitals are abbreviations such as DPH.
        if not word[0].isupper() or len(word) < 3 or (word.isupper() and len(word) < 5):
            return word
        # "Jana" is approved only as a part of a place, as in "Ulica Jána Bottu".
        before = _LETTERS.findall(match.string[max(0, match.start() - 30):match.start()])
        is_first_name = _stem(word) in _FIRST and not (before and _PLACE.match(fold(before[-1])))
        is_street = fold(word) in _STREETS and not (fold(word) in _SHORT_A and word.lower().endswith("á")) and bool(
            _BEFORE_STREET.search(fold(match.string[max(0, match.start() - 20):match.start()] + "|")[:-1])
            or _AFTER_STREET.match(fold("|" + match.string[match.end():match.end() + 20])[1:]))
        if fold(word) in own or is_street or (fold(word) in _APPROVED and not is_first_name):
            return word
        if unknown is not None:
            unknown[fold(word)] += 1
        return REDACTED

    return outer[0] + _LETTERS.sub(check, text).strip() + outer[1]


def review_code(kind: str, id: str, text: str) -> str:
    """Names one published text. When the text changes, it needs a new decision."""
    return hashlib.sha256(f"{kind}/{id}/{text}".encode()).hexdigest()[:12]


def decisions(root: Path) -> dict[str, str] | None:
    """{code: "publish" or "withhold"} from `reviewed.txt` in the data folder, None without the file."""
    path = root / "reviewed.txt"
    return dict(line.split() for line in _private_lines(path)) if path.exists() else None


def _is_held(kind: str, row: dict, text: str, party: str, decided: dict[str, str] | None, held: list[str]) -> bool:
    """A hidden word means that the number of the record may lead to a person, so somebody has to look first."""
    if decided is None:
        return False
    code = review_code(kind, row["id"], text)
    if code not in decided and REDACTED in text:
        held.append("\t".join([code, f"{kind} {row['id']}", party, text, row["subject"]]))
    return decided.get(code, "withhold" if REDACTED in text else "publish") == "withhold"


def protect(contracts: list[dict], orders: list[dict], invoices: list[dict], companies: dict[str, dict],
            hidden: set[str], secret: bytes, unknown: Counter,
            override: dict[tuple[str, str], set[str]] | None = None,
            decided: dict[str, str] | None = None) -> list[str]:
    """Hide persons in place. Returns the records that wait for a decision."""
    def members(row: dict) -> list[Party]:
        return row["parties"] if "parties" in row else [row["party"]]

    everything = [("zmluva", r) for r in contracts] + [("objednavka", r) for r in orders] + [("faktura", r) for r in invoices]
    names = [p.name for _, row in everything for p in members(row) if not may_be_named(p, hidden)]
    names += [name for row in contracts for name in row["private_names"]]
    known = pairs(names)
    override, held = override or {}, []
    # A name can be written in lower case too. A rare lower-case word that is unknown as a capitalised one is hidden.
    seen, capitals = Counter(), set()
    for _, row in everything:
        for word in _LETTERS.findall(row["subject"]):
            if word.islower():
                seen[fold(word)] += 1
            elif len(word) > 3 and word[0].isupper() and fold(word) not in _APPROVED:
                capitals.add(fold(word))
    rare = {word for word in capitals if 0 < seen[word] <= 3}

    for kind, row in everything:
        words = override.get((kind, row["id"]), override.get((kind, row["number"])))
        safe = [_public_name(p, companies) if may_be_named(p, hidden) else Party(None, "", True) for p in members(row)]
        text, mayor = _keep_mayor(row["subject"], row["year"])
        party = " ".join(p.name for p in safe)
        text = scrub(text, known, party, unknown, words or set())
        text = _LETTERS.sub(lambda m: "\0" if m[0].islower() and fold(m[0]) in rare else m[0], text.replace(REDACTED, "\0"))
        text = _REPEATED.sub(REDACTED, text.replace("\0", REDACTED))
        for n, name in enumerate(mayor):
            text = text.replace(chr(0xE000 + n), name)
        if (any(p.is_private for p in safe) or row.get("private_names") or not safe or words == set()
                or _ONE_PERSON.search(fold(row["subject"]))
                or REDACTED in text and _NOT_EVEN_NUMBER.search(fold(f"{row['subject']} {party}"))
                or _is_held(kind, row, text, party, decided, held)):
            token = hmac.new(secret, f"{kind}/{row['id']}".encode(), hashlib.sha256).hexdigest()[:12]
            row |= {"id": f"s-{token}", "number": "", "subject": WITHHELD}
            if kind == "zmluva":
                row["link"] = None
            if not any(p.is_private for p in safe):
                safe = [Party(None, "", True)]
        else:
            row["subject"] = text
        if kind == "zmluva":
            row["parties"] = list(dict.fromkeys(safe))
        else:
            row["party"] = safe[0]
    return held
