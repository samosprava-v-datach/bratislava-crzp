"""Sort invoices into topics that residents understand.

The city publishes no category, so the topic is estimated from the words of the
subject. Rules are tried in order and the first match wins. When the subject says
nothing ("služby") or only something general ("stavebné práce"), a supplier that does
one thing for the city decides.
"""

import re
from dataclasses import dataclass

from bratislava.normalise import fold


@dataclass(frozen=True)
class Topic:
    id: str
    short: str  # one word for a small piece of the chart
    label: str
    text: str
    words: str = ""  # pattern matched at the start of a word in the folded subject
    icos: frozenset[str] = frozenset()  # suppliers used when the subject says nothing
    over: frozenset[str] = frozenset()  # topics too general to win over these suppliers


TOPICS = [
    Topic("doprava", "MHD", "Električky, trolejbusy a MHD", "Stavba a opravy tratí, zastávky a verejná doprava",
          r"(?:nosny system|ns|nsmhd) ?mhd|nsmhd|mhd\b|elektrick\w+ (?:trat|drah)|elektrickov|trolejbus|\btt (?:patron|milet|bulh|raci|vajn|petrz)"
          r"|tt\b.{0,40}(?:patronka|riviera)|dkr\b|dubravsko.{0,3}karlovesk|zastavk|kolajov|vyhybk|meniar(?:n|en)|met (?:dkr|dubrav)|trolejov"
          r"|autobus|dopravn\w+ obsluz|vlozena doprava|nahradna doprava|(?<!komunik)regionalna integrovana",
          # ALDESA, Metrostav, ENERGA and OHLA build tram and trolleybus lines
          frozenset({"50614339", "31792693", "50778501", "35881879"}), frozenset({"stavby", "budovy"})),
    Topic("odpad", "Odpad", "Odpad a čistota", "Zvoz odpadu, zberné dvory a čistenie ulíc",
          r"odpad(?!ov\w+ tepl)|odvoz ko\b|(?:kont\.|kontajner\w*) ?stojisk|cisten\w* pes\w+ zon|zvoz|vyvoz|skladk|zbern\w+ dvor|kontajner|polopodz|smetn|ko \d|tko\b|separ|kompost|bio\b|deratiz|kafiler"
          r"|zivocisnych skodcov|olo\b|zametan|grafit|zimn\w+ a letn\w+ udrzb|(?:strojov\w+|rucn\w+) (?:cist|umyv)"
          r"|(?:cisten|umyvan)\w* (?:mesta|komunik|ulic|verejn|chodnik|miestn|mk|ciest|zastav|podchod)",
          frozenset({"00681300"})),  # OLO
    Topic("osvetlenie", "Svetlo", "Verejné osvetlenie", "Lampy, ich údržba, elektrina a slávnostné osvetlenie",
          r"verejn\w+ osvetl|osvetlen|svietid|svieten|(?:sustav\w*|udrzb\w*|prevadzk\w*|stoziar\w*|sprav\w*|obnov\w*|modernizaci\w*|stlp\w*) v[o0]\b|stoziar|vianocn\w+ vyzdob",
          frozenset({"54302102"})),  # Technické siete Bratislava
    Topic("cesty", "Cesty", "Cesty, mosty a parkovanie", "Opravy ciest a chodníkov, mosty, zimná údržba, značenie, cyklotrasy a parkovanie",
          r"zimn\w+ (?:udrzb|sluzb|pohotov)|letn\w+ udrz|bezn\w+ udrzb\w* (?:komunik|ciest)|oprav\w* (?:ulice|ul\b|[a-z]+ej (?:ulic|ul\b))|mod\w*niz\w+ (?:ulic|ul\b|rac)|udrzb\w* (?:a cisten\w* )?(?:komunik|ciest|cestn)|komunikaci[ei]\b|komunikacie\b|mk\b"
          r"|cest(?:a|y|e|u|n\w+|ick\w+)\b|ciest\b|chodnik|cyklo|dopravn\w* (?:znac|zariad|inzin|projekt|stud|prieskum|model|genere|signal)|doprav|parkov|park\.|paas\b|vytlk|vozovk|povrch|krizovat|\b[vz]dz\b|zvodid|prechod\w* pre chodcov|podvoz(?:ok|k)|nadstav(?:b|eb)|komunalnej technik|parkomat"
          r"|semafor|svetelna signal|css\b|cds\b|asfalt|\bmost(?:u|a|e|y|ov|och|n\w+)?\b|lavk|podchod|nadchod|posyp|sypac|obrubn|dlazb|priechod|spomalovac|tunel",
          # A.I.I., A.R.K., PAAS, Yunex, HOCHTIEF, Pittel + Brausewetter, STRABAG, Saba Parking and IAMES, which maintains bridges
          frozenset({"45917833", "36869945", "35738880", "53684141", "44298170", "35943653", "17317282", "35844256", "00688967"}),
          frozenset({"budovy", "urad"})),
    Topic("zelen", "Zeleň", "Zeleň, parky a ihriská", "Kosenie, stromy, výsadba, parky a detské ihriská",
          r"zelen(?:e|i|ou)?\b|kosen|kosb|strom(?:y|ov|u|ek)?\b|stromorad|vysadb|ihrisk|orez|vyrub|arborist|zahradn(?!ick)|zahradnick\w+ (?:sluz|prac|udr|cent)|kvet|travn|drevin|zavlah|polievan|sadov\w+ uprav"
          r"|(?<!technologicky )(?<!digital )(?<!digitalnom )(?<!business )park(?:u|y|e|ov)?\b(?!\.)|fontan|hracich prvk|lesopark|udrzb\w* ploch"),
    Topic("energie", "Energie", "Energie a voda", "Elektrina, teplo, plyn a voda v budovách mesta",
          r"el\. ?en|elektrin|elektrick\w* ener|energi|plyn|tepl[aeou]|vodne|stocne|zrazk|pitna voda|dodavka vody|vykurov|voda \d|elektro ?mer",
          frozenset({"51865467", "36403008", "44483767", "35850370", "36211541"})),
    Topic("digital", "IT", "Počítače a digitálne služby", "Informačné systémy, softvér, internet a telefóny",
          r"infor\w*\.? a komunik|informacn\w+ (?:sys|tech|bezp)|informacneho system|softv|softw|elektronizac|\bsw\b|\bhw\b|licenc|internet|telefon|telekom|mobiln|datov|pocitac|notebook|monitor(?:y|ov)?\b|server|web"
          r"|sms|kamer|hardv|smart|digital|gis\b|sim kart|aplikaci|ikt\b|\bit\b|sla\b|kyber|sietov|kabelaz|microsoft|ginis|noris|vema\b|tlaciar|cloud|helpdesk",
          frozenset({"50700308"})),  # CSFIT
    Topic("socialne", "Pomoc", "Sociálna pomoc, školy a bývanie", "Pomoc ľuďom, ubytovne, nájomné byty, deti a základné umelecké školy",
          r"didakt|hrack|skolk|jasl|opatrov|social|pohreb|bezdomov|streetwork|nocl?ah|nizkoprah|krizov\w+ (?:centr|interv|ubyt)|ubytov\w+ (?:fortuna|kopcan)|fortuna\b|repuls|materst|matersk|zakladn\w+ skol"
          r"|\bzus\b|\bzs [a-z]|najomn\w+ (?:byt|dom)|bytov\w+ dom|\bbd (?:much|terch|petr|par)|muchovo|terchovsk|seniorsk|domov\w* senior|domov\w* (?:pri|jesen)|bezbarier|debarier"),
    Topic("kultura", "Kultúra", "Kultúra, šport a informovanie", "Podujatia, športoviská, inzercia, vydávanie novín a cestovný ruch",
          r"kultur(?!n\w* pamiat)|podujat|koncert|festival|jarmok|trhy\b|divad|vystupen|hudob|sport|plavar|kupalis|zimn\w+ stadion|ladov\w+ ploch|propag|inzerc|umeleck|vianoc|silvest|ozvuc|galeri|knih|muze"
          r"|tlac\b|in\.ba|novin|televiz|reklam|prednas|marketing|kampan|grafick|moderov|fotograf|video|polep|plagat|letak|distribuci\w+ (?:in|mag|nov|let)|cestovn\w+ ruch"),
    Topic("stavby", "Stavby", "Stavby, pozemky a projekty", "Námestia, budovy, pamiatky, kúpa pozemkov a projektová dokumentácia",
          r"stav(?:ba|by|be|eb)|stvbe|rekonstr|revitaliz|humaniz|obnov|vystavb|novostavb|vybudov|projekt|\bpd\b|\bzod\b|architekt|studi[ae]|geodet|geometr|gp\b|zameran|statick|diagnostik"
          r"|dozor|vyjadren|inziniersk|archeolog|buracie|asanaci|zateplen|pozem|parciel|parcel|pamiat|ziv\w+ namest|namesti|urbanist|sutaz|vyrubne|vykup",
          frozenset({"35732881"})),  # METRO Bratislava
    Topic("budovy", "Budovy", "Správa budov a majetku", "Údržba, opravy, revízie, upratovanie, nábytok a prenájom",
          r"sprav\w* majet|oprav(?:a|y|u|e)?\b|opravar|udrzb|udrz\b|servis|reviz|najom|najm|prenaj|nebyt|byt(?:y|ov|u)?\b|vymen|montaz|mont\.|vytah|malova|malier|nabyt|interier|stolar|zariaden"
          r"|upratov|cisten|cistiac|pran|rohoz|zamok|zamoc|kluc|cip(?:y|ov)?\b|strazn|ochran|bozp|poziar|hasiac|havari|strech|vodoinst|elektroinst|instalat|kurenar|klimatiz|vzduchotech|kotol|kotln|okna|okien|dver|fond oprav|vykon spravy|spravcovsk",
          frozenset({"44547234", "51806576", "44723024"})),  # Interiér 48, RETAN, Martiny
    Topic("urad", "Úrad", "Chod úradu a mestská polícia", "Pošta, kancelárske potreby, právne služby, stravné, autá a mestská polícia",
          r"kanc|toner|papier|pravn|advokat|zastupovan|sudn|poplat|poist|phm|pohon|benzin|naft|predplat|audit|danov|uctovn|znalec|posudok|skolen|semin|konferenc|vzdelav|kurz|jazykov|post(?:a|y|ov\w*)\b|zasielk|dorucov|dopisov"
          r"|vozid|aut(?:o|a|omob\w*)\b|pneu|stravn|strava|stravovac|gastro|obcerst|catering|bagety|kava|balena voda|dolphin|repre|oblecen|uniform|rovnos|obuv|ochrann|tlaciv|vizitk|peciatk|clensk|kolk|notar|exekuc|\bex-\d|preklad|tlmoc|kurier|bank"
          r"|msp\b|mestsk\w+ polic|strelivo|psy\b|kynol|personal|nabor|lekar|zdravot\w+ (?:sluz|preh)|poradenst|konzult|letenk|ubytovan|sluzobn\w+ cest",
          frozenset({"36631124", "53528654", "31396674"})),  # Slovenská pošta, Up Déjeuner, Up Slovensko
]
OTHER = Topic("ostatne", "Iné", "Nezaradené", "Z predmetu faktúry nevieme určiť, za čo mesto platilo")
ALL = [*TOPICS, OTHER]
BY_ID = {topic.id: topic for topic in ALL}

_PATTERNS = [(topic, re.compile(rf"(?<![a-z0-9])(?:{topic.words})")) for topic in TOPICS]


def classify(subject: str | None, icos: set[str]) -> Topic:
    text = fold(subject or "")
    found = next((topic for topic, pattern in _PATTERNS if pattern.search(text)), None)
    supplier = next((topic for topic in TOPICS if topic.icos & icos), None)
    if found is None:
        return supplier or OTHER
    return supplier if supplier and found.id in supplier.over else found
