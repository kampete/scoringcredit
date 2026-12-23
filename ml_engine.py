# =============================================================================
# CréditScore AI Cameroun - Moteur ML de Scoring
# =============================================================================
import numpy as np
import json
import logging
from datetime import datetime, timedelta
from config import SCORE_CATEGORIES, CREDIT_LIMITS, INTEREST_RATES, ML_SCORE_WEIGHT

logger = logging.getLogger(__name__)


def get_score_category(score: int) -> tuple:
    """Retourne (catégorie, plafond_crédit, taux_intérêt) selon le score."""
    for cat, (low, high, _) in SCORE_CATEGORIES.items():
        if low <= score <= high:
            for (lo, hi), limit in CREDIT_LIMITS.items():
                if lo <= score <= hi:
                    taux = INTEREST_RATES.get((lo, hi))
                    return cat, limit, taux
    return "Très Faible", 0, None


def _est_compte_commercant(client: dict) -> bool:
    """Détermine si la fiche `client` fournie correspond à un compte
    commerçant (table `commercants`), pour interpréter correctement le sens
    économique du type de transaction 'Paiement marchand' (import tardif de
    `database` pour éviter tout souci d'import circulaire)."""
    try:
        client_id = (client or {}).get("id")
        if not client_id:
            return False
        import database as db
        return db.get_commercant_by_client_id(client_id) is not None
    except Exception:
        return False


def extract_features(transactions: list, client: dict) -> dict:
    """
    Extrait ~25 features financières depuis l'historique de transactions.
    C'est le cœur du modèle de scoring.
    """
    if not transactions:
        return {}

    amounts = [t["montant"] for t in transactions]
    dates = [datetime.fromisoformat(t["date_transaction"]) for t in transactions]
    types = [t["type_transaction"] for t in transactions]

    depots    = [t["montant"] for t in transactions if t["type_transaction"] == "Dépôt"]
    retraits  = [t["montant"] for t in transactions
                 if t["type_transaction"] in ("Retrait", "Retrait marchand")]
    transferts_envoyes  = [t["montant"] for t in transactions if t["type_transaction"] == "Transfert envoyé"]
    paiements = [t["montant"] for t in transactions if "Paiement" in t["type_transaction"]]

    # Pour un compte commerçant, "Paiement marchand" représente un
    # encaissement (argent reçu d'un client) et non une dépense : on le
    # compte donc aussi comme une entrée d'argent (au même titre qu'un
    # "Dépôt") pour ne pas pénaliser injustement un historique composé
    # uniquement de paiements/retraits marchands importés ou simulés.
    if _est_compte_commercant(client):
        depots = depots + [t["montant"] for t in transactions if t["type_transaction"] == "Paiement marchand"]
    epargnes  = [t["montant"] for t in transactions if t["type_transaction"] == "Épargne"]
    remboursements = [t["montant"] for t in transactions if t["type_transaction"] == "Remboursement prêt"]

    now = datetime.now()
    duree_jours = max((now - min(dates)).days, 1) if dates else 1

    features = {
        # Volume & fréquence
        "nb_transactions_total":    len(transactions),
        "nb_transactions_30j":      sum(1 for d in dates if (now - d).days <= 30),
        "nb_transactions_90j":      sum(1 for d in dates if (now - d).days <= 90),
        "frequence_quotidienne":    len(transactions) / duree_jours,

        # Montants
        "montant_moyen":            np.mean(amounts) if amounts else 0,
        "montant_median":           np.median(amounts) if amounts else 0,
        "montant_max":              max(amounts) if amounts else 0,
        "ecart_type_montants":      np.std(amounts) if len(amounts) > 1 else 0,

        # Dépôts
        "total_depots":             sum(depots),
        "nb_depots":                len(depots),
        "montant_moyen_depot":      np.mean(depots) if depots else 0,

        # Retraits
        "total_retraits":           sum(retraits),
        "nb_retraits":              len(retraits),
        "ratio_depot_retrait":      sum(depots) / max(sum(retraits), 1),

        # Paiements (signe de vie économique active)
        "nb_paiements_marchands":   len(paiements),
        "total_paiements":          sum(paiements),

        # Épargne (très positif pour le score)
        "nb_epargnes":              len(epargnes),
        "total_epargnes":           sum(epargnes),
        "taux_epargne":             sum(epargnes) / max(sum(depots), 1),

        # Remboursements (historique de crédit)
        "nb_remboursements":        len(remboursements),
        "ponctualite_remboursement": len(remboursements) / max(
            len([t for t in transactions if "prêt" in t.get("description","").lower()]), 1),

        # Régularité (écart-type des jours entre transactions)
        "regularite":               _calc_regularite(dates),

        # Ancienneté
        "anciennete_mois":          client.get("anciennete_mois", 0),
        "duree_historique_jours":   duree_jours,

        # Solde moyen estimé
        "solde_moyen_estime":       np.mean([t.get("solde_apres", 0) for t in transactions
                                             if t.get("solde_apres")]) if transactions else 0,
    }
    return features


def _calc_regularite(dates: list) -> float:
    """Score de régularité 0-1 (1=très régulier)."""
    if len(dates) < 2:
        return 0.5
    dates_sorted = sorted(dates)
    gaps = [(dates_sorted[i+1] - dates_sorted[i]).days for i in range(len(dates_sorted)-1)]
    if not gaps:
        return 0.5
    cv = np.std(gaps) / max(np.mean(gaps), 1)  # Coefficient de variation
    return max(0, 1 - min(cv / 3, 1))  # Plus c'est régulier, plus c'est proche de 1


def _calculate_rule_based_score(features: dict) -> dict:
    """
    Calcule le score de crédit (0-1000) par système de règles métier pondérées
    (explicable, auditable). Retourne le détail des composantes + recommandations.
    """
    components = {}
    recommandations = []

    # ── 1. HISTORIQUE DE TRANSACTIONS (200 pts) ──────────────────────────────
    nb_tx = features.get("nb_transactions_total", 0)
    if nb_tx >= 200:    pts_historique = 200
    elif nb_tx >= 100:  pts_historique = 160
    elif nb_tx >= 50:   pts_historique = 120
    elif nb_tx >= 20:   pts_historique = 80
    elif nb_tx >= 10:   pts_historique = 50
    else:               pts_historique = 20
    components["Historique transactions"] = pts_historique
    if nb_tx < 50:
        recommandations.append("Augmentez votre fréquence de transactions Mobile Money")

    # ── 2. VOLUME FINANCIER (200 pts) ────────────────────────────────────────
    total_depots = features.get("total_depots", 0)
    if total_depots >= 5_000_000:   pts_volume = 200
    elif total_depots >= 2_000_000: pts_volume = 165
    elif total_depots >= 1_000_000: pts_volume = 135
    elif total_depots >= 500_000:   pts_volume = 105
    elif total_depots >= 200_000:   pts_volume = 75
    elif total_depots >= 50_000:    pts_volume = 45
    else:                           pts_volume = 15
    components["Volume financier"] = pts_volume
    if total_depots < 500_000:
        recommandations.append("Augmentez vos transactions pour améliorer votre profil financier")

    # ── 3. RÉGULARITÉ (150 pts) ──────────────────────────────────────────────
    regularite = features.get("regularite", 0)
    pts_regularite = int(regularite * 150)
    components["Régularité"] = pts_regularite
    if regularite < 0.5:
        recommandations.append("Des transactions régulières améliorent significativement votre score")

    # ── 4. COMPORTEMENT D'ÉPARGNE (150 pts) ──────────────────────────────────
    taux_epargne = features.get("taux_epargne", 0)
    nb_epargnes = features.get("nb_epargnes", 0)
    if taux_epargne >= 0.3 and nb_epargnes >= 10:   pts_epargne = 150
    elif taux_epargne >= 0.2 and nb_epargnes >= 5:  pts_epargne = 120
    elif taux_epargne >= 0.1 and nb_epargnes >= 3:  pts_epargne = 90
    elif nb_epargnes >= 1:                          pts_epargne = 50
    else:                                           pts_epargne = 0
    components["Comportement épargne"] = pts_epargne
    if nb_epargnes < 5:
        recommandations.append("Commencez à épargner régulièrement via Mobile Money (tontines digitales)")

    # ── 5. RATIO DÉPÔT/RETRAIT (100 pts) ────────────────────────────────────
    ratio = features.get("ratio_depot_retrait", 0)
    if ratio >= 1.3:    pts_ratio = 100
    elif ratio >= 1.1:  pts_ratio = 80
    elif ratio >= 0.9:  pts_ratio = 60
    elif ratio >= 0.7:  pts_ratio = 35
    else:               pts_ratio = 10
    components["Ratio dépôt/retrait"] = pts_ratio
    if ratio < 1.0:
        recommandations.append("Vos retraits dépassent vos dépôts - réduisez les dépenses non essentielles")

    # ── 6. ANCIENNETÉ MOBILE MONEY (100 pts) ─────────────────────────────────
    anciennete = features.get("anciennete_mois", 0)
    if anciennete >= 36:    pts_anciennete = 100
    elif anciennete >= 24:  pts_anciennete = 80
    elif anciennete >= 12:  pts_anciennete = 60
    elif anciennete >= 6:   pts_anciennete = 40
    else:                   pts_anciennete = 20
    components["Ancienneté Mobile Money"] = pts_anciennete

    # ── 7. ACTIVITÉ MARCHANDE (100 pts) ──────────────────────────────────────
    nb_paiements = features.get("nb_paiements_marchands", 0)
    if nb_paiements >= 50:   pts_activite = 100
    elif nb_paiements >= 20: pts_activite = 75
    elif nb_paiements >= 10: pts_activite = 50
    elif nb_paiements >= 3:  pts_activite = 25
    else:                    pts_activite = 0
    components["Activité marchande"] = pts_activite
    if nb_paiements < 10:
        recommandations.append("Utilisez Mobile Money pour payer vos achats quotidiens")

    # Score brut
    score_brut = sum(components.values())
    score_final = max(0, min(1000, int(score_brut)))

    # Bonus/Malus supplémentaires
    if features.get("nb_remboursements", 0) > 0:
        score_final = min(1000, score_final + 30)
        components["Bonus remboursement"] = 30
    if features.get("nb_transactions_30j", 0) >= 20:
        score_final = min(1000, score_final + 20)
        components["Bonus activité récente"] = 20

    return {
        "score": score_final,
        "composantes": components,
        "recommandations": recommandations,
    }


def calculate_score(features: dict, client: dict) -> dict:
    """
    Calcule le score de crédit final (0-1000) via un modèle hybride :
      - Score par règles métier pondérées (explicable, auditable)
      - Score prédit par un modèle Machine Learning entraîné (RandomForest,
        cf. ml_model.py) sur des probabilités de bon/mauvais payeur
    Le score final est une moyenne pondérée des deux (ML_SCORE_WEIGHT pour le ML).
    Si aucun modèle ML n'est encore entraîné, le score règles est utilisé seul
    (dégradation silencieuse, l'application reste fonctionnelle).
    """
    if not features:
        return {"score": 0, "details": {}, "recommandations": ["Données insuffisantes"]}

    regles = _calculate_rule_based_score(features)
    score_regles = regles["score"]
    components = dict(regles["composantes"])
    recommandations = list(regles["recommandations"])

    # ── Composante Machine Learning (modèle entraîné) ────────────────────────
    proba_defaut = None
    score_ml = None
    modele_utilise = False
    try:
        import ml_model
        proba_defaut = ml_model.predict_default_probability(features)
    except Exception as e:
        logger.info(f"Modèle ML indisponible, score basé uniquement sur les règles : {e}")

    if proba_defaut is not None:
        score_ml = max(0, min(1000, int(round((1 - proba_defaut) * 1000))))
        components["Score modèle ML (RandomForest)"] = score_ml
        modele_utilise = True
        score_final = int(round((1 - ML_SCORE_WEIGHT) * score_regles + ML_SCORE_WEIGHT * score_ml))
        score_final = max(0, min(1000, score_final))

        # Alerte de divergence : le modèle ML détecte un risque que les règles ne voient pas
        if proba_defaut >= 0.5 and score_regles >= 600:
            recommandations.insert(
                0, "⚠️ Le modèle IA détecte un profil de risque plus élevé que les règles seules : "
                   "vérifiez la cohérence de l'historique du client."
            )
    else:
        score_final = score_regles

    cat, plafond, taux = get_score_category(score_final)

    return {
        "score": score_final,
        "score_regles": score_regles,
        "score_ml": score_ml,
        "probabilite_defaut": proba_defaut,
        "modele_utilise": modele_utilise,
        "poids_ml": ML_SCORE_WEIGHT if modele_utilise else 0,
        "categorie": cat,
        "plafond_credit": plafond,
        "taux_interet": taux,
        "composantes": components,
        "recommandations": recommandations[:5],
        "features_utilisees": features,
        "nb_transactions_analysees": features.get("nb_transactions_total", 0),
    }
