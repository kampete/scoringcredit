# =============================================================================
# CréditScore AI Cameroun - Moteur de Redistribution du Stock entre Agents
# =============================================================================
"""
Cœur de la nouvelle philosophie du projet : au lieu d'une allocation
statique du stock par l'opérateur (une fois, point), ce module propose des
transferts dynamiques entre agents en surplus et agents en risque de
rupture, avant que le client final ne soit impacté.

MVP : les propositions sont générées automatiquement mais VALIDÉES PAR UN
HUMAIN (admin/superviseur) avant exécution — cf. statut 'proposee' puis
sdb.valider_et_executer_redistribution(). On n'automatise l'exécution
complète qu'après avoir observé le comportement du matching sur des
données réelles.
"""
import logging
from datetime import datetime

import stock_database as sdb
import demand_forecast as forecast

logger = logging.getLogger(__name__)

SEUIL_RISQUE_DEFICIT = 0.6     # agent considéré "en danger de rupture"
SEUIL_SURPLUS_PCT = 0.60       # agent considéré "en surplus" si stock restant > 60% ET risque faible
SEUIL_RISQUE_SURPLUS_MAX = 0.25


# ─── Score de priorité (fiabilité + urgence) ─────────────────────────────────

def calculer_score_priorite(agent_stock_id: int, risque_rupture: float) -> float:
    """
    Score 0-100 utilisé pour trier les agents en déficit entre eux quand le
    stock disponible en surplus ne suffit pas à tous les satisfaire.
    Règles explicables (même logique que le scoring crédit) plutôt qu'un
    modèle boîte noire, car cette décision doit pouvoir être justifiée à
    l'agent et à l'opérateur.
    """
    mouvements = sdb.get_mouvements_agent(agent_stock_id, depuis_jours=90)
    ventes = [m for m in mouvements if m["type_mouvement"] == "vente"]

    # Ancienneté d'activité observée dans le système (proxy simple pour le MVP,
    # à remplacer par l'ancienneté Mobile Money réelle une fois l'API dispo)
    pts_activite = min(40, len(ventes))  # jusqu'à 40 pts si >=40 ventes sur 90j

    # Urgence : plus le risque de rupture est élevé, plus la priorité est haute
    pts_urgence = risque_rupture * 40

    # Régularité : agent qui vend souvent plutôt que par à-coups = plus fiable
    pts_regularite = 20 if len(ventes) >= 15 else (10 if len(ventes) >= 5 else 0)

    return round(pts_activite + pts_urgence + pts_regularite, 1)


# ─── Identification des candidats ────────────────────────────────────────────

def identifier_agents_en_deficit() -> list:
    en_risque = forecast.get_agents_a_risque(seuil_risque=SEUIL_RISQUE_DEFICIT)
    for r in en_risque:
        r["score_priorite"] = calculer_score_priorite(r["agent_stock_id"], r["risque_rupture"])
    return sorted(en_risque, key=lambda r: r["score_priorite"], reverse=True)


def identifier_agents_en_surplus() -> list:
    """Agent en surplus = stock restant élevé ET faible risque de rupture
    prévu, donc du volume qu'il ne consommera probablement pas avant son
    propre réapprovisionnement."""
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    surplus = []
    for a in agents:
        pred = forecast.predict_epuisement(a["id"])
        pct_restant = (a["stock_actuel"] / a["stock_initial_cycle"]) if a["stock_initial_cycle"] else 0
        if pct_restant >= SEUIL_SURPLUS_PCT and pred.get("risque_rupture", 1) <= SEUIL_RISQUE_SURPLUS_MAX:
            # on ne propose de céder que l'excédent au-delà d'une marge de sécurité de 30%
            montant_cessible = max(0, a["stock_actuel"] - 0.30 * a["stock_initial_cycle"])
            if montant_cessible > 0:
                surplus.append({**a, "montant_cessible": montant_cessible, "risque_rupture": pred.get("risque_rupture", 0)})
    return sorted(surplus, key=lambda a: a["montant_cessible"], reverse=True)


# ─── Matching ─────────────────────────────────────────────────────────────────

def _meme_zone(agent_a: dict, agent_b: dict) -> bool:
    """MVP : proximité approximée par ville/quartier déclarés (pas de
    géolocalisation précise tant que l'app reste desktop/CSV). À affiner
    avec des coordonnées GPS lors du passage à l'app mobile agent."""
    return (agent_a.get("ville") == agent_b.get("ville") and
            agent_a.get("operateur") == agent_b.get("operateur"))


def proposer_redistributions() -> list:
    """
    Algorithme glouton (greedy matching) : traite les agents en déficit par
    ordre de priorité décroissante, et pour chacun cherche le meilleur agent
    en surplus dans la même zone/opérateur avec le plus de marge cessible.
    Simple et explicable — suffisant pour valider l'approche avant d'investir
    dans un algorithme d'optimisation globale (ex. programmation linéaire)
    une fois le volume d'agents plus important.
    """
    deficits = identifier_agents_en_deficit()
    surplus = identifier_agents_en_surplus()
    propositions = []

    for d in deficits:
        agent_deficit = d["agent"]
        candidats = [s for s in surplus if _meme_zone(agent_deficit, s) and s["montant_cessible"] > 0]
        if not candidats:
            continue
        candidats.sort(key=lambda s: s["montant_cessible"], reverse=True)
        meilleur = candidats[0]

        besoin = max(0, d["ventes_prevues_pessimiste"] - agent_deficit["stock_actuel"])
        montant_transfert = min(besoin, meilleur["montant_cessible"])
        if montant_transfert <= 0:
            continue

        redistribution_id = sdb.creer_redistribution(
            agent_source_id=meilleur["id"],
            agent_destination_id=agent_deficit["id"],
            montant_propose=round(montant_transfert),
            score_priorite=d["score_priorite"],
            motif=f"Risque de rupture {round(d['risque_rupture']*100)}% avant réapprovisionnement "
                  f"du {agent_deficit['date_prochain_reappro'][:10]}",
        )
        propositions.append({
            "redistribution_id": redistribution_id,
            "de": meilleur["full_name"],
            "vers": agent_deficit["full_name"],
            "montant": round(montant_transfert),
            "zone": agent_deficit.get("ville"),
        })

        # on décrémente le surplus disponible du candidat pour ne pas le
        # proposer plusieurs fois au-delà de sa marge cessible réelle
        meilleur["montant_cessible"] -= montant_transfert

    logger.info(f"{len(propositions)} proposition(s) de redistribution générée(s) "
                f"({len(deficits)} agent(s) en déficit, {len(surplus)} en surplus identifié(s)).")
    return propositions
