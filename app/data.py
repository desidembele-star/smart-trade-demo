"""Données réelles via Twelve Data (https://twelvedata.com). La clé reste côté serveur."""
import os, json, urllib.request, urllib.parse
from datetime import datetime, timezone

class DataUnavailable(Exception):
    pass

INTERVALS = {"1m": ("1min", 60), "5m": ("5min", 300), "15m": ("15min", 900),
             "30m": ("30min", 1800), "1h": ("1h", 3600), "4h": ("4h", 14400)}

def marche_ouvert(t):
    """Faux pendant la fermeture du week-end (vendredi dès 21h UTC jusqu'au dimanche 22h UTC, prudent été/hiver).
    Le fournisseur envoie alors des bougies à mèches aberrantes (constaté le samedi 31/10/2026) : on les écarte."""
    wd = t.weekday()
    return not (wd == 5 or (wd == 4 and t.hour >= 21) or (wd == 6 and t.hour < 22))

def parse_values(values, step_s, now=None, max_age_factor=3, filtre=True):
    """Valide et trie les bougies. Lève DataUnavailable si douteuses ou trop anciennes."""
    out = []
    try:
        for v in values:
            c = {"t": datetime.strptime(v["datetime"][:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc),
                 "o": float(v["open"]), "h": float(v["high"]), "l": float(v["low"]), "c": float(v["close"])}
            if min(c["o"], c["h"], c["l"], c["c"]) <= 0 or c["h"] < max(c["o"], c["c"]) or c["l"] > min(c["o"], c["c"]):
                raise DataUnavailable("Bougie incohérente")
            out.append(c)
    except (KeyError, ValueError, TypeError) as e:
        raise DataUnavailable(f"Format de données invalide : {e}")
    if not out:
        raise DataUnavailable("Aucune donnée reçue")
    out.sort(key=lambda c: c["t"])
    if filtre:
        out = [c for c in out if marche_ouvert(c["t"])]
        if not out:
            raise DataUnavailable("Marché fermé (week-end) : aucune bougie exploitable")
    age = ((now or datetime.now(timezone.utc)) - out[-1]["t"]).total_seconds()
    if max_age_factor is not None and age > step_s * max_age_factor:
        raise DataUnavailable("Données trop anciennes (marché fermé ou flux en panne)")
    return out

def fetch(symbol, tf, size=300, filtre=True, frais=True):
    key = os.environ.get("TWELVEDATA_API_KEY")
    if not key: raise DataUnavailable("Clé API absente (fichier .env)")
    if tf not in INTERVALS: raise DataUnavailable("Timeframe inconnu")
    name, step = INTERVALS[tf]
    url = "https://api.twelvedata.com/time_series?" + urllib.parse.urlencode(
        {"symbol": symbol, "interval": name, "outputsize": size, "timezone": "UTC"})
    req = urllib.request.Request(url, headers={"Authorization": f"apikey {key}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.load(r)
    except Exception as e:
        raise DataUnavailable(f"Connexion impossible : {e}")
    if body.get("status") == "error" or "values" not in body:
        raise DataUnavailable(body.get("message", "Réponse invalide"))
    return parse_values(body["values"], step, max_age_factor=3 if frais else None, filtre=filtre)
