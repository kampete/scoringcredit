# =============================================================================
# CréditScore AI Cameroun - Import des données réelles terrain (agents_a_creer,
# ventes par agent, demande non servie) + entraînement du modèle de prévision
# =============================================================================
"""
Usage :
    python importer_donnees_reelles.py /chemin/vers/dossier_csv [--admin-id 1]

Le dossier attendu contient (format fourni par le superviseur terrain) :
    agents_a_creer.csv          -> création des agents (1 ligne = 1 agent)
    compat_agent_XX_*.csv       -> ventes par agent (ou un seul fichier
                                    agrégé toutes_ventes_compatible.csv)
    demande_non_servie.csv      -> demande client servie/partielle/non servie

Idempotent : relancer le script sur les mêmes fichiers ne duplique pas les
agents (créer_ou_maj_agent_stock met à jour l'agent existant) ; les ventes
et demandes déjà importées seront réinjectées si le script est relancé sur
le même dossier (pas de déduplication ligne à ligne pour l'instant — à
lancer une seule fois par lot de données, ou sur une base fraîche).
"""
import argparse
import csv
import sys
from pathlib import Path

import database as db
import stock_database as sdb
import csv_stock_import as csvimp
from demand_forecast import train_forecast_model
from config import STOCK_ML_MIN_SAMPLES

# Villes connues de la zone de déploiement (Extrême-Nord / Adamaoua Cameroun)
# utilisées pour extraire une "ville" exploitable à partir du libellé de zone
# libre fourni par le terrain (ex. "Nord_Lagdo_CV" -> "Lagdo").
VILLES_CONNUES = ["MAROUA", "GAROUA", "NGAOUNDERE", "LAGDO", "GUIDER",
                   "MOKOLO", "KOUSSERI", "BIGUIRO", "DOUGOUI"]


def _deviner_ville(zone: str) -> str:
    zone_maj = (zone or "").upper()
    for ville in VILLES_CONNUES:
        if ville in zone_maj:
            return ville.title()
    return zone or "Non renseignée"


def importer_agents(chemin_csv: Path, admin_id: int) -> dict:
    """Crée (ou met à jour) le compte agent + le cycle de stock initial pour
    chaque ligne de agents_a_creer.csv. Mot de passe temporaire généré,
    à faire changer par l'agent à sa première connexion."""
    crees, maj, erreurs = [], [], []
    utilisateurs_existants = {u["username"]: u["id"] for u in db.get_all_users()}

    with open(chemin_csv, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=";")
        for i, ligne in enumerate(reader, start=2):
            try:
                username = ligne["username"].strip()
                full_name = (ligne.get("full_name") or username).strip()
                operateur = ligne["operateur"].strip()
                numero_commercial = (ligne.get("numero_commercial") or "").strip() or None
                zone = (ligne.get("zone") or "").strip()
                stock_initial = float((ligne.get("stock_initial_semaine") or "0").replace(",", "."))

                if username in utilisateurs_existants:
                    user_id = utilisateurs_existants[username]
                else:
                    user_id = db.creer_compte_agent(
                        username=username, password="ChangerMotDePasse123",
                        full_name=full_name, created_by=admin_id,
                    )
                    utilisateurs_existants[username] = user_id
                    crees.append(username)

                agent_stock_id = sdb.creer_ou_maj_agent_stock(
                    user_id=user_id, operateur=operateur,
                    ville=_deviner_ville(zone), quartier=zone,
                    stock_initial=stock_initial, cycle_jours=7,
                    numero_commercial=numero_commercial,
                )
                maj.append((username, agent_stock_id))
            except Exception as e:
                erreurs.append({"ligne": i, "erreur": str(e)})

    return {"agents_crees": crees, "agents_maj": maj, "erreurs": erreurs}


def importer_ventes(dossier: Path) -> dict:
    """Importe soit toutes_ventes_compatible.csv (fichier agrégé, prioritaire
    s'il existe), soit chaque compat_agent_*.csv individuellement."""
    fichier_agrege = dossier / "toutes_ventes_compatible.csv"
    if fichier_agrege.exists():
        fichiers = [fichier_agrege]
    else:
        fichiers = sorted(dossier.glob("compat_agent_*.csv"))

    total = {"lignes_traitees": 0, "lignes_importees": 0, "erreurs": []}
    for fic in fichiers:
        r = csvimp.importer_csv_stock(fic)
        total["lignes_traitees"] += r["lignes_traitees"]
        total["lignes_importees"] += r["lignes_importees"]
        total["erreurs"].extend(r["erreurs"])
        print(f"  {fic.name} : {r['lignes_importees']}/{r['lignes_traitees']} lignes importées"
              f"{' (voir erreurs)' if r['erreurs'] else ''}")
    return total


def importer_demande_non_servie(dossier: Path) -> dict:
    fichier = dossier / "demande_non_servie.csv"
    if not fichier.exists():
        print("  (demande_non_servie.csv absent — étape ignorée)")
        return {"lignes_traitees": 0, "lignes_importees": 0, "erreurs": []}
    r = csvimp.importer_csv_demande_non_servie(fichier)
    print(f"  {fichier.name} : {r['lignes_importees']}/{r['lignes_traitees']} lignes importées")
    return r


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dossier", type=Path, help="Dossier contenant les CSV fournis par le terrain")
    parser.add_argument("--admin-id", type=int, default=1,
                         help="user_id de l'administrateur créateur des comptes agents (défaut : 1)")
    args = parser.parse_args()

    if not args.dossier.exists():
        print(f"Dossier introuvable : {args.dossier}")
        sys.exit(1)

    db.init_database()
    sdb.init_stock_tables()

    print("1/4 — Création des agents commerciaux (agents_a_creer.csv)...")
    fichier_agents = args.dossier / "agents_a_creer.csv"
    if fichier_agents.exists():
        res_agents = importer_agents(fichier_agents, admin_id=args.admin_id)
        print(f"  {len(res_agents['agents_crees'])} agent(s) créé(s), "
              f"{len(res_agents['agents_maj'])} cycle(s) de stock initialisé(s)/mis à jour, "
              f"{len(res_agents['erreurs'])} erreur(s).")
        for e in res_agents["erreurs"]:
            print(f"    ligne {e['ligne']} : {e['erreur']}")
    else:
        print("  agents_a_creer.csv absent — étape ignorée (les agents doivent déjà exister).")

    print("\n2/4 — Import des ventes...")
    res_ventes = importer_ventes(args.dossier)
    print(f"  Total : {res_ventes['lignes_importees']}/{res_ventes['lignes_traitees']} lignes importées, "
          f"{len(res_ventes['erreurs'])} erreur(s).")

    print("\n3/4 — Import de la demande non servie...")
    importer_demande_non_servie(args.dossier)

    print(f"\n4/4 — Entraînement du modèle de prévision (minimum {STOCK_ML_MIN_SAMPLES} échantillons)...")
    metadata = train_forecast_model()
    if metadata:
        print(f"  ✅ Modèle entraîné sur {metadata['n_samples']} échantillons, "
              f"MAE={metadata['mae_fcfa']} FCFA.")
    else:
        print("  ⚠️  Pas encore assez de données pour entraîner le modèle ML — "
              "le système continue sur les règles métier seules.")

    print("\nTerminé. Voir l'onglet « 💰 Financement (vue fournisseur) » du module "
          "Stock & Redistribution pour les recommandations par agent.")


if __name__ == "__main__":
    main()
