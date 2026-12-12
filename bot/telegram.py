"""Envoi des alertes sur Telegram."""
from __future__ import annotations

import html
import os
import time

import requests

from .normalize import has_word

API = "https://api.telegram.org/bot{token}/{method}"

SITE_NAMES = {"autoscout24": "AutoScout24", "motoscout24": "MotoScout24", "tutti": "Tutti",
              "anibis": "Anibis", "ricardo": "Ricardo"}


def _creds():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return token, chat


def _call(method: str, **params) -> bool:
    token, chat = _creds()
    if not token or not chat:
        print(f"[telegram désactivé] {method}: {params.get('text') or params.get('caption')}")
        return True
    params["chat_id"] = chat
    for attempt in range(3):
        try:
            r = requests.post(API.format(token=token, method=method), data=params, timeout=20)
            if r.status_code == 429:  # trop de messages -> on attend
                time.sleep(int(r.json().get("parameters", {}).get("retry_after", 5)) + 1)
                continue
            if r.ok:
                return True
            print(f"Telegram {method} erreur {r.status_code}: {r.text[:200]}")
            return False
        except requests.RequestException as e:
            print(f"Telegram réseau: {e}")
            time.sleep(3)
    return False


def send_text(text: str) -> bool:
    return _call("sendMessage", text=text, parse_mode="HTML", disable_web_page_preview="true")


def fmt_chf(n) -> str:
    return f"{int(n):,}".replace(",", "'") if n is not None else "?"


def format_alert(lst: dict, ref: dict, cfg: dict, reason: str = "new") -> str:
    e = html.escape
    pct = round((1 - ref["ratio"]) * 100)
    fire = "🔥🔥" if ref["ratio"] <= cfg["seuil_super_affaire"] else "🔥"
    head = f"{fire} <b>-{pct}%</b> · {e(lst['title'][:80])}"
    if reason == "drop":
        head = "📉 <b>Baisse de prix</b>\n" + head
    lines = [head, f"💰 <b>{fmt_chf(lst['price'])} CHF</b>  (marché ≈ {fmt_chf(ref['ref'])} CHF, {ref['n']} annonces comparables{', approx.' if ref['approx'] else ''})"]
    details = []
    if lst.get("year"):
        details.append(str(lst["year"]))
    if lst.get("km") is not None:
        details.append(f"{fmt_chf(lst['km'])} km")
    if lst.get("cc"):
        details.append(f"{lst['cc']} cm³")
    if lst.get("expertise"):
        details.append("Expertisé ✅")
    if details:
        lines.append("🚗 " + " · ".join(details) if lst["category"] == "car" else "🏍 " + " · ".join(details))
    where = [x for x in [lst.get("location"), {"privé": "Particulier", "pro": "Garage/pro"}.get(lst.get("seller"))] if x]
    if where:
        lines.append("📍 " + " · ".join(e(w) for w in where))
    text_low = (lst["title"] + " " + lst.get("desc", "")).lower()
    warn = [w for w in cfg.get("mots_attention", []) if has_word(text_low, w)]
    if warn:
        lines.append("⚠️ " + e(", ".join(warn)) + " → compte le coût de l'expertise")
    rush = [w for w in cfg.get("mots_vendeur_presse", []) if has_word(text_low, w)]
    if rush:
        lines.append("⏱ Vendeur pressé : " + e(", ".join(rush)))
    if ref["ratio"] < 0.45:
        lines.append("🚩 Prix anormalement bas : possible arnaque, erreur ou gros défaut. Jamais d'acompte avant d'avoir vu le véhicule !")
    if lst.get("published") and "T" in str(lst["published"]):
        lines.append("🕒 Publiée à " + str(lst["published"])[11:16])
    if lst.get("sale_type", "fixe") != "fixe":
        lines.append("🔨 Ricardo : " + e(lst["sale_type"]))
    lines.append(f'🔗 <a href="{e(lst["url"])}">Voir sur {SITE_NAMES.get(lst["source"], lst["source"])}</a>')
    return "\n".join(lines)


def send_alert(lst: dict, ref: dict, cfg: dict, reason: str = "new") -> bool:
    text = format_alert(lst, ref, cfg, reason)
    if lst.get("image") and len(text) < 1000:
        if _call("sendPhoto", photo=lst["image"], caption=text, parse_mode="HTML"):
            return True
    return send_text(text)
