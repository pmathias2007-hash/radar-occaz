"""RADAR OCCAZ – boucle principale.

Usage :
  python -m bot.main --minutes 18        # scanne en boucle pendant 18 min (GitHub Actions)
  python -m bot.main --once              # un seul passage
  python -m bot.main --test-telegram     # envoie un message de test
"""
from __future__ import annotations

import argparse
import random
import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

import yaml

from . import normalize as N, sources, telegram
from .pricing import PriceDB

DB_PATH = "data/prices.json.gz"
TZ = ZoneInfo("Europe/Zurich")
BOOTSTRAP_PAGES = 12      # pages lues au tout premier démarrage pour remplir la base de prix
FAIL_ALERT_AFTER = 8      # nb d'échecs d'affilée avant de te prévenir qu'un site bloque


def load_config(path="config.yaml") -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["mots_exclus"] = [w.lower() for w in cfg.get("mots_exclus") or []]
    cfg["mots_attention"] = [w.lower() for w in cfg.get("mots_attention") or []]
    cfg["mots_vendeur_presse"] = [w.lower() for w in cfg.get("mots_vendeur_presse") or []]
    return cfg


def in_budget(lst: dict, cfg: dict) -> bool:
    p = lst.get("price")
    if not p:
        return False
    rng = cfg["voitures"] if lst["category"] == "car" else cfg["motos_scooters"]
    return rng["prix_min"] <= p <= rng["prix_max"]


def excluded(lst: dict, cfg: dict) -> bool:
    text = f" {lst['title']} {lst.get('desc', '')} ".lower()
    return any(N.has_word(text, w) for w in cfg["mots_exclus"])


def run_jobs(jobs, db: PriceDB, cfg: dict, alerts: bool, stats: dict, deadline: float | None = None) -> None:
    fails = db.meta.setdefault("fails", {})
    run_fails: dict = {}          # échecs pendant CE passage
    for name, url, parser in jobs:
        if deadline and time.time() > deadline:
            print("Temps écoulé, on s'arrête là pour ce passage.")
            break
        if run_fails.get(name, 0) >= 2 and not stats.get(name):
            continue              # site bloqué : inutile d'insister sur les pages suivantes
        try:
            html = sources.http_get(url)
            listings = parser(html)
            if not listings:
                raise RuntimeError("0 annonce lue (le site a peut-être changé)")
            stats.setdefault(name, 0)
            stats[name] += len(listings)
            print(f"[{name}] {len(listings)} annonces lues")
            if fails.get(name, 0) >= FAIL_ALERT_AFTER:
                telegram.send_text(f"✅ {name} fonctionne de nouveau.")
            fails[name] = 0
        except Exception as e:
            fails[name] = fails.get(name, 0) + 1
            run_fails[name] = run_fails.get(name, 0) + 1
            print(f"[{name}] échec #{fails[name]} : {e}")
            if fails[name] == FAIL_ALERT_AFTER:
                telegram.send_text(f"⚠️ <b>{name}</b> ne répond plus depuis {FAIL_ALERT_AFTER} essais.\n"
                                   f"Erreur : {str(e)[:150]}\nLe bot continue avec les autres sites.")
            time.sleep(random.uniform(1.5, 3.5))
            continue

        for lst in listings:
            process_listing(lst, db, cfg, alerts)
        time.sleep(random.uniform(1.5, 4.0))  # on reste poli avec les sites


def process_listing(lst: dict, db: PriceDB, cfg: dict, alerts: bool) -> None:
    if lst.get("sale_type") == "enchère":
        if cfg.get("ricardo_achat_direct_seulement", True):
            return  # prix d'enchère = pas un vrai prix, on ignore
    if not in_budget(lst, cfg) or excluded(lst, cfg):
        return
    prev = db.known(lst)
    reason = None
    if prev is None:
        if db.is_cross_duplicate(lst):
            db.add(lst)
            return
        reason = "new"
    elif prev[3] and lst["price"] < prev[3] * 0.95:
        reason = "drop"  # baisse de prix d'au moins 5 %
    ref = db.reference(lst, cfg.get("comparables_min", 5)) if reason else None
    db.add(lst)
    if not alerts or not ref or ref["ratio"] is None:
        return
    if ref["ratio"] <= cfg["seuil_bonne_affaire"]:
        already = prev[6] if prev else None
        if already and lst["price"] >= already:
            return
        if telegram.send_alert(lst, ref, cfg, reason):
            db.mark_alerted(lst)
            day = db.meta.setdefault("day", {})
            day["alerts"] = day.get("alerts", 0) + 1
            print(f"ALERTE -{round((1 - ref['ratio']) * 100)}% {lst['title']} {lst['price']} CHF")


def daily_summary(db: PriceDB):
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    day = db.meta.setdefault("day", {})
    if day.get("date") != today:
        db.meta["day"] = day = {"date": today, "seen": 0, "alerts": 0, "sent": False}
    if now.hour >= 21 and not day.get("sent"):
        telegram.send_text(
            f"📊 <b>Résumé du jour</b>\n{day.get('seen', 0)} nouvelles annonces analysées\n"
            f"{day.get('alerts', 0)} bonnes affaires envoyées\nBase de prix : {len(db):,} annonces".replace(",", "'"))
        day["sent"] = True


def bootstrap(db: PriceDB, cfg: dict):
    telegram.send_text("🚀 <b>Radar Occaz démarre.</b>\nJe remplis la base de prix (environ 10 min). "
                       "Aucune alerte pendant ce temps, c'est normal.")
    stats: dict = {}
    run_jobs(sources.build_jobs(cfg, pages=BOOTSTRAP_PAGES), db, cfg, alerts=False, stats=stats,
             deadline=time.time() + 12 * 60)
    db.meta["fails"] = {}  # les échecs du démarrage sont dans le rapport, pas besoin d'alerte en plus
    db.meta["bootstrapped"] = time.time()
    db.save()
    lines = [f"✅ {name} : {n} annonces lues" for name, n in sorted(stats.items())]
    all_names = {name for name, _, _ in sources.build_jobs(cfg, pages=1)}
    for name in sorted(all_names - set(stats)):
        lines.append(f"❌ {name} : aucune annonce lue (bloqué ?)")
    telegram.send_text("📋 <b>Rapport de démarrage</b>\n" + "\n".join(lines) +
                       f"\n\nBase de prix : {len(db)} annonces. Les alertes commencent maintenant. "
                       "Elles deviendront plus précises au fil des jours.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=0, help="durée de la boucle")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--test-telegram", action="store_true")
    args = ap.parse_args()

    if args.test_telegram:
        ok = telegram.send_text("👋 Test réussi ! Ton bot Radar Occaz peut t'envoyer des messages.")
        print("OK" if ok else "ÉCHEC")
        return

    cfg = load_config()
    db = PriceDB(DB_PATH)
    if not db.meta.get("bootstrapped"):
        bootstrap(db, cfg)

    end = time.time() + args.minutes * 60
    pause = max(2, cfg.get("minutes_entre_deux_scans", 4)) * 60
    while True:
        start = time.time()
        stats: dict = {}
        before = len(db)
        try:
            daily_summary(db)
            run_jobs(sources.build_jobs(cfg, pages=1), db, cfg, alerts=True, stats=stats)
            day = db.meta.setdefault("day", {})
            day["seen"] = day.get("seen", 0) + max(0, len(db) - before)
        except Exception:
            traceback.print_exc()
        db.save()
        print(datetime.now(TZ).strftime("%H:%M:%S"), "cycle terminé", stats, "base:", len(db))
        if args.once or time.time() + pause > end:
            break
        time.sleep(max(10, pause - (time.time() - start)))


if __name__ == "__main__":
    main()
