# =============================================================================
# CréditScore AI Cameroun - Recommandation de Financement des Agents Commerciaux
# =============================================================================
"""
Objectif produit : donner au FOURNISSEUR (Orange/MTN, ou toute structure qui
fournit le float aux agents commerciaux revendeurs de crédit) une vue claire,
agent par agent, de la quantité d'argent à fournir au prochain cycle — ni
surplus (argent immobilisé, non vendu), ni déficit (agent en rupture qui
perd des ventes et frustre ses clients).

Ce module NE remplace PAS demand_forecast.py / redistribution_engine.py, il
les COMBINE avec un second signal que ceux-ci n'utilisaient pas encore :

  1. `demand_forecast.predict_epuisement()` — modèle hybride règles + ML
     (GradientBoostingRegressor quantile) entraîné sur l'historique RÉEL de
     ventes de chaque agent. Donne une médiane et un scénario pessimiste
     (P90) du volume de vente attendu avant le prochain réapprovisionnement.

  2. Le taux de satisfaction de la demande (`stock_database
     .get_taux_satisfaction_agent`), calculé à partir du journal des
     demandes clients non servies/partiellement servies faute de stock
     (table `demandes_non_servies`, alimentée par
     `csv_stock_import.importer_csv_demande_non_servie`).

Pourquoi combiner les deux plutôt que se fier au seul historique de ventes :
un agent chroniquement en rupture VEND MOINS que sa vraie demande — pas
parce que ses clients disparaissent, mais parce qu'il n'a plus de crédit à
leur revendre. Un modèle entraîné uniquement sur `stock_mouvements`
(les ventes déjà réalisées) reproduit et amplifie donc le sous-financement
de ces agents-là : c'est un biais de demande censurée. Le taux de
satisfaction permet de corriger la prévision de ventes à la hausse pour ces
agents précisément, avant que le fournisseur ne décide du montant à
réinjecter.

Sortie : un score composite `montant_recommande_financement`, décomposable
et explicable (chaque composante est visible), plutôt qu'un chiffre boîte
noire — dans le même esprit que ml_engine.py / redistribution_engine.py.
"""
import logging
from datetime import datetime

from database import get_connection
import stock_database as sdb
import demand_forecast as forecast

logger = logging.getLogger(__name__)

# Marge de sécurité additionnelle appliquée au scénario pessimiste (P90),
# pour absorber un pic de demande imprévu (jour de paie, événement local...)
MARGE_SECURITE_PCT = 0.10

# En-dessous de ce taux de satisfaction sur la fenêtre récente, on considère
# que l'historique de ventes de l'agent est significativement censuré par le
# manque de stock, et on corrige la prévision à la hausse en conséquence.
SEUIL_TAUX_SATISFACTION_TENDU = 0.85

# Fenêtre d'observation du taux de satisfaction (jours)
FENETRE_TAUX_SATISFACTION_JOURS = 30

# Statut de financement : bornes utilisées pour classer chaque agent dans la
# vue fournisseur (utile pour trier/filtrer sans recalculer côté UI).
# écart = (stock_actuel - montant_recommande) / montant_recommande
#   écart > 0  -> le stock actuel dépasse déjà le besoin recommandé (surplus)
#   écart < 0  -> le stock actuel est en dessous du besoin recommandé (déficit)
SEUIL_ECART_SURPLUS_PCT = 0.20    # stock actuel dépasse le besoin de >20%
SEUIL_ECART_DEFICIT_PCT = -0.10   # stock actuel est en dessous du besoin de >10%


def _facteur_correction_demande_censuree(taux_satisfaction: float) -> float:
    """Convertit un taux de satisfaction en facteur multiplicatif appliqué à
    la prévision de ventes. Ex. taux=0.70 (30% de la demande perdue faute de
    stock) -> facteur ~1.43 : on estime que la vraie demande est ~1/taux
    fois le volume effectivement vendu. Plafonné pour rester raisonnable
    même avec très peu de données (agent tout juste en rupture totale)."""
    taux = max(0.30, min(1.0, taux_satisfaction))  # évite une division extrême
    return round(1.0 / taux, 3)


def _identite_agent(agent_stock_id: int) -> dict:
    """sdb.get_agent_stock() ne joint pas la table users (contrairement à
    sdb.get_tous_agents_stock()) : on récupère ici nom/username pour
    l'affichage de la vue fournisseur."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT u.full_name, u.username FROM agents_stock a
            JOIN users u ON u.id = a.user_id WHERE a.id = ?
        """, (agent_stock_id,))
        row = c.fetchone()
        return dict(row) if row else {"full_name": None, "username": None}
    finally:
        conn.close()


def recommander_financement_agent(agent_stock_id: int) -> dict:
    """
    Combine la prévision hybride règles+ML et le signal de demande non
    servie pour produire une recommandation de financement explicable pour
    un agent donné.

    Retour (extrait) :
        {
          "agent_stock_id", "ventes_prevues_mediane", "ventes_prevues_pessimiste",
          "taux_satisfaction_30j", "facteur_correction_demande_censuree",
          "demande_reelle_estimee", "montant_recommande_financement",
          "stock_actuel", "montant_a_injecter", "statut_financement",
          "source_prevision", "explication"
        }
    """
    agent = sdb.get_agent_stock(agent_stock_id)
    if not agent:
        return {"agent_stock_id": agent_stock_id, "erreur": "Agent introuvable"}

    prevision = forecast.predict_epuisement(agent_stock_id)
    if "erreur" in prevision:
        return {"agent_stock_id": agent_stock_id, "erreur": prevision["erreur"]}

    satisfaction = sdb.get_taux_satisfaction_agent(
        agent_stock_id, depuis_jours=FENETRE_TAUX_SATISFACTION_JOURS
    )
    taux = satisfaction["taux_satisfaction"]
    a_signal_tension = satisfaction["nb_demandes"] >= 5  # assez d'observations pour se fier au taux

    if a_signal_tension and taux < SEUIL_TAUX_SATISFACTION_TENDU:
        facteur = _facteur_correction_demande_censuree(taux)
    else:
        facteur = 1.0

    ventes_pessimiste = prevision["ventes_prevues_pessimiste"]
    demande_reelle_estimee = round(ventes_pessimiste * facteur)

    montant_recommande = round(demande_reelle_estimee * (1 + MARGE_SECURITE_PCT))
    stock_actuel = agent["stock_actuel"]
    montant_a_injecter = max(0, montant_recommande - stock_actuel)

    ecart_pct = ((stock_actuel - montant_recommande) / montant_recommande
                 if montant_recommande > 0 else 0.0)
    if ecart_pct >= SEUIL_ECART_SURPLUS_PCT:
        statut = "surplus"
    elif ecart_pct <= SEUIL_ECART_DEFICIT_PCT:
        statut = "deficit"
    else:
        statut = "equilibre"

    explication = (
        f"Ventes attendues (scénario prudent P90) : {ventes_pessimiste:,.0f} FCFA. "
    ).replace(",", " ")
    if facteur > 1.0:
        explication += (
            f"Correction +{round((facteur - 1) * 100)}% appliquée car cet agent n'a servi que "
            f"{round(taux * 100)}% de la demande client sur les {FENETRE_TAUX_SATISFACTION_JOURS} "
            f"derniers jours (demande réelle probablement plus élevée que les ventes observées). "
        )
    else:
        explication += "Aucun signal de demande insatisfaite significatif sur la période. "
    explication += f"Marge de sécurité de {round(MARGE_SECURITE_PCT * 100)}% ajoutée."

    identite = _identite_agent(agent_stock_id)

    return {
        "agent_stock_id": agent_stock_id,
        "agent_nom": identite.get("full_name") or identite.get("username") or f"Agent #{agent_stock_id}",
        "operateur": agent.get("operateur"),
        "ville": agent.get("ville"),
        "ventes_prevues_mediane": prevision["ventes_prevues_mediane"],
        "ventes_prevues_pessimiste": ventes_pessimiste,
        "taux_satisfaction_30j": taux,
        "nb_demandes_observees": satisfaction["nb_demandes"],
        "facteur_correction_demande_censuree": facteur,
        "demande_reelle_estimee": demande_reelle_estimee,
        "montant_recommande_financement": montant_recommande,
        "stock_actuel": stock_actuel,
        "montant_a_injecter": round(montant_a_injecter),
        "statut_financement": statut,  # 'deficit' | 'equilibre' | 'surplus'
        "source_prevision": prevision["source"],  # 'regles' ou 'hybride (règles + ML)'
        "explication": explication,
        "calcule_le": datetime.now().isoformat(timespec="seconds"),
    }


def recommandations_financement_tous_agents(operateur: str = None) -> list:
    """Vue fournisseur complète : une ligne de recommandation par agent
    actif, triée par montant à injecter décroissant (les besoins les plus
    urgents en premier). `operateur` permet de filtrer Orange/MTN
    séparément (cf. agents_commerciaux.get_agents_par_operateur)."""
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    if operateur:
        agents = [a for a in agents if a["operateur"] == operateur]

    resultats = []
    for a in agents:
        r = recommander_financement_agent(a["id"])
        if "erreur" not in r:
            resultats.append(r)
        else:
            logger.warning(f"Recommandation impossible pour l'agent {a['id']} : {r['erreur']}")

    return sorted(resultats, key=lambda r: r["montant_a_injecter"], reverse=True)


def synthese_besoin_financement(operateur: str = None) -> dict:
    """Total à injecter pour le prochain cycle, tous agents confondus (ou
    pour un opérateur) — le chiffre que le fournisseur négocie en interne
    avant de débloquer l'enveloppe de réapprovisionnement."""
    recos = recommandations_financement_tous_agents(operateur=operateur)
    return {
        "operateur": operateur or "Tous",
        "nb_agents": len(recos),
        "nb_agents_deficit": sum(1 for r in recos if r["statut_financement"] == "deficit"),
        "nb_agents_surplus": sum(1 for r in recos if r["statut_financement"] == "surplus"),
        "nb_agents_equilibre": sum(1 for r in recos if r["statut_financement"] == "equilibre"),
        "total_a_injecter": round(sum(r["montant_a_injecter"] for r in recos)),
        "total_stock_actuel": round(sum(r["stock_actuel"] for r in recos)),
        "total_recommande": round(sum(r["montant_recommande_financement"] for r in recos)),
    }
