# =============================================================================
# CréditScore AI Cameroun - Agents Commerciaux & Clients Fictifs
# =============================================================================
"""
Ce module remplace, côté "point de vente", la logique historique de
`clients` (clients d'un établissement de microcrédit demandant un prêt
individuel) par la vraie logique métier du projet : des **agents
commerciaux revendeurs de crédit électronique**, rattachés chacun à un
seul opérateur (Orange ou MTN — cf. colonne `operateur` de `agents_stock`,
qui scinde nativement les deux populations), identifiés par leur **numéro
commercial**, et dont l'activité se matérialise par des **ventes à des
clients**. Comme l'accès aux vraies bases clients Orange/MTN n'est pas
disponible (accord API opérateur non négocié, cf. discussion produit),
chaque vente génère ou réutilise un **numéro de client fictif** plausible
(bon préfixe MTN/Orange camerounais), ce qui permet de simuler et de
tester toute la chaîne (vente → stock → prévision → redistribution) sans
dépendre de données réelles.

Ne modifie aucune table existante : s'appuie sur les colonnes ajoutées par
migration additive dans stock_database.py (agents_stock.numero_commercial,
stock_mouvements.numero_client_fictif).

Utilisation typique :

    import agents_commerciaux as ac

    # Vente au comptoir, client fictif généré automatiquement :
    resultat = ac.enregistrer_vente_agent(agent_stock_id, montant=5000)

    # Vue fournisseur : qui a besoin d'être réapprovisionné, avec le détail
    # de son rythme de vente journalier / hebdomadaire / mensuel :
    ac.resume_ventes_agent(agent_stock_id)
"""
import logging
import random
import sqlite3
from datetime import datetime, timedelta

from database import get_connection
import stock_database as sdb
from data_generator import generate_phone  # préfixes MTN/Orange déjà corrects

logger = logging.getLogger(__name__)

# Probabilité qu'une vente soit attribuée à un client fictif déjà connu de cet
# agent plutôt qu'à un nouveau numéro généré — pour simuler des clients
# récurrents plutôt qu'un client différent à chaque transaction.
PROBA_CLIENT_RECURRENT = 0.55

OPERATEUR_LABEL_GENERATION = {
    # sdb.agents_stock.operateur stocke le libellé complet (cf. config.OPERATORS) ;
    # generate_phone() ne regarde que si "MTN" ou "Orange" apparaît dedans.
}


# ─── Génération de numéros de clients fictifs ────────────────────────────────

def generer_numero_client_fictif(operateur: str) -> str:
    """Numéro plausible (bon préfixe opérateur camerounais), pour simuler la
    clientèle d'un agent tant que l'intégration API Orange/MTN n'est pas en
    place. Ce n'est PAS un vrai numéro : usage interne de simulation/MVP
    uniquement, jamais à présenter comme une donnée client réelle."""
    return generate_phone(operateur)


def _tirer_client_fictif(agent_stock_id: int, operateur: str) -> str:
    """Réutilise un client déjà servi par cet agent avec une probabilité
    PROBA_CLIENT_RECURRENT (clientèle récurrente réaliste), sinon en génère
    un nouveau."""
    if random.random() < PROBA_CLIENT_RECURRENT:
        existants = get_clients_fictifs_agent(agent_stock_id, limite=50)
        if existants:
            return random.choice(existants)["numero_client_fictif"]
    return generer_numero_client_fictif(operateur)


# ─── Agents commerciaux : identification & répartition Orange / MTN ─────────

def definir_numero_commercial(agent_stock_id: int, numero_commercial: str):
    """Numéro commercial de l'agent (celui qu'il communique à ses clients)."""
    sdb.definir_numero_commercial(agent_stock_id, numero_commercial)


def get_agents_par_operateur() -> dict:
    """Retourne les agents actifs répartis en deux groupes distincts,
    exactement comme demandé : une partie agents Orange, une partie agents
    MTN. Clé = libellé opérateur tel que stocké (cf. config.OPERATORS[:2])."""
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    groupes: dict = {}
    for a in agents:
        groupes.setdefault(a["operateur"], []).append(a)
    return groupes


def get_agent_par_numero_commercial(numero_commercial: str) -> dict | None:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT a.*, u.full_name, u.username FROM agents_stock a
            JOIN users u ON u.id = a.user_id
            WHERE a.numero_commercial = ?
        """, (numero_commercial,))
        row = c.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ─── Ventes & clients fictifs ────────────────────────────────────────────────

def enregistrer_vente_agent(agent_stock_id: int, montant: float, date_vente: str = None,
                             numero_client_fictif: str = None, reference: str = None,
                             source: str = "manuel") -> dict:
    """Enregistre une vente de crédit par un agent commercial à un client.
    Si numero_client_fictif n'est pas fourni, en tire un automatiquement
    (client récurrent ou nouveau, cf. _tirer_client_fictif). C'est la
    fonction qui matérialise "pour chaque agent commercial, on génère des
    numéros fictifs des clients à qui il a vendu du crédit"."""
    agent = sdb.get_agent_stock(agent_stock_id)
    if not agent:
        raise ValueError(f"agent_stock_id {agent_stock_id} introuvable")

    if not numero_client_fictif:
        numero_client_fictif = _tirer_client_fictif(agent_stock_id, agent["operateur"])

    resultat = sdb.enregistrer_vente(
        agent_stock_id, montant, date_vente=date_vente, source=source,
        reference=reference, numero_client_fictif=numero_client_fictif,
    )
    resultat["operateur"] = agent["operateur"]
    resultat["numero_commercial_agent"] = agent.get("numero_commercial")
    return resultat


def get_clients_fictifs_agent(agent_stock_id: int, limite: int = 200) -> list:
    """Liste agrégée des clients fictifs servis par un agent : nombre
    d'achats, montant total, première et dernière vente. Remplace, pour ce
    projet, la table `clients` individuelle par la clientèle réelle de
    l'agent commercial."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT numero_client_fictif,
                   COUNT(*) AS nb_achats,
                   SUM(montant) AS total_achats,
                   MIN(date_mouvement) AS premiere_vente,
                   MAX(date_mouvement) AS derniere_vente
            FROM stock_mouvements
            WHERE agent_stock_id = ? AND type_mouvement = 'vente'
                  AND numero_client_fictif IS NOT NULL
            GROUP BY numero_client_fictif
            ORDER BY total_achats DESC
            LIMIT ?
        """, (agent_stock_id, limite))
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


def get_nb_clients_distincts(agent_stock_id: int) -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT COUNT(DISTINCT numero_client_fictif) AS n FROM stock_mouvements
            WHERE agent_stock_id=? AND type_mouvement='vente' AND numero_client_fictif IS NOT NULL
        """, (agent_stock_id,))
        return c.fetchone()["n"] or 0
    finally:
        conn.close()


# ─── Agrégation des ventes : jour / semaine / mois ───────────────────────────
# C'est la donnée que le fournisseur (Orange/MTN) doit voir pour décider
# combien réapprovisionner chaque point de vente au prochain cycle.

_FORMATS_SQLITE = {
    "jour": "%Y-%m-%d",
    "semaine": "%Y-W%W",
    "mois": "%Y-%m",
}


def ventes_par_periode(agent_stock_id: int, granularite: str = "jour", depuis_jours: int = 90) -> list:
    """Retourne les ventes d'un agent agrégées par jour, semaine ou mois,
    sur la fenêtre demandée. Sert à la fois au dashboard fournisseur et à la
    validation visuelle du rythme de vente avant réapprovisionnement."""
    if granularite not in _FORMATS_SQLITE:
        raise ValueError("granularite doit être 'jour', 'semaine' ou 'mois'")
    fmt = _FORMATS_SQLITE[granularite]
    seuil = (datetime.now() - timedelta(days=depuis_jours)).isoformat()
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute(f"""
            SELECT strftime('{fmt}', date_mouvement) AS periode,
                   COUNT(*) AS nb_ventes,
                   SUM(montant) AS total_vendu,
                   COUNT(DISTINCT numero_client_fictif) AS nb_clients
            FROM stock_mouvements
            WHERE agent_stock_id=? AND type_mouvement='vente' AND date_mouvement >= ?
            GROUP BY periode
            ORDER BY periode ASC
        """, (agent_stock_id, seuil))
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


def resume_ventes_agent(agent_stock_id: int) -> dict:
    """Synthèse rapide : total vendu aujourd'hui / cette semaine / ce mois,
    et nombre de clients distincts — vue directement exploitable pour la
    décision de réapprovisionnement du fournisseur."""
    jours = ventes_par_periode(agent_stock_id, "jour", depuis_jours=1)
    semaine = ventes_par_periode(agent_stock_id, "semaine", depuis_jours=7)
    mois = ventes_par_periode(agent_stock_id, "mois", depuis_jours=31)
    return {
        "agent_stock_id": agent_stock_id,
        "vendu_aujourdhui": sum(p["total_vendu"] for p in jours),
        "vendu_7_derniers_jours": sum(p["total_vendu"] for p in semaine),
        "vendu_31_derniers_jours": sum(p["total_vendu"] for p in mois),
        "nb_clients_distincts": get_nb_clients_distincts(agent_stock_id),
    }


# ─── Données de démonstration ────────────────────────────────────────────────

def generer_donnees_demo(admin_user_id: int, n_agents_orange: int = 4, n_agents_mtn: int = 4,
                          jours_historique: int = 45) -> list:
    """Crée des agents commerciaux de démonstration, moitié Orange moitié
    MTN, avec un historique de ventes réalistes (rythmes différents, certains
    en tension, d'autres en surplus, comme dans le problème décrit) et des
    clients fictifs générés à chaque vente. Utile pour tester la prévision
    et la redistribution sans attendre des données réelles de terrain."""
    import database as db
    from config import OPERATORS

    operateur_labels = OPERATORS[:2]  # ["MTN Mobile Money", "Orange Money"]
    villes = ["Maroua", "Yaoundé", "Douala", "Garoua", "Bafoussam"]
    agents_crees = []

    plan = [("MTN Mobile Money", n_agents_mtn), ("Orange Money", n_agents_orange)]
    compteur = 0
    for operateur, n in plan:
        for i in range(n):
            compteur += 1
            username = f"agent.demo.{operateur[:3].lower()}.{i+1}"
            try:
                user_id = db.creer_compte_agent(
                    username=username, password="demo123456",
                    full_name=f"Agent Démo {operateur[:3]} {i+1}",
                    email=None, created_by=admin_user_id,
                )
            except ValueError:
                # déjà existant (relance du script de démo) : on récupère l'id
                existant = next((u for u in db.get_all_users() if u["username"] == username), None)
                if not existant:
                    continue
                user_id = existant["id"]

            numero_commercial = generer_numero_client_fictif(operateur)
            stock_initial = random.choice([200_000, 300_000, 500_000])
            agent_stock_id = sdb.creer_ou_maj_agent_stock(
                user_id=user_id, operateur=operateur,
                ville=random.choice(villes), quartier=f"Quartier {compteur}",
                stock_initial=stock_initial, cycle_jours=7,
                numero_commercial=numero_commercial,
            )

            # rythme de vente différent par agent : certains vont vite (risque
            # de rupture avant le prochain cycle), d'autres lentement (surplus)
            rythme_journalier = random.choice([8_000, 15_000, 25_000, 45_000])
            stock_restant = stock_initial
            date_debut = datetime.now() - timedelta(days=jours_historique)
            for j in range(jours_historique):
                if stock_restant <= 0:
                    break
                date_jour = date_debut + timedelta(days=j)
                montant_jour = max(0, round(random.gauss(rythme_journalier, rythme_journalier * 0.3)))
                montant_jour = min(montant_jour, stock_restant)
                if montant_jour <= 0:
                    continue
                # plusieurs petites ventes dans la journée plutôt qu'un seul bloc
                nb_ventes_jour = random.randint(1, 4)
                for k in range(nb_ventes_jour):
                    part = round(montant_jour / nb_ventes_jour)
                    if part <= 0:
                        continue
                    heure = date_jour + timedelta(hours=random.randint(7, 19))
                    enregistrer_vente_agent(agent_stock_id, part, date_vente=heure.isoformat(),
                                             source="demo")
                    stock_restant -= part

            agents_crees.append({
                "agent_stock_id": agent_stock_id, "user_id": user_id,
                "operateur": operateur, "numero_commercial": numero_commercial,
            })

    logger.info(f"{len(agents_crees)} agent(s) commerciaux de démonstration créés "
                f"({n_agents_mtn} MTN / {n_agents_orange} Orange).")
    return agents_crees
