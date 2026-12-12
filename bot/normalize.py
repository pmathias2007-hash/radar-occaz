"""Nettoyage des annonces : marque, modèle, année, km, cylindrée."""
from __future__ import annotations

import re
import unicodedata

# Marques reconnues (voitures + motos). Clé = alias en minuscules, valeur = nom canonique.
_BRANDS = {
    # voitures
    "alfa romeo": "ALFA ROMEO", "alfa": "ALFA ROMEO", "audi": "AUDI", "bmw": "BMW",
    "chevrolet": "CHEVROLET", "chrysler": "CHRYSLER", "citroen": "CITROEN", "citroën": "CITROEN",
    "cupra": "CUPRA", "dacia": "DACIA", "daihatsu": "DAIHATSU", "dodge": "DODGE", "fiat": "FIAT",
    "ford": "FORD", "honda": "HONDA", "hyundai": "HYUNDAI", "infiniti": "INFINITI", "jaguar": "JAGUAR",
    "jeep": "JEEP", "kia": "KIA", "lancia": "LANCIA", "land rover": "LAND ROVER", "landrover": "LAND ROVER",
    "range rover": "LAND ROVER", "lexus": "LEXUS", "mazda": "MAZDA", "mercedes-benz": "MERCEDES-BENZ",
    "mercedes benz": "MERCEDES-BENZ", "mercedes": "MERCEDES-BENZ", "mb": "MERCEDES-BENZ", "mini": "MINI",
    "mitsubishi": "MITSUBISHI", "nissan": "NISSAN", "opel": "OPEL", "peugeot": "PEUGEOT",
    "porsche": "PORSCHE", "renault": "RENAULT", "saab": "SAAB", "seat": "SEAT", "skoda": "SKODA",
    "škoda": "SKODA", "smart": "SMART", "ssangyong": "SSANGYONG", "subaru": "SUBARU", "suzuki": "SUZUKI",
    "tesla": "TESLA", "toyota": "TOYOTA", "volvo": "VOLVO", "vw": "VW", "volkswagen": "VW",
    "ds": "DS", "mg": "MG", "isuzu": "ISUZU", "jaecoo": "JAECOO",
    # motos / scooters
    "yamaha": "YAMAHA", "kawasaki": "KAWASAKI", "ktm": "KTM", "ducati": "DUCATI",
    "triumph": "TRIUMPH", "harley-davidson": "HARLEY-DAVIDSON", "harley davidson": "HARLEY-DAVIDSON",
    "harley": "HARLEY-DAVIDSON", "piaggio": "PIAGGIO", "vespa": "VESPA", "aprilia": "APRILIA",
    "kymco": "KYMCO", "sym": "SYM", "peugeot motocycles": "PEUGEOT", "husqvarna": "HUSQVARNA",
    "moto guzzi": "MOTO GUZZI", "guzzi": "MOTO GUZZI", "mv agusta": "MV AGUSTA", "royal enfield": "ROYAL ENFIELD",
    "benelli": "BENELLI", "cfmoto": "CFMOTO", "cf moto": "CFMOTO", "zontes": "ZONTES", "voge": "VOGE",
    "gilera": "GILERA", "beta": "BETA", "indian": "INDIAN", "bmw motorrad": "BMW", "niu": "NIU",
    "silence": "SILENCE", "super soco": "SUPER SOCO", "brixton": "BRIXTON", "keeway": "KEEWAY",
}
# Les alias les plus longs d'abord ("mercedes-benz" avant "mercedes")
_BRAND_KEYS = sorted(_BRANDS, key=len, reverse=True)

_CURRENT_YEAR_MAX = 2027


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def clean_text(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def find_brand(text: str) -> str | None:
    """Cherche une marque connue au début du titre (ou n'importe où en dernier recours)."""
    low = " " + strip_accents(text.lower()) + " "
    for key in _BRAND_KEYS:
        k = strip_accents(key)
        if re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", low[:40]):
            return _BRANDS[key]
    for key in _BRAND_KEYS:
        k = strip_accents(key)
        if len(k) >= 4 and re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", low):
            return _BRANDS[key]
    return None


def _norm_token(tok: str) -> str:
    return re.sub(r"[^a-z0-9]", "", strip_accents(tok.lower()))


_SKIP_WORDS = {"vends", "verkaufe", "vendo", "a", "à", "zu", "verkaufen", "superbe", "top", "tres", "très",
               "magnifique", "schoner", "schöner", "neu", "neuf", "de", "la", "le", "der", "die", "das", "mit",
               "avec", "occasion", "motorrad", "roller", "scooter", "moto", "auto", "voiture", "cc", "ccm", "cm3",
               "abs", "ps", "ch", "kw", "km", "ccs"}


def model_key(brand: str | None, model: str | None, title: str, moto: bool = False) -> str | None:
    """Clé de regroupement 'MARQUE|modele' (ex: 'YAMAHA|tmax', 'VW|golf').
    Pour les motos, les chiffres sont retirés ('cb1100' -> 'cb') : la cylindrée est comparée à part."""
    if not brand:
        return None
    if model:
        tokens = model.split()
    else:
        # Prend le mot qui suit la marque dans le titre
        low = strip_accents(title.lower())
        b = None
        for key in _BRAND_KEYS:
            if _BRANDS[key] == brand:
                m = re.search(r"(?<![a-z0-9])" + re.escape(strip_accents(key)) + r"(?![a-z0-9])", low)
                if m:
                    b = m
                    break
        rest = low[b.end():] if b else low
        tokens = rest.split()
    toks = [_norm_token(x) for x in tokens]
    toks = [x for x in toks if x and x not in _SKIP_WORDS]
    for i, t in enumerate(toks):
        single = len(t) == 1
        if moto:
            t = re.sub(r"\d+[a-z]{0,2}$", "", t) if re.search(r"[a-z]", t) else ""
            if not t:
                continue
        # "X ADV" -> "xadv", "T MAX" -> "tmax" (pas pour Mercedes "C 180")
        if single and brand != "MERCEDES-BENZ" and i + 1 < len(toks) and re.fullmatch(r"[a-z]{2,5}", toks[i + 1]):
            t = t + toks[i + 1]
        # Fusionne "c 180" / "c klasse" -> "c", "t-max" -> "tmax"
        if brand == "MERCEDES-BENZ" and t in {"c", "e", "a", "b", "s", "ml", "glk", "cla", "gla", "clk", "slk", "v", "g"}:
            return f"{brand}|{t}klasse"
        if brand == "MERCEDES-BENZ" and re.fullmatch(r"([a-z]{1,3})\d{3}[a-z]*", t):
            return f"{brand}|{re.match(r'[a-z]+', t).group(0)}klasse"
        if brand == "BMW" and re.fullmatch(r"\d{3}[a-z]*", t):
            return f"{brand}|serie{t[0]}"
        return f"{brand}|{t}"
    return None


_YEAR_BAD_CONTEXT = re.compile(
    r"(mfk|expertis\w*|service|vorführung|contr[oô]l\w*|technique|ct|pneus?|reifen|garantie|bis|jusqu\w*|"
    r"vignette|batterie|courroie|zahnriemen|revision|révision|dès|depuis|seit)[\W\d]{0,8}$", re.I)


def extract_year(text: str) -> int | None:
    """Année de 1re mise en circulation trouvée dans le texte, sinon None."""
    t = text or ""
    # 1) formats explicites "1ère mise en circulation 03.2014", "Jg. 2014", "Jahrgang 2014", "année 2014"
    m = re.search(r"(?:mise en circulation|1\.?\s*inverkehrsetzung|inverkehrsetzung|jahrgang|jg\.?|ann[ée]e|baujahr|immatricolazione|anno)\D{0,15}?(?:\d{1,2}[./])?((?:19[89]|20[0-2])\d)", t, re.I)
    if m:
        return int(m.group(1))
    # 2) "09.2014" ou "09/2014" pas précédé de MFK/expertise
    for m in re.finditer(r"\b(0[1-9]|1[0-2])[./]((?:19[89]|20[0-2])\d)\b", t):
        before = t[max(0, m.start() - 15):m.start()]
        if not _YEAR_BAD_CONTEXT.search(before):
            y = int(m.group(2))
            if y <= _CURRENT_YEAR_MAX:
                return y
    # 3) année seule "2014" (pas après MFK/expertise, pas une cylindrée/km)
    for m in re.finditer(r"(?<![\d'’])(?<!\d[.,])((?:19[89]|20[0-2])\d)(?![\d'’]|[.,]\d|\s?(?:km|cc|ccm|cm))", t, re.I):
        before = t[max(0, m.start() - 15):m.start()]
        if _YEAR_BAD_CONTEXT.search(before):
            continue
        y = int(m.group(1))
        if 1985 <= y <= _CURRENT_YEAR_MAX:
            return y
    return None


def extract_km(text: str) -> int | None:
    t = text or ""
    # "155tkm", "155 tkm", "155k km" -> 155'000
    m = re.search(r"(?<![\d'’.])(\d{1,3})\s*(?:tkm|t\.km|t km|k\s?km|'tkm)\b", t, re.I)
    if m:
        return int(m.group(1)) * 1000
    # "228'570 km", "155 000 km", "155.000km", "25550 km"
    m = re.search(r"(?<![\d'’.])(\d{1,3}(?:['’.\u202f\xa0 ]\d{3})+|\d{1,6})\s*(?:km|kilom)", t, re.I)
    if m:
        return int(re.sub(r"\D", "", m.group(1)))
    return None


def extract_cc(text: str) -> int | None:
    """Cylindrée pour les motos (125, 300, 530, 750...)."""
    t = text or ""
    m = re.search(r"\b(\d{2,4})\s*(?:cc|ccm|cm3|cm³)\b", t, re.I)
    if m:
        return int(m.group(1))
    for m in re.finditer(r"(?<![\d,'’])(?<!\d\.)(50|80|125|150|200|250|300|350|390|400|500|530|560|600|650|660|690|700|750|800|850|900|1000|1100|1200|1250|1300)(?![\d.,']|\s?(?:km|chf|fr|\.-|ps|ch|kw))", t, re.I):
        return int(m.group(1))
    return None


def parse_price(s) -> int | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return int(s)
    digits = re.sub(r"[^\d.]", "", str(s).replace("'", "").replace("’", "").replace(" ", "").replace("\u202f", "").replace("\xa0", ""))
    # "4'500.00" -> "4500.00"
    if not digits:
        return None
    try:
        return int(float(digits.rstrip(".")))
    except ValueError:
        return None


def has_word(text: str, phrase: str) -> bool:
    """Vrai si `phrase` apparaît comme mot(s) entier(s) : 'kaufe' ne matche PAS 'verkaufe'."""
    return re.search(r"(?<![a-z0-9à-ÿ])" + re.escape(phrase) + r"(?![a-z0-9à-ÿ])", text) is not None
