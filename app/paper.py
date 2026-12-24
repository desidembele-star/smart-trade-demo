"""Portefeuille de DÉMONSTRATION sur prix réels. Aucun ordre réel n'est jamais envoyé."""
import json
from datetime import datetime, timezone
from .signals import analyze

SPREAD = {"EUR/USD": 0.0001, "GBP/USD": 0.00012, "USD/JPY": 0.012, "XAU/USD": 0.3}
TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400}
DEFAULTS = {"capital": 10000.0, "risk_pct": 0.5, "daily_pct": 2.0, "watchlist": [{"symbol": "EUR/USD", "tf": "15m"}]}
MAX_REQ_PER_DAY = 600      # le plan gratuit de Twelve Data est limité (vérifiez votre quota)

def init(c):
    c.execute("CREATE TABLE IF NOT EXISTS paper_cfg(k TEXT PRIMARY KEY, v TEXT)")
    c.execute("""CREATE TABLE IF NOT EXISTS paper_pos(id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, tf TEXT,
        side TEXT, entry REAL, sl REAL, tp REAL, units REAL, risk REAL, open_t TEXT, opened_at TEXT,
        status TEXT DEFAULT 'open', exit REAL, pnl REAL, closed_at TEXT, reason TEXT)""")

def get_cfg(c):
    cfg = json.loads(json.dumps(DEFAULTS))
    for k, v in c.execute("SELECT k, v FROM paper_cfg"):
        cfg[k] = json.loads(v)
    return cfg

def requests_per_day(wl):
    return sum(86400 / TF_SECONDS[w["tf"]] for w in wl)

def update_cfg(c, upd, symbols):
    out = {}
    if "risk_pct" in upd:
        v = float(upd["risk_pct"])
        if not 0.05 <= v <= 2: raise ValueError("Risque par opération : entre 0,05 % et 2 %")
        out["risk_pct"] = v
    if "daily_pct" in upd:
        v = float(upd["daily_pct"])
        if not 0.5 <= v <= 10: raise ValueError("Perte journalière : entre 0,5 % et 10 %")
        out["daily_pct"] = v
    if "watchlist" in upd:
        wl = upd["watchlist"]
        if not isinstance(wl, list) or len(wl) > 3: raise ValueError("3 surveillances au maximum")
        seen = set()
        for w in wl:
            if w.get("symbol") not in symbols or w.get("tf") not in TF_SECONDS: raise ValueError("Actif ou timeframe invalide")
            if (w["symbol"], w["tf"]) in seen: raise ValueError("Surveillance en double")
            seen.add((w["symbol"], w["tf"]))
        if requests_per_day(wl) > MAX_REQ_PER_DAY:
            raise ValueError(f"Trop de requêtes par jour ({requests_per_day(wl):.0f} > {MAX_REQ_PER_DAY}) : choisissez des unités de temps plus longues")
        out["watchlist"] = [{"symbol": w["symbol"], "tf": w["tf"]} for w in wl]
    for k, v in out.items():
        c.execute("INSERT OR REPLACE INTO paper_cfg VALUES(?,?)", (k, json.dumps(v)))

def reset(c, capital):
    capital = float(capital)
    if not 100 <= capital <= 1e7: raise ValueError("Capital : entre 100 et 10 000 000")
    c.execute("DELETE FROM paper_pos")
    c.execute("INSERT OR REPLACE INTO paper_cfg VALUES('capital', ?)", (json.dumps(capital),))

def equity(c):
    return get_cfg(c)["capital"] + (c.execute("SELECT COALESCE(SUM(pnl),0) FROM paper_pos WHERE status='closed'").fetchone()[0])

def today_loss(c, now):
    s = c.execute("SELECT COALESCE(SUM(pnl),0) FROM paper_pos WHERE status='closed' AND substr(closed_at,1,10)=?", (now.date().isoformat(),)).fetchone()[0]
    return max(0.0, -s)

def blocked(c, now):
    cfg = get_cfg(c)
    return today_loss(c, now) >= cfg["capital"] * cfg["daily_pct"] / 100

def _close(c, pid, symbol, side, entry, units, exit_px, now, reason):
    d = 1 if side == "BUY" else -1
    diff = (exit_px - entry) * d - SPREAD[symbol] / 2           # coût de sortie
    pnl = diff * units / (exit_px if symbol == "USD/JPY" else 1)
    c.execute("UPDATE paper_pos SET status='closed', exit=?, pnl=?, closed_at=?, reason=? WHERE id=?",
              (exit_px, pnl, now.isoformat(), reason, pid))

def step(c, symbol, tf, cs, now=None):
    now = now or datetime.now(timezone.utc)
    cfg = get_cfg(c)
    # 1) suivre les positions ouvertes (Stop Loss testé AVANT Take Profit : hypothèse prudente)
    rows = c.execute("SELECT id, side, entry, sl, tp, units, open_t FROM paper_pos WHERE status='open' AND symbol=? AND tf=?", (symbol, tf)).fetchall()
    for pid, side, entry, sl, tp, units, open_t in rows:
        d = 1 if side == "BUY" else -1
        if open_t < cs[0]["t"].isoformat():
            _close(c, pid, symbol, side, entry, units, cs[-1]["c"], now, "donnees_manquantes"); continue
        for x in (x for x in cs if x["t"].isoformat() > open_t):
            if (x["l"] <= sl) if d == 1 else (x["h"] >= sl):
                _close(c, pid, symbol, side, entry, units, sl - d * SPREAD[symbol] / 2, now, "stop_loss"); break
            if (x["h"] >= tp) if d == 1 else (x["l"] <= tp):
                _close(c, pid, symbol, side, entry, units, tp, now, "take_profit"); break
    # 2) ouvrir une nouvelle position si les règles de protection le permettent
    if blocked(c, now): return "limite_journaliere"
    if c.execute("SELECT 1 FROM paper_pos WHERE status='open' AND symbol=?", (symbol,)).fetchone(): return "position_deja_ouverte"
    res = analyze(cs)
    if res["signal"] == "WAIT": return "wait"
    last_t = cs[-1]["t"].isoformat()
    if c.execute("SELECT 1 FROM paper_pos WHERE symbol=? AND tf=? AND open_t=?", (symbol, tf, last_t)).fetchone(): return "deja_traite"
    d = 1 if res["signal"] == "BUY" else -1
    entry = res["entry"] + d * SPREAD[symbol]                   # demi-spread + glissement simulés
    dist = abs(entry - res["stop_loss"])
    if dist <= 0: return "stop_invalide"
    risk = equity(c) * cfg["risk_pct"] / 100
    units = risk * (entry if symbol == "USD/JPY" else 1) / dist
    c.execute("INSERT INTO paper_pos(symbol,tf,side,entry,sl,tp,units,risk,open_t,opened_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (symbol, tf, res["signal"], entry, res["stop_loss"], res["take_profit"], units, risk, last_t, now.isoformat()))
    return "ouverte"

def snapshot(c, now=None):
    now = now or datetime.now(timezone.utc)
    cfg = get_cfg(c)
    cols = "id,symbol,tf,side,entry,sl,tp,units,risk,opened_at,exit,pnl,closed_at,reason"
    op = [dict(zip(cols.split(","), r)) for r in c.execute(f"SELECT {cols} FROM paper_pos WHERE status='open' ORDER BY id DESC")]
    cl = [dict(zip(cols.split(","), r)) for r in c.execute(f"SELECT {cols} FROM paper_pos WHERE status='closed' ORDER BY id DESC")]
    n, wins = len(cl), sum(1 for x in cl if x["pnl"] > 0)
    return {"config": cfg, "equity": equity(c), "ouvertes": op, "fermees": cl[:20], "operations": n,
            "taux_reussite": wins / n if n else None, "resultat": sum(x["pnl"] for x in cl),
            "resultat_R": sum(x["pnl"] / x["risk"] for x in cl if x["risk"]),
            "perte_du_jour": today_loss(c, now), "limite_jour": cfg["capital"] * cfg["daily_pct"] / 100,
            "bloque": blocked(c, now), "requetes_par_jour": requests_per_day(cfg["watchlist"]),
            "avertissement": "Simulation sur prix réels : aucun ordre réel. Le moteur n'est pas validé."}
