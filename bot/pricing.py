"""Base de prix + calcul du prix de référence (médiane d'annonces comparables)."""
from __future__ import annotations

import gzip
import json
import os
import re
import statistics
import time

from . import normalize as N

DAY = 86400
KEEP_DAYS = 150


class PriceDB:
    """obs[uid] = [key, year, km, price, first_seen_ts, category, alerted_price, cc]"""

    def __init__(self, path: str):
        self.path = path
        self.obs: dict[str, list] = {}
        self.fingerprints: dict[str, float] = {}
        self.meta: dict = {}
        if os.path.exists(path):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                d = json.load(f)
            self.obs = d.get("obs", {})
            self.fingerprints = d.get("fp", {})
            self.meta = d.get("meta", {})
        self._index = None

    # ---------------------------------------------------------------- save
    def save(self):
        now = time.time()
        self.obs = {k: v for k, v in self.obs.items() if now - v[4] < KEEP_DAYS * DAY}
        self.fingerprints = {k: v for k, v in self.fingerprints.items() if now - v < 10 * DAY}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump({"obs": self.obs, "fp": self.fingerprints, "meta": self.meta}, f, separators=(",", ":"))
        os.replace(tmp, self.path)

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def uid(lst: dict) -> str:
        return f"{lst['source']}:{lst['id']}"

    @staticmethod
    def fingerprint(lst: dict) -> str:
        t = re.sub(r"[^a-z0-9]", "", N.strip_accents(lst["title"].lower()))[:35]
        return f"{lst['category']}|{t}|{lst.get('price')}"

    def known(self, lst: dict) -> list | None:
        return self.obs.get(self.uid(lst))

    def is_cross_duplicate(self, lst: dict) -> bool:
        """Même annonce déjà vue sur un autre site (même titre + même prix)."""
        fp = self.fingerprint(lst)
        return fp in self.fingerprints and self.uid(lst) not in self.obs

    def add(self, lst: dict):
        u = self.uid(lst)
        prev = self.obs.get(u)
        first = prev[4] if prev else time.time()
        alerted = prev[6] if prev else None
        self.obs[u] = [lst.get("key"), lst.get("year"), lst.get("km"), lst.get("price"), first, lst["category"], alerted,
                       lst.get("cc")]
        self.fingerprints[self.fingerprint(lst)] = time.time()
        self._index = None

    def mark_alerted(self, lst: dict):
        u = self.uid(lst)
        if u in self.obs:
            self.obs[u][6] = lst.get("price")

    def __len__(self):
        return len(self.obs)

    # ---------------------------------------------------------------- reference
    def _build_index(self):
        idx: dict[str, list] = {}
        for u, v in self.obs.items():
            if v[0] and v[3]:
                idx.setdefault(v[0], []).append((u, v))
        self._index = idx

    def reference(self, lst: dict, min_comp: int = 5) -> dict | None:
        """Prix de référence = médiane des annonces comparables (même modèle, année ±2, km proches)."""
        key, year, km, cc = lst.get("key"), lst.get("year"), lst.get("km"), lst.get("cc")
        if not key or not lst.get("price"):
            return None
        if self._index is None:
            self._build_index()
        me = self.uid(lst)
        cands = [(u, v) for u, v in self._index.get(key, []) if u != me and v[5] == lst["category"]]
        if cc:  # motos : même cylindrée (±20 %) quand elle est connue
            cands = [(u, v) for u, v in cands if len(v) < 8 or not v[7] or abs(v[7] - cc) <= cc * 0.2]
        if not cands:
            return None

        def pick(year_tol, km_filter):
            sel = []
            for _, v in cands:
                cy, ck, cp = v[1], v[2], v[3]
                if year is not None:
                    if cy is None or abs(cy - year) > year_tol:
                        continue
                if km_filter and km is not None and ck is not None:
                    if not (km * 0.5 - 20000 <= ck <= km * 1.6 + 20000):
                        continue
                sel.append(cp)
            return sel

        approx = False
        if year is not None:
            prices = pick(2, True)
            if len(prices) < min_comp:
                prices = pick(3, False)
                approx = True
            need = min_comp
        else:
            prices = [v[3] for _, v in cands]
            approx = True
            need = max(8, min_comp * 2)
        if len(prices) < need:
            return None
        med = statistics.median(prices)
        prices = [p for p in prices if p >= med * 0.35]  # vire les "1 CHF" / prix bidons
        if len(prices) < need:
            return None
        med = statistics.median(prices)
        return {"ref": int(med), "n": len(prices), "approx": approx,
                "ratio": lst["price"] / med if med else None}
