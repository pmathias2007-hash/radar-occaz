"""Lecture des annonces sur chaque site.

Chaque fonction `parse_*` reçoit le HTML d'une page de résultats et renvoie une
liste de dicts "annonce" au format commun (voir `make_listing`).
Les fonctions `fetch_*` téléchargent la page (avec pagination).
"""
from __future__ import annotations

import html as htmllib
import json
import random
import re
import time

import requests

from . import normalize as N

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
]

_session = requests.Session()


def http_get(url: str, timeout: int = 15) -> str:
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fr-CH,fr;q=0.9,de-CH;q=0.7,en;q=0.5",
    }
    last = None
    for attempt in range(2):
        try:
            r = _session.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200 and len(r.text) > 5000:
                return r.text
            last = f"HTTP {r.status_code} ({len(r.text)} octets)"
        except requests.RequestException as e:  # réseau
            last = str(e)[:150]
        if attempt == 0:
            time.sleep(2)
    raise RuntimeError(last or "erreur inconnue")


def make_listing(**kw) -> dict:
    title = N.clean_text(kw.get("title"))
    desc = N.clean_text(kw.get("desc"))
    text = f"{title} {desc}"
    brand = kw.get("brand") or N.find_brand(title) or N.find_brand(text)
    if brand:
        brand = N.find_brand(brand) or brand.upper()
    lst = {
        "source": kw["source"],
        "id": str(kw["id"]),
        "url": kw["url"],
        "title": title,
        "desc": desc[:300],
        "price": kw.get("price"),
        "year": kw.get("year") or N.extract_year(text),
        "km": kw.get("km") if kw.get("km") is not None else N.extract_km(text),
        "cc": N.extract_cc(title) if kw["category"] == "moto" else None,
        "brand": brand,
        "category": kw["category"],
        "seller": kw.get("seller"),          # "privé" / "pro" / None
        "location": kw.get("location"),
        "image": kw.get("image"),
        "published": kw.get("published"),
        "expertise": kw.get("expertise"),    # True si "Expertisé" affiché
        "sale_type": kw.get("sale_type", "fixe"),
    }
    lst["key"] = N.model_key(brand, kw.get("model"), title, moto=kw["category"] == "moto")
    if lst["cc"] is None and kw["category"] == "moto" and kw.get("model"):
        lst["cc"] = N.extract_cc(kw["model"])
    return lst


# --------------------------------------------------------------------------
#  AutoScout24 / MotoScout24  (même plateforme)
# --------------------------------------------------------------------------
SCOUT_SEARCH = {
    "autoscout24": ("https://www.autoscout24.ch", "car"),
    "motoscout24": ("https://www.motoscout24.ch", "moto"),
}


def scout_url(source: str, price_min: int, price_max: int, page: int = 0) -> str:
    base, _ = SCOUT_SEARCH[source]
    u = (f"{base}/fr/s?priceFrom={price_min}&priceTo={price_max}"
         "&sort[0][type]=CREATED_DATE&sort[0][order]=DESC")
    if page > 0:  # la pagination commence à 0
        u += f"&pagination[page]={page}"
    return u


def _ld_json_blocks(html: str) -> list:
    out = []
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            out.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    return out


def _strip_tags(fragment: str) -> str:
    fragment = re.sub(r"<(style|script|svg)[^>]*>.*?</\1>", " ", fragment, flags=re.S)
    txt = re.sub(r"<[^>]+>", "|", fragment)
    txt = htmllib.unescape(txt)
    return re.sub(r"\|[\s|]*", "|", txt)


def parse_scout(html: str, source: str) -> list[dict]:
    base, category = SCOUT_SEARCH[source]
    items = []
    for block in _ld_json_blocks(html):
        try:
            items = block["mainEntity"]["offers"]["itemListElement"]
            break
        except (KeyError, TypeError):
            continue
    # Texte des cartes (pour l'année "09.2014" et "Expertisé")
    cards = {}
    body = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", html, flags=re.S)
    for part in body.split('data-testid="listing-card-')[1:]:
        m = re.search(r'href="[^"]*?-(\d+)"', part[:600])
        if m:
            cards[m.group(1)] = _strip_tags(part[:20000])
    out = []
    for it in items:
        try:
            url = it.get("url") or it["offers"]["url"]
            lid = re.search(r"-(\d+)/?$", url).group(1)
            offer = it.get("offers", {})
            veh = offer.get("itemOffered", {})
            seller = offer.get("seller", {}) or {}
            addr = seller.get("address", {}) or {}
            card = cards.get(lid, "")
            tokens = [t.strip() for t in card.split("|") if t.strip()]
            ym = next((m for m in (re.fullmatch(r"(?:(?:0[1-9]|1[0-2])\.)?((?:19|20)\d\d)", t) for t in tokens) if m), None)
            km = (veh.get("mileageFromOdometer") or {}).get("value")
            loc = " ".join(x for x in [addr.get("postalCode"), addr.get("addressLocality")] if x)
            out.append(make_listing(
                source=source, id=lid, url=url, category=category,
                title=it.get("name") or veh.get("name"), desc=it.get("description", ""),
                brand=(it.get("brand") or {}).get("name"), model=it.get("model") or veh.get("model"),
                price=N.parse_price(offer.get("price")),
                year=int(ym.group(1)) if ym else None,
                km=int(km) if km is not None else None,
                seller="privé" if "privé" in (seller.get("name") or "").lower() else "pro",
                location=loc or None,
                image=(it.get("image") or "").replace("width=96", "width=640"),
                expertise=("Expertisé" in tokens) or None,
            ))
        except Exception:  # une annonce bizarre ne doit pas tout casser
            continue
    return out


# --------------------------------------------------------------------------
#  Tutti / Anibis  (même plateforme)
# --------------------------------------------------------------------------
TUTTI_SEARCH = {
    "tutti": "https://www.tutti.ch",
    "anibis": "https://www.anibis.ch",
}
TUTTI_CATS = {
    "car": "/fr/q/voitures/Ak8CkY2Fyc5TAwMDA",
    "moto": "/fr/q/motos/Ak8CrbW90b3JjeWNsZXOUwMDAwA",
}


def tutti_url(source: str, category: str, page: int = 1) -> str:
    return f"{TUTTI_SEARCH[source]}{TUTTI_CATS[category]}?sorting=newest&page={page}"


def _find_listings_edges(obj):
    """Cherche récursivement listings.edges dans le JSON Next.js."""
    if isinstance(obj, dict):
        if "listings" in obj and isinstance(obj["listings"], dict) and "edges" in obj["listings"]:
            return obj["listings"]["edges"]
        for v in obj.values():
            r = _find_listings_edges(v)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_listings_edges(v)
            if r is not None:
                return r
    return None


def parse_tutti(html: str, source: str, category: str) -> list[dict]:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    edges = _find_listings_edges(data) or []
    out = []
    for e in edges:
        n = e.get("node", {})
        try:
            src = (n.get("source") or {}).get("id", source)
            if src not in ("tutti", "anibis"):
                continue  # annonce Ricardo recopiée -> déjà couverte par le scan Ricardo
            loc = n.get("localization") or {}
            pc = n.get("postcodeInformation") or {}
            canton = (pc.get("canton") or {}).get("shortName")
            seller = n.get("sellerInfo") or {}
            out.append(make_listing(
                source=source, id=n["listingID"], category=category,
                url=f"{TUTTI_SEARCH[source]}/fr/vi/{n['listingID']}",
                title=loc.get("title"), desc=loc.get("body"),
                price=N.parse_price(n.get("formattedPrice")),
                seller=None,  # le badge "pro" de Tutti n'est pas fiable (des particuliers l'ont)
                location=" ".join(x for x in [pc.get("postcode"), pc.get("locationName"), f"({canton})" if canton else None] if x) or None,
                image=((n.get("thumbnail") or {}).get("retinaRendition") or {}).get("src"),
                published=n.get("timestamp"),
            ))
        except Exception:
            continue
    return out


# --------------------------------------------------------------------------
#  Ricardo
# --------------------------------------------------------------------------
RICARDO_CATS = {
    "car": "https://www.ricardo.ch/fr/c/autos-69957/",
    "moto": "https://www.ricardo.ch/fr/c/moto-occasion-et-neuf-69962/",
}


def ricardo_url(category: str, page: int = 1) -> str:
    u = RICARDO_CATS[category] + "?sort=newest"
    return u + (f"&page={page}" if page > 1 else "")


_PRICE_TOKEN = re.compile(r"^\d{1,3}(?:['’]\d{3})*\.\d{2}$")


def parse_ricardo(html: str, category: str) -> list[dict]:
    items = []
    for block in _ld_json_blocks(html):
        graph = block.get("@graph", [block]) if isinstance(block, dict) else []
        for node in graph:
            if isinstance(node, dict) and node.get("@type") == "ItemList":
                items = [x.get("item", x) for x in node.get("itemListElement", [])]
    body = re.sub(r"<(style|script|svg)[^>]*>.*?</\1>", " ", html, flags=re.S)
    out = []
    for it in items:
        try:
            url = it["url"]
            lid = re.search(r"-(\d{6,})/?$", url).group(1)
            # Texte de la carte : depuis le lien vers l'annonce jusqu'au lien suivant
            pos = body.find(f"-{lid}/\"")
            card = ""
            if pos >= 0:
                nxt = body.find('href="/fr/a/', pos + 20)
                card = _strip_tags(body[pos: nxt if nxt > 0 else pos + 4000])
            tokens = [t.strip() for t in card.split("|") if t.strip()]
            sale_type, price = "enchère", None
            if "Achat direct" in tokens:
                i = tokens.index("Achat direct")
                prev = [t for t in tokens[:i] if _PRICE_TOKEN.match(t)]
                if prev:
                    price = N.parse_price(prev[-1])
                sale_type = "fixe" if "enchère" not in card else "enchère+achat direct"
            if price is None:
                price = N.parse_price((it.get("offers") or {}).get("price"))
            out.append(make_listing(
                source="ricardo", id=lid, url=url, category=category,
                title=it.get("name"), price=price, image=it.get("image"),
                sale_type=sale_type, seller=None,
            ))
        except Exception:
            continue
    return out


# --------------------------------------------------------------------------
#  Point d'entrée : toutes les pages à scanner pour un cycle
# --------------------------------------------------------------------------
def build_jobs(cfg: dict, pages: int = 1) -> list[tuple[str, str, callable]]:
    """Renvoie une liste (nom, url, parseur)."""
    sites = cfg.get("sites", {})
    car, moto = cfg["voitures"], cfg["motos_scooters"]
    jobs = []
    for p in range(pages):
        if sites.get("autoscout24", True):
            jobs.append(("AutoScout24", scout_url("autoscout24", car["prix_min"], car["prix_max"], p),
                         lambda h: parse_scout(h, "autoscout24")))
        if sites.get("motoscout24", True):
            jobs.append(("MotoScout24", scout_url("motoscout24", moto["prix_min"], moto["prix_max"], p),
                         lambda h: parse_scout(h, "motoscout24")))
        for src, label in (("tutti", "Tutti"), ("anibis", "Anibis")):
            if sites.get(src, True):
                for cat in ("car", "moto"):
                    jobs.append((f"{label} {'voitures' if cat == 'car' else 'motos'}", tutti_url(src, cat, p + 1),
                                 (lambda s, c: (lambda h: parse_tutti(h, s, c)))(src, cat)))
        if sites.get("ricardo", True):
            for cat in ("car", "moto"):
                jobs.append((f"Ricardo {'voitures' if cat == 'car' else 'motos'}", ricardo_url(cat, p + 1),
                             (lambda c: (lambda h: parse_ricardo(h, c)))(cat)))
    return jobs
