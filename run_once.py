"""Un relevé de la démo (pour GitHub Actions) : lit config.json, interroge les prix, met à jour etat/demo.db et resultats.md."""
import os, json, sqlite3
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
