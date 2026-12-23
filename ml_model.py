# =============================================================================
# CréditScore AI Cameroun - Modèle ML entraîné (prédiction du risque de crédit)
# =============================================================================
"""
Ce module entraîne un vrai modèle de Machine Learning (RandomForest) qui
apprend à prédire la probabilité qu'un client soit "bon payeur" à partir
des features extraites de son historique de transactions Mobile Money
(cf. ml_engine.extract_features).

Il complète — sans le remplacer — le système de règles métier explicable
de ml_engine.py : le score final combine les deux (modèle hybride).

Pipeline :
  1. generate_training_dataset() : simule des clients + transactions
     réalistes (via data_generator) et calcule leurs features.
  2. train_model()                : entraîne, évalue et sauvegarde le modèle.
  3. predict_default_probability(): charge le modèle et prédit sur un
     nouveau client à scorer.
"""
import random
import json
import logging
from datetime import datetime

import numpy as np
import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import (
    accuracy_score, roc_auc_score, precision_score, recall_score, f1_score
)

import data_generator as gen
import ml_engine as ml
from config import ML_MODEL_PATH, ML_MODEL_VERSION, ML_MIN_TRAINING_SAMPLES

logger = logging.getLogger(__name__)

# Ordre fixe des features envoyées au modèle (doit rester stable dans le temps)
FEATURE_KEYS = [
    "nb_transactions_total", "nb_transactions_30j", "nb_transactions_90j",
    "frequence_quotidienne",
    "montant_moyen", "montant_median", "montant_max", "ecart_type_montants",
    "total_depots", "nb_depots", "montant_moyen_depot",
    "total_retraits", "nb_retraits", "ratio_depot_retrait",
    "nb_paiements_marchands", "total_paiements",
    "nb_epargnes", "total_epargnes", "taux_epargne",
    "nb_remboursements", "ponctualite_remboursement",
    "regularite",
    "anciennete_mois", "duree_historique_jours",
    "solde_moyen_estime",
]

# Distribution réaliste des profils dans la population simulée
PROFILE_WEIGHTS = {"excellent": 0.15, "bon": 0.30, "moyen": 0.35, "faible": 0.20}

# Probabilité d'être "bon payeur" selon le profil (avec bruit -> pas 100% séparable,
# ce qui force le modèle à réellement apprendre des patterns plutôt qu'à mémoriser le profil)
P_BON_PAYEUR = {"excellent": 0.97, "bon": 0.88, "moyen": 0.70, "faible": 0.40}

_model_cache = {"model": None, "metadata": None}


# ─── Préparation des données ──────────────────────────────────────────────────

def _tx_tuples_to_dicts(tx_tuples: list) -> list:
    """Convertit les tuples produits par data_generator.generate_transactions()
    au format dict attendu par ml_engine.extract_features()."""
    dicts = []
    for tx in tx_tuples:
        _, tx_type, montant, solde_apres, operateur, reference, description, date_tx = tx
        dicts.append({
            "type_transaction": tx_type,
            "montant": montant,
            "solde_apres": solde_apres,
            "operateur": operateur,
            "reference": reference,
            "description": description,
            "date_transaction": date_tx,
        })
    return dicts


def _vectorize(features: dict) -> list:
    """Transforme un dict de features en vecteur numérique dans un ordre fixe."""
    return [float(features.get(k, 0) or 0) for k in FEATURE_KEYS]


def generate_training_dataset(n_clients: int = 600, seed: int = None):
    """
    Génère un jeu d'entraînement synthétique mais réaliste :
    - simule n_clients avec un profil financier (excellent/bon/moyen/faible)
    - génère leur historique de transactions Mobile Money
    - extrait les mêmes features que celles utilisées en production
    - attribue un label "bon_payeur" (1/0) bruité selon le profil

    Retourne (X, y, profils) : matrices numpy + liste des profils (pour audit).
    """
    if seed is not None:
        random.seed(seed)

    profiles_pop = list(PROFILE_WEIGHTS.keys())
    weights = list(PROFILE_WEIGHTS.values())

    X, y, profils = [], [], []
    for i in range(n_clients):
        profile = random.choices(profiles_pop, weights=weights, k=1)[0]
        client = gen.generate_client_data()
        nb_tx = random.randint(30, 300)
        tx_tuples = gen.generate_transactions(client_id=i, nb=nb_tx, profile=profile)
        tx_dicts = _tx_tuples_to_dicts(tx_tuples)

        features = ml.extract_features(tx_dicts, client)
        if not features:
            continue

        bon_payeur = 1 if random.random() < P_BON_PAYEUR[profile] else 0

        X.append(_vectorize(features))
        y.append(bon_payeur)
        profils.append(profile)

    return np.array(X), np.array(y), profils


# ─── Entraînement ──────────────────────────────────────────────────────────────

def train_model(n_clients: int = 600, test_size: float = 0.25, seed: int = 42) -> dict:
    """
    Entraîne le modèle de scoring ML, l'évalue sur un jeu de test, le sauvegarde
    sur disque avec ses métadonnées, et retourne un rapport de métriques.
    """
    if n_clients < ML_MIN_TRAINING_SAMPLES:
        n_clients = ML_MIN_TRAINING_SAMPLES

    X, y, profils = generate_training_dataset(n_clients=n_clients, seed=seed)
    if len(X) < 50:
        raise ValueError("Jeu de données insuffisant pour entraîner le modèle.")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=seed, stratify=y
    )

    model = RandomForestClassifier(
        n_estimators=300,
        max_depth=10,
        min_samples_leaf=4,
        class_weight="balanced",
        random_state=seed,
        n_jobs=-1,
    )
    model.fit(X_train, y_train)

    y_pred = model.predict(X_test)
    y_proba = model.predict_proba(X_test)[:, 1]

    metrics = {
        "accuracy":  round(float(accuracy_score(y_test, y_pred)), 4),
        "auc":       round(float(roc_auc_score(y_test, y_proba)), 4),
        "precision": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
        "recall":    round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
        "f1":        round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
    }

    feature_importances = sorted(
        zip(FEATURE_KEYS, model.feature_importances_.tolist()),
        key=lambda x: x[1], reverse=True
    )

    metadata = {
        "version": ML_MODEL_VERSION,
        "trained_at": datetime.now().isoformat(timespec="seconds"),
        "n_samples_total": int(len(X)),
        "n_samples_train": int(len(X_train)),
        "n_samples_test": int(len(X_test)),
        "features": FEATURE_KEYS,
        "metrics": metrics,
        "feature_importances": [(k, round(v, 4)) for k, v in feature_importances],
        "repartition_profils": {p: profils.count(p) for p in set(profils)},
    }

    ML_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "metadata": metadata}, ML_MODEL_PATH)

    _model_cache["model"] = model
    _model_cache["metadata"] = metadata

    logger.info(f"Modèle ML entraîné : accuracy={metrics['accuracy']} auc={metrics['auc']} "
                f"n={len(X)} -> {ML_MODEL_PATH}")
    return metadata


# ─── Chargement & Prédiction ────────────────────────────────────────────────────

def load_model() -> bool:
    """Charge le modèle depuis le disque (avec cache en mémoire). Retourne True si dispo."""
    if _model_cache["model"] is not None:
        return True
    if not ML_MODEL_PATH.exists():
        return False
    try:
        payload = joblib.load(ML_MODEL_PATH)
        _model_cache["model"] = payload["model"]
        _model_cache["metadata"] = payload["metadata"]
        return True
    except Exception as e:
        logger.warning(f"Impossible de charger le modèle ML : {e}")
        return False


def is_model_available() -> bool:
    return load_model()


def get_model_info() -> dict | None:
    """Retourne les métadonnées (métriques, importances, date) du modèle entraîné."""
    if not load_model():
        return None
    return _model_cache["metadata"]


def predict_default_probability(features: dict) -> float | None:
    """
    Prédit la probabilité de défaut (0 à 1) d'un client à partir de ses features.
    Retourne None si aucun modèle entraîné n'est disponible (fallback gracieux).
    """
    if not features or not load_model():
        return None
    try:
        x = np.array([_vectorize(features)])
        proba_bon_payeur = _model_cache["model"].predict_proba(x)[0][1]
        return round(float(1 - proba_bon_payeur), 4)
    except Exception as e:
        logger.warning(f"Erreur de prédiction ML : {e}")
        return None
