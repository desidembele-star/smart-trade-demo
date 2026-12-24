"""Idée n°2 : retour à la moyenne (contre-tendance). Paramètres STANDARD, fixés AVANT tout test :
Bollinger (20, 2 écarts-types) + RSI 14 aux extrêmes 30/70. Stop Loss 1,5 × ATR, Take Profit 1:2."""
from .indicators import rsi, atr
from .signals import MIN_CANDLES

def analyze_mr(candles, min_rr=2.0, atr_mult=1.5, adx_min=None):
    if len(candles) < MIN_CANDLES:
        raise ValueError(f"Il faut au moins {MIN_CANDLES} bougies")
    c = [x["c"] for x in candles]; px = c[-1]
    w = c[-20:]; m = sum(w) / 20
    sd = (sum((v - m) ** 2 for v in w) / 20) ** 0.5
    haut, bas = m + 2 * sd, m - 2 * sd
    r, a = rsi(c), atr(candles)
    side, why = "WAIT", []
    if sd > 0 and px < bas and r < 30: side, why = "BUY", ["Prix sous la bande de Bollinger basse", "RSI sous 30 (survente)"]
    elif sd > 0 and px > haut and r > 70: side, why = "SELL", ["Prix au-dessus de la bande de Bollinger haute", "RSI au-dessus de 70 (surachat)"]
    out = {"signal": side, "entry": px, "rsi": r, "atr": a, "moyenne": m, "bande_haute": haut, "bande_basse": bas,
           "reasons": why, "confidence": None, "strategie": "retour_moyenne"}
    if side != "WAIT":
        d = 1 if side == "BUY" else -1; rr = max(2.0, min_rr)
        out.update(stop_loss=px - d * atr_mult * a, take_profit=px + d * atr_mult * a * rr, risk_reward=rr)
    return out
