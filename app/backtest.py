"""Backtest avec spread, slippage et frais. Résultats en multiples de R (risque initial)."""
from .signals import analyze, MIN_CANDLES

WINDOW = 300      # même fenêtre que le mode direct (300 bougies)
MIN_TRADES = 30   # en dessous, le résultat n'est pas significatif

def backtest(candles, spread=0.0, slippage=0.0, fee=0.0, min_rr=2.0, adx_min=25.0, start=None, end=None, analyze_fn=analyze, detail=False):
    end = end or len(candles)
    trades, liste, i = [], [], max(MIN_CANDLES, start or 0)
    while i < end - 1:
        s = analyze_fn(candles[max(0, i - WINDOW + 1):i + 1], min_rr, adx_min=adx_min)
        if s["signal"] == "WAIT":
            i += 1; continue
        d = 1 if s["signal"] == "BUY" else -1
        entry = candles[i + 1]["o"] + d * (spread / 2 + slippage)   # entrée à l'ouverture suivante
        sl, tp = s["stop_loss"], s["take_profit"]
        risk = abs(entry - sl)
        if risk <= 0: i += 1; continue
        exit_px, j, raison = candles[end - 1]["c"], end - 1, "fin_des_donnees"
        for j in range(i + 1, end):
            x = candles[j]
            hit_sl = x["l"] <= sl if d == 1 else x["h"] >= sl
            hit_tp = x["h"] >= tp if d == 1 else x["l"] <= tp
            if hit_sl: exit_px, raison = sl - d * slippage, "stop_loss"; break           # SL prioritaire (prudent)
            if hit_tp: exit_px, raison = tp, "take_profit"; break
        r = ((exit_px - entry) * d - spread / 2 - fee) / risk
        trades.append(round(r, 4))
        t = candles[i].get("t"); liste.append({"signal_bougie": t.isoformat() if t else i, "sens": s["signal"], "entree": round(entry, 5),
            "raison": raison, "R": round(r, 2)})
        i = j + 1
    wins = [t for t in trades if t > 0]
    eq = peak = dd = 0.0
    for t in trades:
        eq += t; peak = max(peak, eq); dd = max(dd, peak - eq)
    extra = {"liste": liste[-25:][::-1]} if detail else {}
    return {**extra, "trades": len(trades), "win_rate": len(wins) / len(trades) if trades else None,
            "total_R": sum(trades), "avg_R": sum(trades) / len(trades) if trades else None,
            "max_drawdown_R": dd,
            "avertissement": "Performances passées : aucune garantie de résultats futurs."}

def backtest_split(candles, split=0.5, **kw):
    """1re moitié = période de réglage ; 2e moitié = vérification sur des données jamais regardées."""
    k = int(len(candles) * split)
    a, b = backtest(candles, end=k, **kw), backtest(candles, start=k, **kw)
    if min(a["trades"], b["trades"]) < MIN_TRADES:
        v = f"ÉCHANTILLON INSUFFISANT (moins de {MIN_TRADES} opérations sur une moitié) : aucune conclusion possible"
    elif a["total_R"] > 0 and b["total_R"] > 0:
        v = "POSITIF DES DEUX CÔTÉS : à confirmer sur d'autres actifs, puis en démo"
    else:
        v = "NON VALIDÉ : au moins une moitié est négative"
    return {"verdict": v, "premiere_moitie": a, "seconde_moitie": b}
