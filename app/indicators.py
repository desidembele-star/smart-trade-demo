"""Indicateurs techniques en Python pur (sans dépendance)."""

def ema(values, period):
    k = 2 / (period + 1)
    out, e = [], values[0]
    for i, x in enumerate(values):
        e = x if i == 0 else x * k + e * (1 - k)
        out.append(e)
    return out

def rsi(closes, period=14):
    if len(closes) <= period:
        raise ValueError("Pas assez de données pour le RSI")
    g = l = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        g += max(d, 0); l += max(-d, 0)
    g /= period; l /= period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        g = (g * (period - 1) + max(d, 0)) / period
        l = (l * (period - 1) + max(-d, 0)) / period
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)

def atr(candles, period=14):
    if len(candles) <= period:
        raise ValueError("Pas assez de données pour l'ATR")
    tr = [max(c["h"] - c["l"], abs(c["h"] - p["c"]), abs(c["l"] - p["c"]))
          for p, c in zip(candles, candles[1:])]
    a = sum(tr[:period]) / period
    for t in tr[period:]:
        a = (a * (period - 1) + t) / period
    return a

def macd(closes, fast=12, slow=26, signal=9):
    line = [a - b for a, b in zip(ema(closes, fast), ema(closes, slow))]
    sig = ema(line, signal)
    return line, sig, [a - b for a, b in zip(line, sig)]

def support_resistance(candles, lookback=50):
    w = candles[-lookback:]
    return min(c["l"] for c in w), max(c["h"] for c in w)

def adx(candles, period=14):
    """Force de tendance (ADX de Wilder). Sous ~20-25 : marché sans direction claire."""
    if len(candles) < 2 * period + 2:
        raise ValueError("Pas assez de données pour l'ADX")
    tr, pdm, ndm = [], [], []
    for p, c in zip(candles, candles[1:]):
        up, dn = c["h"] - p["h"], p["l"] - c["l"]
        pdm.append(up if up > dn and up > 0 else 0.0)
        ndm.append(dn if dn > up and dn > 0 else 0.0)
        tr.append(max(c["h"] - c["l"], abs(c["h"] - p["c"]), abs(c["l"] - p["c"])))
    def smooth(x):
        s = sum(x[:period]); out = [s]
        for v in x[period:]:
            s = s - s / period + v; out.append(s)
        return out
    dx = []
    for t, p, n in zip(smooth(tr), smooth(pdm), smooth(ndm)):
        pi, ni = (100 * p / t, 100 * n / t) if t else (0, 0)
        dx.append(0.0 if pi + ni == 0 else 100 * abs(pi - ni) / (pi + ni))
    a = sum(dx[:period]) / period
    for v in dx[period:]:
        a = (a * (period - 1) + v) / period
    return a

def clean_candles(candles, k=8.0, cap=2.0, lookback=50):
    """Limite les mèches aberrantes : amplitude > k × médiane des `lookback` bougies PRÉCÉDENTES.
    La médiane locale suit les changements de volatilité (réouverture, annonces) : seules les
    bougies isolées et extrêmes sont touchées. Ouverture et clôture ne sont jamais modifiées.
    Retourne (bougies, nombre de bougies touchées)."""
    rng = [c["h"] - c["l"] for c in candles]
    out, n = [], 0
    for i, c in enumerate(candles):
        prev = sorted(rng[max(0, i - lookback):i])
        med = prev[len(prev) // 2] if len(prev) >= 20 else 0
        if med > 0 and rng[i] > k * med:
            n += 1
            top, bot = max(c["o"], c["c"]), min(c["o"], c["c"])
            c = {**c, "h": min(c["h"], top + cap * med), "l": max(c["l"], bot - cap * med)}
        out.append(c)
    return out, n
