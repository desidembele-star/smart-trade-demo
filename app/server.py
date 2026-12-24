"""Serveur sans dépendance externe. Lancer : python -m app.server  (http://localhost:8000)"""
import sqlite3, json, os, time, threading, contextlib
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import pathlib
from .indicators import ema, clean_candles
from .data import fetch, DataUnavailable, INTERVALS
from .signals import analyze, position_size, MIN_CANDLES
from . import paper
from .strategie_mr import analyze_mr
from .backtest import backtest, backtest_split

WEB = pathlib.Path(__file__).resolve().parent.parent / "web" / "index.html"
SYMBOLS = {"EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD"}
DB = os.environ.get("DB_PATH", "analyses.db")
ORIGIN = os.environ.get("ALLOWED_ORIGIN", "http://localhost")

def db():
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS analyses(ts TEXT, symbol TEXT, tf TEXT, result TEXT)")
    paper.init(c)
    return c

@contextlib.contextmanager
def conn():
    c = db()
    try:
        yield c
        c.commit()
    finally:
        c.close()

STATIC = {"/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
          "/icon-192.png": ("icon-192.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}
STATUS = {}
ALLOWED = {"http://localhost:8000", "http://127.0.0.1:8000"}

def worker():
    """Interroge les données une fois par bougie pour chaque surveillance et fait vivre le portefeuille démo."""
    last = {}
    while True:
        try:
            with conn() as c: wl = paper.get_cfg(c)["watchlist"]
            for w in wl:
                k, now = (w["symbol"], w["tf"]), time.time()
                if now - last.get(k, 0) < max(60, paper.TF_SECONDS[w["tf"]]): continue
                last[k] = now
                name = f'{k[0]} {k[1]}'
                try:
                    cs = fetch(k[0], k[1])
                    with conn() as c: r = paper.step(c, k[0], k[1], cs)
                    STATUS[name] = f"{time.strftime('%H:%M:%S')} · {r}"
                except DataUnavailable as e:
                    STATUS[name] = f"{time.strftime('%H:%M:%S')} · DATA UNAVAILABLE ({e})"
        except Exception as e:
            STATUS["erreur"] = f"{type(e).__name__}: {e}"
        time.sleep(20)

def num(q, k, default, lo, hi):
    try: v = float(q.get(k, [default])[0])
    except ValueError: raise ValueError(f"{k} invalide")
    if not lo <= v <= hi: raise ValueError(f"{k} hors limites")
    return v

def route(path, q):
    sym, tf = q.get("symbol", [""])[0], q.get("tf", ["5m"])[0]
    if path == "/api/lot":      # 6 essais d'un coup (règle fixée à l'avance) pour un moteur
        fn = analyze_mr if q.get("strategie", [""])[0] == "retour" else analyze
        lignes, pos = [], 0
        for sym_, tf_ in [(a, b) for a in ("EUR/USD", "GBP/USD", "USD/JPY") for b in ("1h", "4h")]:
            sp, sl = (0.01, 0.005) if sym_ == "USD/JPY" else (0.0001, 0.00005)
            try:
                r = backtest_split(fetch(sym_, tf_, size=3000, frais=False), spread=sp, slippage=sl, adx_min=25, analyze_fn=fn)
            except DataUnavailable as e:
                lignes.append(f"{sym_} {tf_} : DATA UNAVAILABLE ({str(e)[:40]})"); continue
            a, b = r["premiere_moitie"], r["seconde_moitie"]; ok = r["verdict"].startswith("POSITIF"); pos += ok
            lignes.append(f'{sym_} {tf_} : {"OUI" if ok else "non"} | 1re {a["trades"]} ops {a["total_R"]:+.1f}R | 2e {b["trades"]} ops {b["total_R"]:+.1f}R')
        return 200, {"status": "OK", "strategie": "retour_moyenne" if fn is analyze_mr else "tendance",
                     "regle": "validée si au moins 4 essais sur 6 sont positifs des deux côtés (30 opérations minimum par moitié, frais inclus)",
                     "essais_positifs": pos, "conclusion": "VALIDÉE (à confirmer en démo)" if pos >= 4 else "NON VALIDÉE", "essais": lignes}
    if path == "/api/paper":
        with conn() as c: snap = paper.snapshot(c)
        return 200, {**snap, "statuts": dict(STATUS)}
    if path == "/api/history":
        with db() as c:
            rows = c.execute("SELECT ts,symbol,tf,result FROM analyses ORDER BY ts DESC LIMIT 50").fetchall()
        return 200, [{"ts": r[0], "symbol": r[1], "tf": r[2], **json.loads(r[3])} for r in rows]
    if path in ("/api/signal", "/api/chart", "/api/backtest", "/api/validate", "/api/brut", "/api/signaux"):
        if sym not in SYMBOLS or tf not in INTERVALS:
            return 400, {"erreur": "Actif ou timeframe non pris en charge", "actifs": sorted(SYMBOLS), "timeframes": list(INTERVALS)}
        try:
            if path in ("/api/signal", "/api/chart"):
                cap, rk = num(q, "capital", 10000, 1, 1e9), num(q, "risk_pct", 0.5, 0.01, 5)
                cs = fetch(sym, tf)
                res = analyze(cs)
                res["moteur_valide"] = False
                res["avertissement"] = "Moteur NON validé : aucune preuve d'avantage à ce jour (tests et démo). Outil d'analyse et d'apprentissage uniquement."
                if res["signal"] != "WAIT":
                    res["position_units"] = position_size(cap, rk, res["entry"], res["stop_loss"])
                with db() as c:
                    c.execute("INSERT INTO analyses VALUES(?,?,?,?)", (datetime.now(timezone.utc).isoformat(), sym, tf, json.dumps(res)))
                if path == "/api/chart":
                    c = [x["c"] for x in cs]
                    cc, na = cs, 0   # nettoyage désactivé
                    return 200, {"status": "OK", "symbol": sym, "tf": tf, "last_time": cs[-1]["t"].isoformat(),
                                 "anomalies": na, "candles": [{k: x[k] for k in "ohlc"} for x in cc[-100:]],
                                 "ema9": ema(c, 9)[-100:], "ema20": ema(c, 20)[-100:], "ema50": ema(c, 50)[-100:], "analysis": res}
                return 200, {"status": "OK", "symbol": sym, "tf": tf, **res}
            sp, sl, fee = num(q, "spread", 0.0001, 0, 1), num(q, "slippage", 0.00005, 0, 1), num(q, "fee", 0, 0, 1)
            size, adx = int(num(q, "size", 3000, 300, 5000)), num(q, "adx_min", 25, 0, 60)
            cs = fetch(sym, tf, size=size, frais=False)   # historique : pas d'exigence de fraîcheur
            fn = analyze_mr if q.get("strategie", [""])[0] == "retour" else analyze
            nom = "retour_moyenne" if fn is analyze_mr else "tendance"
            if path == "/api/brut":        # diagnostic : bougies brutes (non filtrées) d'un jour donné
                jour = q.get("jour", [""])[0]
                cs = fetch(sym, tf, size=size, filtre=False, frais=False)
                rows = [f'{x["t"]:%H:%M} {x["o"]:.5f} {x["h"]:.5f} {x["l"]:.5f} {x["c"]:.5f}' for x in cs if x["t"].date().isoformat() == jour]
                return 200, {"status": "OK", "jour": jour, "bougies_ce_jour": len(rows), "format": "heure ouv haut bas clot", "ohlc": rows[:100]}
            if path == "/api/signaux":     # diagnostic : toutes les bougies où le moteur dit BUY/SELL
                depuis, out = q.get("depuis", [""])[0], []
                for i in range(MIN_CANDLES, len(cs)):
                    if cs[i]["t"].date().isoformat() < depuis: continue
                    if fn(cs[max(0, i - 299):i + 1], 2.0, adx_min=adx)["signal"] != "WAIT":
                        out.append(f'{cs[i]["t"]:%m-%d %H:%M} ' + fn(cs[max(0, i - 299):i + 1], 2.0, adx_min=adx)["signal"])
                return 200, {"status": "OK", "depuis": depuis, "nombre": len(out), "signaux": out[-80:]}
            if path == "/api/validate":
                return 200, {"status": "OK", "strategie": nom, "bougies": len(cs), **backtest_split(cs, spread=sp, slippage=sl, fee=fee, adx_min=adx, analyze_fn=fn)}
            return 200, {"status": "OK", "strategie": nom, "bougies": len(cs), **backtest(cs, sp, sl, fee, adx_min=adx, analyze_fn=fn, detail=q.get("detail", [""])[0] == "1")}
        except DataUnavailable as e:
            return 200, {"status": "DATA UNAVAILABLE", "reason": str(e), "signal": None}
        except ValueError as e:
            return 400, {"erreur": str(e)}
    return 404, {"erreur": "Route inconnue", "routes": ["/api/signal", "/api/chart", "/api/backtest", "/api/validate", "/api/history", "/api/paper", "/api/lot"]}

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            code, data, ct = 200, WEB.read_bytes(), "text/html; charset=utf-8"
        elif u.path in STATIC:
            f, ct = STATIC[u.path]; code, data = 200, (WEB.parent / f).read_bytes()
        else:
            code, body = route(u.path, parse_qs(u.query))
            data, ct = json.dumps(body, ensure_ascii=False, indent=2, default=str).encode(), "application/json; charset=utf-8"
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", ORIGIN)
        self.end_headers(); self.wfile.write(data)
    def do_POST(self):
        org = self.headers.get("Origin")
        if org and org not in ALLOWED:
            return self.reply(403, {"erreur": "Origine refusée"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 10000: return self.reply(413, {"erreur": "Requête trop grande"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            with conn() as c:
                if self.path == "/api/paper/config": paper.update_cfg(c, body, SYMBOLS)
                elif self.path == "/api/paper/reset": paper.reset(c, body.get("capital", 10000))
                else: return self.reply(404, {"erreur": "Route inconnue"})
            self.reply(200, {"status": "OK"})
        except (ValueError, TypeError, AttributeError, json.JSONDecodeError) as e:
            self.reply(400, {"erreur": str(e)})
    def reply(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(data)
    def log_message(self, *a): pass

if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    print("SMART TRADE AI : http://localhost:8000  (Ctrl+C pour arrêter)")
    ThreadingHTTPServer(("127.0.0.1", 8000), H).serve_forever()
