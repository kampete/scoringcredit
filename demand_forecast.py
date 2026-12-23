# =============================================================================
# CréditScore AI Cameroun - Prévision de la Demande & Risque de Rupture
# =============================================================================
"""
Même philosophie que ml_engine.py / ml_model.py pour le scoring crédit :
un système de règles explicable qui fonctionne seul dès le premier jour
(MVP sans historique), complété — sans être remplacé — par un modèle ML
dès qu'assez de données réelles (issues du CSV/saisie manuelle) sont
disponibles. Dégradation silencieuse si le modèle ML n'est pas encore
entraîné : l'application reste utilisable.

Cible du modèle ML (quand entraîné) : volume de vente attendu (FCFA) d'ici
la date de prochain réapprovisionnement de l'agent, avec un intervalle
(médiane + scénario pessimiste P90) plutôt qu'un seul chiffre — c'est le
scénario pessimiste qui doit déclencher l'alerte, pas la moyenne.
"""
import logging
from datetime import datetime, timedelta

import numpy as np

from config import STOCK_ML_MODEL_PATH, STOCK_ML_MIN_SAMPLES
import stock_database as sdb

logger = logging.getLogger(__name__)

FEATURE_KEYS = [
    "moyenne_ventes_7j", "moyenne_ventes_14j", "moyenne_ventes_30j",
    "tendance_recente", "volatilite_ventes",
    "jours_depuis_dernier_reappro", "jours_avant_prochain_reappro",
    "pct_stock_restant", "nb_mouvements_30j",
    "montant_dernier_reappro", "montant_reappro_30j",
]

_model_cache = {"model": None, "metadata": None}


# ─── Extraction de features ──────────────────────────────────────────────────

def cycle_reappro_en_cours(agent_stock_id: int, date_reference: datetime = None) -> dict:
    """Calcule "reçu vs vendu" sur le cycle de réapprovisionnement en cours
    (depuis le dernier réappro réel jusqu'à `date_reference`), pour un
    affichage cohérent — contrairement à une moyenne glissante sur 7 jours
    calendaires, qui peut chevaucher deux réappros différents et donner un
    montant vendu supérieur au montant reçu (incohérent : un agent ne peut
    pas vendre plus qu'il n'a reçu).

    Retourne {"montant_recu", "date_dernier_reappro", "montant_vendu_cycle",
    "jours_ecoules"}. Si aucun réappro réel n'est logué, montant_recu vaut 0
    et le cycle est calculé sur les 7 derniers jours à défaut de mieux."""
    date_reference = date_reference or datetime.now()
    mouvements = sdb.get_mouvements_agent(agent_stock_id, avant_date=date_reference)
    reappros = [m for m in mouvements
                if m["type_mouvement"] == "reapprovisionnement" and m["montant"] > 0]
    ventes = [m for m in mouvements if m["type_mouvement"] == "vente"]

    if reappros:
        dernier = reappros[-1]
        date_debut_cycle = datetime.fromisoformat(dernier["date_mouvement"])
        montant_recu = dernier["montant"]
    else:
        date_debut_cycle = date_reference - timedelta(days=7)
        montant_recu = 0.0

    montant_vendu_cycle = sum(
        v["montant"] for v in ventes
        if datetime.fromisoformat(v["date_mouvement"]) >= date_debut_cycle
    )

    return {
        "montant_recu": montant_recu,
        "date_dernier_reappro": date_debut_cycle.isoformat(),
        "montant_vendu_cycle": montant_vendu_cycle,
        "jours_ecoules": max((date_reference - date_debut_cycle).days, 0),
    }


def extract_forecast_features(agent_stock_id: int, date_reference: datetime = None) -> dict:
    date_reference = date_reference or datetime.now()
    agent = sdb.get_agent_stock(agent_stock_id)
    if not agent:
        return {}

    # `avant_date=date_reference` est essentiel : sans lui, l'extraction irait
    # chercher les mouvements des 30 derniers jours par rapport à MAINTENANT,
    # quelle que soit la date historique simulée — ce qui fausserait
    # complètement l'entraînement sur données passées (fuite de données
    # futures + mêmes features répétées pour tous les points d'un agent).
    mouvements = sdb.get_mouvements_agent(agent_stock_id, depuis_jours=30, avant_date=date_reference)
    ventes = [m for m in mouvements if m["type_mouvement"] == "vente"]
    # montant > 0 : exclut le mouvement technique "reapprovisionnement de 0"
    # journalisé automatiquement à la création du cycle de stock d'un agent
    # (horodaté à l'instant de l'import, donc toujours "le plus récent" —
    # sans ce filtre il masquerait le vrai dernier réapprovisionnement).
    reappros = [m for m in mouvements
                if m["type_mouvement"] == "reapprovisionnement" and m["montant"] > 0]

    def ventes_depuis(jours):
        seuil = date_reference.timestamp() - jours * 86400
        return [v["montant"] for v in ventes
                if datetime.fromisoformat(v["date_mouvement"]).timestamp() >= seuil]

    v7, v14, v30 = ventes_depuis(7), ventes_depuis(14), ventes_depuis(30)
    moyenne_7 = (sum(v7) / 7) if v7 else 0.0
    moyenne_14 = (sum(v14) / 14) if v14 else 0.0
    moyenne_30 = (sum(v30) / 30) if v30 else 0.0

    # tendance : est-ce que le rythme de vente accélère (positif) ou ralentit (négatif) ?
    tendance = (moyenne_7 - moyenne_30) / moyenne_30 if moyenne_30 > 0 else 0.0
    volatilite = float(np.std(v30)) if len(v30) > 1 else 0.0

    date_debut_cycle = datetime.fromisoformat(agent["date_debut_cycle"])
    date_prochain = datetime.fromisoformat(agent["date_prochain_reappro"])

    # Signal explicite d'approvisionnement : le modèle voit directement combien
    # l'agent a reçu (dernier réappro + cumul sur 30j), pas seulement "depuis
    # combien de jours" — c'est ce lien montant reçu ↔ ventes réalisées qu'il
    # doit apprendre pour bien conseiller les fournisseurs.
    montant_dernier_reappro = reappros[-1]["montant"] if reappros else 0.0
    montant_reappro_30j = sum(r["montant"] for r in reappros)

    return {
        "moyenne_ventes_7j": moyenne_7,
        "moyenne_ventes_14j": moyenne_14,
        "moyenne_ventes_30j": moyenne_30,
        "tendance_recente": tendance,
        "volatilite_ventes": volatilite,
        "jours_depuis_dernier_reappro": max((date_reference - date_debut_cycle).days, 0),
        "jours_avant_prochain_reappro": max((date_prochain - date_reference).days, 0),
        "pct_stock_restant": (agent["stock_actuel"] / agent["stock_initial_cycle"]
                               if agent["stock_initial_cycle"] else 0.0),
        "nb_mouvements_30j": len(mouvements),
        "montant_dernier_reappro": montant_dernier_reappro,
        "montant_reappro_30j": montant_reappro_30j,
        # champs utilitaires, pas envoyés au modèle mais utiles à l'appelant
        "_stock_actuel": agent["stock_actuel"],
        "_seuil_alerte_pct": agent["seuil_alerte_pct"],
    }


# ─── Prévision par règles (fonctionne dès le jour 1, sans ML) ───────────────

def _prevision_regles(features: dict) -> dict:
    """Projection linéaire simple + marge de prudence, explicable et
    auditable. C'est le comportement par défaut tant que le modèle ML n'est
    pas entraîné (données insuffisantes en début de déploiement du MVP)."""
    jours_restants = features["jours_avant_prochain_reappro"]
    rythme_reference = max(features["moyenne_ventes_7j"], features["moyenne_ventes_14j"])

    # scénario pessimiste : on majore le rythme récent de la volatilité observée
    # pour ne pas se faire surprendre par un pic de demande (jour de paie, etc.)
    rythme_pessimiste = rythme_reference + features["volatilite_ventes"]

    ventes_prevues_mediane = rythme_reference * jours_restants
    ventes_prevues_pessimiste = rythme_pessimiste * jours_restants

    stock_restant_pessimiste = features["_stock_actuel"] - ventes_prevues_pessimiste
    risque_rupture = 0.0 if features["_stock_actuel"] <= 0 else max(
        0.0, min(1.0, 1 - (stock_restant_pessimiste / max(features["_stock_actuel"], 1)))
    )

    return {
        "ventes_prevues_mediane": round(ventes_prevues_mediane),
        "ventes_prevues_pessimiste": round(ventes_prevues_pessimiste),
        "risque_rupture": round(risque_rupture, 3),
        "source": "regles",
    }


# ─── Modèle ML (activé automatiquement dès qu'entraîné) ─────────────────────

def _vectorize(features: dict) -> list:
    return [float(features.get(k, 0) or 0) for k in FEATURE_KEYS]


def load_forecast_model() -> bool:
    if _model_cache["model"] is not None:
        return True
    if not STOCK_ML_MODEL_PATH.exists():
        return False
    try:
        import joblib
        payload = joblib.load(STOCK_ML_MODEL_PATH)
        _model_cache["model"] = payload["model"]
        _model_cache["metadata"] = payload["metadata"]
        return True
    except Exception as e:
        logger.warning(f"Impossible de charger le modèle de prévision : {e}")
        return False


def get_forecast_model_info() -> dict | None:
    """Retourne les métadonnées (échantillons, MAE, date d'entraînement) du
    modèle de prévision d'approvisionnement actuellement actif, ou None si
    aucun modèle n'a encore été entraîné (le système fonctionne alors sur
    les règles métier seules)."""
    if not load_forecast_model():
        return None
    return _model_cache["metadata"]


def train_forecast_model(min_samples: int = None, horizon_jours: int = 7) -> dict | None:
    """
    Entraîne un GradientBoostingRegressor en régression quantile (P90) sur
    l'historique réel de stock_mouvements de tous les agents. Contrairement
    au scoring crédit (ml_model.py) qui s'entraîne sur des données simulées,
    ce modèle a besoin de vraies données de terrain — c'est précisément ce
    que le MVP CSV/saisie manuelle doit accumuler avant que ce module ait
    de l'utilité. Retourne None (dégradation silencieuse) si pas assez de
    données pour un entraînement fiable.

    Un point d'entraînement est généré à chaque événement réel de
    réapprovisionnement d'un agent (le moment où le fournisseur décide du
    montant à donner) : features "telles qu'elles étaient" à cette date
    (dont le montant reçu ce jour-là), cible = les ventes réellement
    réalisées dans les `horizon_jours` jours qui suivent (7 par défaut,
    donc "la semaine prochaine"). Si un agent n'a pas d'événements de
    réapprovisionnement logués (seulement des ventes), une grille
    hebdomadaire de repli est reconstituée sur sa période d'historique.
    """
    from sklearn.ensemble import GradientBoostingRegressor
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import mean_absolute_error
    import joblib

    min_samples = min_samples or STOCK_ML_MIN_SAMPLES
    agents = sdb.get_tous_agents_stock(actifs_seulement=False)

    X, y = [], []
    for agent in agents:
        historique = sdb.get_mouvements_agent(agent["id"])
        ventes = [m for m in historique if m["type_mouvement"] == "vente"]
        reappros = [m for m in historique
                    if m["type_mouvement"] == "reapprovisionnement" and m["montant"] > 0]
        if len(ventes) < 4:
            continue

        if len(reappros) >= 2:
            dates_reference = [datetime.fromisoformat(r["date_mouvement"]) for r in reappros]
        else:
            dates_ventes = sorted(datetime.fromisoformat(v["date_mouvement"]) for v in ventes)
            dates_reference, curseur = [], dates_ventes[0]
            while curseur < dates_ventes[-1]:
                dates_reference.append(curseur)
                curseur += timedelta(days=horizon_jours)

        for date_ref in dates_reference:
            fin_horizon = date_ref.timestamp() + horizon_jours * 86400
            ventes_horizon = [
                v["montant"] for v in ventes
                if date_ref.timestamp() < datetime.fromisoformat(v["date_mouvement"]).timestamp() <= fin_horizon
            ]
            if not ventes_horizon:
                continue  # pas de vérité terrain future (ex: dernier réappro connu de l'agent)
            features = extract_forecast_features(agent["id"], date_reference=date_ref)
            if not features:
                continue
            X.append(_vectorize(features))
            y.append(sum(ventes_horizon))

    if len(X) < min_samples:
        logger.info(f"Pas assez de données réelles pour entraîner le modèle de prévision "
                    f"({len(X)}/{min_samples}) — le système continue sur les règles seules.")
        return None

    X, y = np.array(X), np.array(y)
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

    model_mediane = GradientBoostingRegressor(loss="quantile", alpha=0.5, random_state=42)
    model_p90 = GradientBoostingRegressor(loss="quantile", alpha=0.9, random_state=42)
    model_mediane.fit(X_train, y_train)
    model_p90.fit(X_train, y_train)

    mae = round(float(mean_absolute_error(y_test, model_mediane.predict(X_test))), 2)

    metadata = {
        "trained_at": datetime.now().isoformat(timespec="seconds"),
        "n_samples": len(X),
        "mae_fcfa": mae,
        "features": FEATURE_KEYS,
    }
    STOCK_ML_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": {"mediane": model_mediane, "p90": model_p90}, "metadata": metadata},
                STOCK_ML_MODEL_PATH)
    _model_cache["model"] = {"mediane": model_mediane, "p90": model_p90}
    _model_cache["metadata"] = metadata
    logger.info(f"Modèle de prévision entraîné sur {len(X)} échantillons réels, MAE={mae} FCFA.")
    return metadata


# ─── Point d'entrée public ────────────────────────────────────────────────────

def predict_epuisement(agent_stock_id: int) -> dict:
    """Prévision hybride du risque de rupture pour un agent. Utilise le
    modèle ML s'il est disponible (moyenne pondérée avec les règles, comme
    calculate_score() dans ml_engine.py), sinon les règles seules."""
    features = extract_forecast_features(agent_stock_id)
    if not features:
        return {"agent_stock_id": agent_stock_id, "erreur": "Aucune donnée de stock pour cet agent"}

    resultat_regles = _prevision_regles(features)

    if load_forecast_model():
        try:
            x = np.array([_vectorize(features)])
            model = _model_cache["model"]
            ventes_ml_mediane = float(model["mediane"].predict(x)[0])
            ventes_ml_p90 = float(model["p90"].predict(x)[0])
            stock_restant_p90 = features["_stock_actuel"] - ventes_ml_p90
            risque_ml = max(0.0, min(1.0, 1 - (stock_restant_p90 / max(features["_stock_actuel"], 1))))

            resultat_regles.update({
                "ventes_prevues_mediane": round(0.5 * resultat_regles["ventes_prevues_mediane"] + 0.5 * ventes_ml_mediane),
                "ventes_prevues_pessimiste": round(0.5 * resultat_regles["ventes_prevues_pessimiste"] + 0.5 * ventes_ml_p90),
                "risque_rupture": round(0.5 * resultat_regles["risque_rupture"] + 0.5 * risque_ml, 3),
                "source": "hybride (règles + ML)",
            })
        except Exception as e:
            logger.warning(f"Prévision ML indisponible pour l'agent {agent_stock_id}, règles seules : {e}")

    resultat_regles["agent_stock_id"] = agent_stock_id
    return resultat_regles


def get_agents_a_risque(seuil_risque: float = 0.6) -> list:
    """Retourne, triés par risque décroissant, les agents dont le risque de
    rupture avant prochain réapprovisionnement dépasse le seuil. Alimente le
    tableau de bord opérateur et le moteur de redistribution."""
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    resultats = []
    for a in agents:
        pred = predict_epuisement(a["id"])
        if pred.get("risque_rupture", 0) >= seuil_risque:
            pred["agent"] = a
            resultats.append(pred)
    return sorted(resultats, key=lambda r: r["risque_rupture"], reverse=True)
