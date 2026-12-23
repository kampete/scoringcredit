# =============================================================================
# CréditScore AI Cameroun - Générateur de dataset agents (réappro + ventes)
# =============================================================================
"""
Génère un fichier CSV, dans le format déjà accepté par
csv_stock_import.importer_csv_stock() (le même que le bouton "📥 Importer
CSV/Excel (ventes)" de Paramètres → Modèle IA), contenant pour N agents et W
semaines :
  - un mouvement 'reapprovisionnement' par semaine (montant reçu du/des
    fournisseur(s) en début de semaine) ;
  - un mouvement 'vente' par semaine (montant réellement vendu cette
    semaine-là).

C'est exactement la paire (montant reçu ↔ montant vendu, par semaine, sur
plusieurs mois) que demand_forecast.train_forecast_model() utilise pour
apprendre à prédire les ventes de la semaine suivante à partir du rythme de
vente récent ET du montant d'approvisionnement reçu (voir les features
'montant_dernier_reappro' / 'montant_reappro_30j').

⚠️ IMPORTANT : par défaut ce script génère des données SYNTHÉTIQUES
(vraisemblables mais inventées), utiles pour tester le pipeline complet
(import → entraînement → prédiction) de bout en bout avant de disposer de
l'historique réel sur 3 mois. Dès que vous avez de vraies données de vos
agents, remplacez `generer_agents_synthetiques()` par vos propres relevés,
ou construisez directement le CSV dans le même format à partir de vos
exports Mobile Money.

Usage (CLI) :
    python generer_dataset_provisionnement_agents.py --agents 10 --semaines 12 \
        --sortie data_reelle_fournie/dataset_provisionnement_exemple.csv

    python generer_dataset_provisionnement_agents.py --agents 1000 --semaines 12 \
        --sortie /tmp/gros_dataset.csv
"""
import argparse
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

COLONNES = ["username", "operateur", "type_mouvement", "montant",
            "date_mouvement", "reference", "notes", "numero_client_fictif"]
COLONNES_HEBDO = ["username", "operateur", "semaine_debut",
                   "montant_approvisionnement", "montant_ventes_realisees",
                   "zone", "notes"]

OPERATEURS = ["Orange Money", "MTN Mobile Money"]
ZONES = ["Maroua", "Garoua", "Ngaoundere", "Douala", "Yaounde", "Bafoussam"]


def generer_agents_synthetiques(nb_agents: int, seed: int) -> list:
    """Un profil par agent : capacité de vente latente + tendance propre,
    pour que le dataset contienne une vraie diversité de comportements
    (agents en croissance, stables, en déclin, certains souvent en rupture)."""
    rng = random.Random(seed)
    agents = []
    for i in range(1, nb_agents + 1):
        agents.append({
            "username": f"agent{i:04d}",
            "operateur": OPERATEURS[i % len(OPERATEURS)],
            "zone": ZONES[i % len(ZONES)],
            # rythme hebdo moyen de vente "naturel" (demande du marché de cet agent)
            "demande_base": rng.uniform(60_000, 400_000),
            # tendance : agent en croissance (>0), stable (~0) ou en déclin (<0)
            "tendance_hebdo": rng.uniform(-0.02, 0.04),
            # part de la demande que le fournisseur couvre en moyenne (certains
            # agents sont chroniquement sous-approvisionnés)
            "taux_couverture": rng.uniform(0.65, 1.05),
            "volatilite": rng.uniform(0.05, 0.25),
        })
    return agents


def generer_dataset(nb_agents: int = 10, nb_semaines: int = 12,
                     date_debut: datetime = None, seed: int = 42,
                     format: str = "detaille") -> list:
    """Retourne la liste des lignes (dict), prêtes à écrire en CSV, pour
    chaque agent et chaque semaine.

    `format="detaille"` (par défaut) : deux lignes par semaine (un
    mouvement 'reapprovisionnement' + un mouvement 'vente'), colonnes
    COLONNES — c'est le format accepté par
    csv_stock_import.importer_csv_stock().

    `format="hebdo"` : UNE seule ligne par semaine, avec le montant reçu ET
    le montant vendu dans deux colonnes séparées, colonnes COLONNES_HEBDO —
    plus simple à lire/remplir à la main, accepté par
    csv_stock_import.importer_csv_hebdomadaire() (et détecté automatiquement
    par importer_csv_stock_auto())."""
    date_debut = date_debut or (datetime.now() - timedelta(weeks=nb_semaines))
    rng = random.Random(seed)
    agents = generer_agents_synthetiques(nb_agents, seed)
    lignes = []

    for agent in agents:
        demande = agent["demande_base"]
        for s in range(nb_semaines):
            date_lundi = date_debut + timedelta(weeks=s)
            date_vendredi = date_lundi + timedelta(days=4)

            # la demande sous-jacente évolue semaine après semaine (tendance + bruit)
            demande *= (1 + agent["tendance_hebdo"] + rng.gauss(0, agent["volatilite"] / 3))
            demande = max(demande, 10_000)

            # le fournisseur approvisionne en fonction de son taux de couverture habituel,
            # avec un peu de bruit (il ne connaît pas la demande exacte à l'avance)
            montant_reappro = round(demande * agent["taux_couverture"] * rng.uniform(0.85, 1.15), -2)
            montant_reappro = max(montant_reappro, 5_000)

            # les ventes réelles ne peuvent pas dépasser ce qui a été reçu +
            # un éventuel reliquat implicite ; en dessous du reçu si la demande
            # réelle de la semaine était plus faible que prévu
            ventes_potentielles = demande * rng.uniform(1 - agent["volatilite"], 1 + agent["volatilite"])
            montant_vente = round(min(ventes_potentielles, montant_reappro * rng.uniform(0.92, 1.0)), -2)
            montant_vente = max(montant_vente, 0)

            if format == "hebdo":
                lignes.append({
                    "username": agent["username"], "operateur": agent["operateur"],
                    "semaine_debut": date_lundi.strftime("%Y-%m-%d"),
                    "montant_approvisionnement": montant_reappro,
                    "montant_ventes_realisees": montant_vente,
                    "zone": agent["zone"], "notes": f"Semaine {s+1}",
                })
                continue

            lignes.append({
                "username": agent["username"], "operateur": agent["operateur"],
                "type_mouvement": "reapprovisionnement", "montant": montant_reappro,
                "date_mouvement": date_lundi.strftime("%Y-%m-%d"),
                "reference": f"REAPPRO-S{s+1}", "notes": f"Semaine {s+1} - {agent['zone']}",
                "numero_client_fictif": "",
            })
            lignes.append({
                "username": agent["username"], "operateur": agent["operateur"],
                "type_mouvement": "vente", "montant": montant_vente,
                "date_mouvement": date_vendredi.strftime("%Y-%m-%d"),
                "reference": f"VENTES-S{s+1}", "notes": f"Cumul ventes semaine {s+1} - {agent['zone']}",
                "numero_client_fictif": "",
            })
    return lignes


def ecrire_csv(lignes: list, chemin, format: str = "detaille") -> Path:
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    colonnes = COLONNES_HEBDO if format == "hebdo" else COLONNES
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=colonnes, delimiter=";")
        writer.writeheader()
        for ligne in lignes:
            writer.writerow(ligne)
    return chemin


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agents", type=int, default=10, help="Nombre d'agents (défaut : 10)")
    parser.add_argument("--semaines", type=int, default=12, help="Nombre de semaines / 3 mois = 12 (défaut : 12)")
    parser.add_argument("--sortie", type=str, default="dataset_provisionnement_exemple.csv")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--format", choices=["detaille", "hebdo"], default="detaille",
                         help="'detaille' : 2 lignes/semaine (mouvements). "
                              "'hebdo' : 1 ligne/semaine avec les 2 montants en colonnes séparées.")
    args = parser.parse_args()

    lignes = generer_dataset(nb_agents=args.agents, nb_semaines=args.semaines, seed=args.seed, format=args.format)
    chemin = ecrire_csv(lignes, args.sortie, format=args.format)
    if args.format == "hebdo":
        print(f"✅ {len(lignes)} lignes générées (format hebdomadaire) pour {args.agents} agents "
              f"sur {args.semaines} semaines.")
    else:
        nb_reappro = sum(1 for l in lignes if l["type_mouvement"] == "reapprovisionnement")
        nb_ventes = sum(1 for l in lignes if l["type_mouvement"] == "vente")
        print(f"✅ {len(lignes)} lignes générées ({nb_reappro} réapprovisionnements + {nb_ventes} ventes) "
              f"pour {args.agents} agents sur {args.semaines} semaines.")
    print(f"   Fichier : {chemin}")
    print(f"   ~{args.agents * (args.semaines - 1)} échantillons d'entraînement attendus "
          f"(1 par semaine et par agent, sauf la dernière qui sert d'horizon).")


if __name__ == "__main__":
    main()
