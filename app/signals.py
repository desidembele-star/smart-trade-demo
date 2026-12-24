"""Moteur de signaux : BUY / SELL / WAIT. Jamais de signal sans données valides."""
from .indicators import ema, rsi, atr, macd, support_resistance, adx, clean_candles

MIN_CANDLES = 120
LABELS = ["Tendance EMA 9 > 20 > 50", "MACD dans le sens du signal",
          "RSI en zone saine", "Tendance de fond alignée", "Espace avant support/résistance"]

def analyze(candles, min_rr=2.0, atr_mult=1.5, adx_min=25.0, nettoyage=False):
    if len(candles) < MIN_CANDLES:
        raise ValueError(f"Il faut au moins {MIN_CANDLES} bougies")
    n_anom = 0
    if nettoyage:                                   # désactivé par défaut : voir README
        candles, n_anom = clean_candles(candles)
    c = [x["c"] for x in candles]; n = len(c) - 1
    e9, e20, e50 = ema(c, 9), ema(c, 20), ema(c, 50)
    _, _, hist = macd(c)
    r, a = rsi(c), atr(candles)
    sup, res = support_resistance(candles)
    htf = c[::-1][::4][::-1]                      # tendance de fond : 1 bougie sur 4
    he = ema(htf, 20); q = len(htf) - 1
    htf_up = htf[q] > he[q] > he[q - 3]; htf_dn = htf[q] < he[q] < he[q - 3]
    px = c[n]
    buy = [e9[n] > e20[n] > e50[n], hist[n] > 0 and hist[n] >= hist[n - 1], 50 < r < 68, htf_up, res - px > .5 * a]
    sell = [e9[n] < e20[n] < e50[n], hist[n] < 0 and hist[n] <= hist[n - 1], 32 < r < 50, htf_dn, px - sup > .5 * a]
    side, ok = "WAIT", buy
    if buy[0] and buy[3] and sum(buy) >= 4: side = "BUY"
    elif sell[0] and sell[3] and sum(sell) >= 4: side, ok = "SELL", sell
    ax = adx(candles); filtre = None
    if side != "WAIT" and ax < adx_min:        # filtre : pas de signal sans tendance réelle
        side, ok, filtre = "WAIT", [False] * 5, f"ADX {ax:.1f} < {adx_min:g} : marché sans tendance claire"
    d = 1 if side != "SELL" else -1
    out = {"signal": side, "entry": px, "rsi": r, "atr": a, "support": sup, "resistance": res,
           "anomalies": n_anom, "adx": ax, "filtre": filtre, "ema9": e9[n], "ema20": e20[n], "ema50": e50[n], "macd_hist": hist[n],
           "reasons": [l for l, v in zip(LABELS, ok) if v], "confidence": None,
           "note": "Confiance non affichée : elle exige une calibration par backtest."}
    if side != "WAIT":
        out.update(stop_loss=px - d * atr_mult * a, take_profit=px + d * atr_mult * a * max(2.0, min_rr),
                   risk_reward=max(2.0, min_rr))
    return out

def position_size(capital, risk_pct, entry, stop):
    """Quantité d'unités telle que la perte au Stop Loss = capital × risque %."""
    dist = abs(entry - stop)
    if dist <= 0: raise ValueError("Stop Loss invalide")
    return capital * risk_pct / 100 / dist
