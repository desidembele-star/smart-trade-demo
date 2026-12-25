"""Un relevé de la démo (pour GitHub Actions) : lit config.json, interroge les prix, met à jour etat/demo.db et resultats.md."""
import os, json, math, sqlite3
from datetime import datetime, timezone
from app import paper
from app.data import fetch, DataUnavailable

DB = os.environ.get("DEMO_DB", "etat/demo.db")
OUT = os.environ.get("DEMO_OUT", "resultats.md")
SYMBOLS = {"EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD"}
MIN_TF = 900   # le job tourne toutes les 15 min : pas d'unité de temps plus courte

def main(fetch_fn=fetch, config="config.json"):
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    neuf = not os.path.exists(DB)
    c = sqlite3.connect(DB); paper.init(c)
    conf = json.load(open(config, encoding="utf-8"))
    if neuf: paper.reset(c, conf.get("capital", 10000))
    paper.update_cfg(c, {k: conf[k] for k in ("risk_pct", "daily_pct", "watchlist") if k in conf}, SYMBOLS)
    lignes = []
    for w in paper.get_cfg(c)["watchlist"]:
        nom = f'{w["symbol"]} {w["tf"]}'
        if paper.TF_SECONDS[w["tf"]] < MIN_TF:
            lignes.append(f"- {nom} : ignoré (unité trop courte pour un relevé toutes les 15 min)"); continue
        try:
            r = paper.step(c, w["symbol"], w["tf"], fetch_fn(w["symbol"], w["tf"]))
            lignes.append(f"- {nom} : {r}")
        except DataUnavailable as e:
            lignes.append(f"- {nom} : DATA UNAVAILABLE ({e})")
    c.commit()
    s = paper.snapshot(c)
    rows = [p / r for p, r in c.execute("SELECT pnl, risk FROM paper_pos WHERE status='closed' AND risk > 0")]
    n = len(rows); moy = sum(rows) / n if n else 0.0
    sd = math.sqrt(sum((x - moy) ** 2 for x in rows) / (n - 1)) if n > 1 else 0.0
    marge = 1.96 * sd / math.sqrt(n) if n > 1 else None
    verdict = (f"En cours ({n}/100 opérations)" if n < 100 else ("Prometteur" if marge is not None and moy > marge else "Non démontré"))
    stats = {"n": n, "total_R": sum(rows), "moyenne_R": moy if n else None, "marge_R": marge, "verdict": verdict}
    sortie = os.environ.get("DEMO_JSON") or os.path.join(os.path.dirname(DB) or ".", "etat.json")
    json.dump({"releve": datetime.now(timezone.utc).isoformat(), "statuts": lignes, "snapshot": s, "stats": stats},
              open(sortie, "w", encoding="utf-8"), ensure_ascii=False)
    taux = "—" if s["taux_reussite"] is None else f'{s["taux_reussite"]*100:.0f} %'
    md = [f"# Démo SMART TRADE AI (prix réels, argent fictif)",
          f"Dernier relevé : {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
          "", "**Moteur NON validé : simulation uniquement, aucun conseil financier.**", "",
          f'- Équité : {s["equity"]:.2f} (capital {s["config"]["capital"]:.0f})',
          f'- Résultat : {s["resultat"]:.2f} ({s["resultat_R"]:.2f} R)',
          f'- Opérations : {s["operations"]} · réussite : {taux}  (sous 30 opérations : aucune conclusion)',
          f'- Perte du jour : {s["perte_du_jour"]:.2f} / {s["limite_jour"]:.2f}' + (" : LIMITE ATTEINTE" if s["bloque"] else ""),
          "", "## Dernier relevé", *lignes, "", "## Positions ouvertes"]
    md += [f'- {p["symbol"]} {p["tf"]} {p["side"]} entrée {p["entry"]:.5f} SL {p["sl"]:.5f} TP {p["tp"]:.5f}' for p in s["ouvertes"]] or ["- aucune"]
    md += ["", "## Dernières opérations"]
    md += [f'- {p["closed_at"][:16]} {p["symbol"]} {p["side"]} {p["reason"]} : {p["pnl"]:.2f}' for p in s["fermees"]] or ["- aucune"]
    open(OUT, "w", encoding="utf-8").write("\n".join(md) + "\n")
    c.close()

if __name__ == "__main__":
    main()
