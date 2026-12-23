# =============================================================================
# CréditScore AI Cameroun - Import CSV/Excel & Simulation des Transactions
# Marchandes (onglet "Mes Transactions" du commerçant/client)
# =============================================================================
"""
Un commerçant qui ne dispose pas encore d'une intégration API avec son
opérateur Mobile Money peut nourrir son historique de transactions de deux
façons, avant de calculer son score :

    1) Import d'un fichier CSV ou Excel contenant l'historique réel de ses
       paiements marchands (encaissements reçus des clients) et de ses
       retraits marchands (argent retiré de son compte marchand) ;
    2) À défaut de fichier, simulation de transactions fictives mais
       réalistes, pour obtenir un premier score indicatif à joindre à son
       dossier de financement.

Format CSV/Excel attendu (en-têtes obligatoires en première ligne) :
    date;type;montant;operateur;reference;description

    - date        : "YYYY-MM-DD" ou "YYYY-MM-DDTHH:MM:SS"
    - type        : "Paiement marchand" ou "Retrait marchand"
                     (insensible à la casse et aux accents)
    - montant     : nombre positif, en FCFA, sans virgule (utiliser un point
                    pour les décimales, ex: 1500.50). Pour un paiement
                    marchand, 500 FCFA minimum.
    - operateur   : optionnel, ex. "MTN Mobile Money" / "Orange Money"
    - reference   : optionnel, référence de la transaction opérateur
    - description : optionnel

Le séparateur ';' est utilisé (comme dans csv_stock_import.py) car c'est
celui produit par Excel en paramétrage régional français/Cameroun. Les
fichiers Excel réels (.xlsx/.xlsm/.xls) sont acceptés directement, mêmes
en-têtes, première feuille du classeur.
"""
import csv
import logging
import random
import uuid
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

import database as db
from csv_stock_import import _lire_lignes_fichier, _parser_date  # réutilisation (mêmes formats CSV/Excel)

logger = logging.getLogger(__name__)

COLONNES_ATTENDUES = ["date", "type", "montant", "operateur", "reference", "description"]
COLONNES_OBLIGATOIRES = ["date", "type", "montant"]

TYPE_PAIEMENT = "Paiement marchand"
TYPE_RETRAIT = "Retrait marchand"

# Montant minimum accepté pour un paiement marchand (FCFA)
MONTANT_MIN_PAIEMENT = 500


def _normaliser(texte: str) -> str:
    """Minuscules, sans accents, espaces superflus retirés — pour comparer
    des libellés de type saisis librement dans un fichier Excel."""
    texte = (texte or "").strip().lower()
    texte = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in texte if not unicodedata.combining(c))


_TYPES_RECONNUS = {
    _normaliser(TYPE_PAIEMENT): TYPE_PAIEMENT,
    "paiement": TYPE_PAIEMENT,
    "encaissement": TYPE_PAIEMENT,
    "vente": TYPE_PAIEMENT,
    _normaliser(TYPE_RETRAIT): TYPE_RETRAIT,
    "retrait": TYPE_RETRAIT,
    "decaissement": TYPE_RETRAIT,
}


def _resoudre_type(valeur: str) -> str:
    cle = _normaliser(valeur)
    if cle not in _TYPES_RECONNUS:
        raise ValueError(
            f"type invalide : '{valeur}' (attendu '{TYPE_PAIEMENT}' ou '{TYPE_RETRAIT}')"
        )
    return _TYPES_RECONNUS[cle]


def generer_template_csv(chemin: Path) -> Path:
    """Génère un fichier CSV vide avec les bons en-têtes, à remplir par le
    commerçant à partir de son relevé Mobile Money."""
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(COLONNES_ATTENDUES)
        writer.writerow([datetime.now().strftime("%Y-%m-%d"), TYPE_PAIEMENT, "15000",
                          "Orange Money", "", "exemple - à supprimer"])
        writer.writerow([datetime.now().strftime("%Y-%m-%d"), TYPE_RETRAIT, "10000",
                          "Orange Money", "", "exemple - à supprimer"])
    return chemin


def importer_transactions_client(chemin, client_id: int) -> dict:
    """
    Importe un fichier CSV (';' ou ',') ou Excel (.xlsx/.xlsm/.xls) contenant
    l'historique de paiements/retraits marchands d'UN client, et l'ajoute à
    son historique de transactions.

    Ne bloque pas sur la première erreur : toutes les lignes valides sont
    importées, un rapport détaillé liste les lignes en erreur pour
    correction/renvoi.

    Retour :
        {"lignes_traitees": int, "lignes_importees": int,
         "erreurs": [{"ligne": int, "erreur": str, "contenu": dict}, ...]}
    """
    erreurs = []
    traitees = 0
    a_importer = []

    lignes = _lire_lignes_fichier(chemin)
    colonnes_presentes = set(lignes[0].keys()) if lignes else set()
    colonnes_manquantes = set(COLONNES_OBLIGATOIRES) - colonnes_presentes
    if colonnes_manquantes:
        raise ValueError(f"Colonnes manquantes dans le fichier : {colonnes_manquantes}")

    for i, ligne in enumerate(lignes, start=2):  # ligne 1 = en-têtes
        traitees += 1
        try:
            type_brut = (ligne.get("type") or "").strip()
            montant_str = (ligne.get("montant") or "").strip()
            date_str = (ligne.get("date") or "").strip()
            if not type_brut or not montant_str or not date_str:
                raise ValueError("Champ obligatoire manquant (date/type/montant)")

            type_transaction = _resoudre_type(type_brut)
            if "," in montant_str:
                raise ValueError(
                    "Le montant ne doit pas contenir de virgule "
                    "(utilisez un point pour les décimales, ex: 1500.50)"
                )
            montant = float(montant_str)
            if montant <= 0:
                raise ValueError("Le montant doit être positif")
            if type_transaction == TYPE_PAIEMENT and montant < MONTANT_MIN_PAIEMENT:
                raise ValueError(
                    f"Le montant d'un paiement marchand doit être d'au moins "
                    f"{MONTANT_MIN_PAIEMENT:,.0f} FCFA".replace(",", " ")
                )
            date_tx = _parser_date(date_str)
            operateur = (ligne.get("operateur") or "").strip() or None
            reference = (ligne.get("reference") or "").strip() or None
            description = (ligne.get("description") or "").strip() or f"Import — {type_transaction.lower()}"

            a_importer.append((
                client_id, type_transaction, montant, None,
                operateur, reference, description, date_tx
            ))
        except Exception as e:
            erreurs.append({"ligne": i, "erreur": str(e), "contenu": dict(ligne)})

    if a_importer:
        db.add_transactions_bulk(a_importer)

    logger.info(f"Import transactions client {client_id} : "
                f"{len(a_importer)}/{traitees} lignes importées, {len(erreurs)} erreur(s).")
    return {"lignes_traitees": traitees, "lignes_importees": len(a_importer), "erreurs": erreurs}


def simuler_transactions_marchand(client_id: int, nb_paiements: int = 40, nb_retraits: int = 15,
                                   jours: int = 90, montant_min_paiement: float = 1000,
                                   montant_max_paiement: float = 30000,
                                   montant_min_retrait: float = 5000,
                                   montant_max_retrait: float = 50000,
                                   operateur: str = None) -> int:
    """
    Génère des transactions fictives mais réalistes de paiements et retraits
    marchands pour un client qui n'a pas de fichier CSV/Excel à importer,
    afin qu'il puisse tout de même obtenir un premier score indicatif.

    Les paiements marchands (encaissements) sont générés plus nombreux et de
    montants unitaires plus faibles que les retraits (comportement typique
    d'un petit commerce : de nombreuses ventes, des retraits plus rares et
    plus importants). Retourne le nombre de transactions créées.
    """
    operateur = operateur or random.choice(["Orange Money", "MTN Mobile Money"])
    montant_min_paiement = max(montant_min_paiement, MONTANT_MIN_PAIEMENT)
    now = datetime.now()
    transactions = []

    for _ in range(max(nb_paiements, 0)):
        montant = round(random.uniform(montant_min_paiement, montant_max_paiement), 0)
        date_tx = now - timedelta(days=random.randint(0, max(jours, 1)),
                                   hours=random.randint(6, 21), minutes=random.randint(0, 59))
        transactions.append((
            client_id, TYPE_PAIEMENT, montant, None, operateur,
            f"SIM-{uuid.uuid4().hex[:10].upper()}",
            "Transaction simulée — paiement marchand", date_tx.isoformat()
        ))

    for _ in range(max(nb_retraits, 0)):
        montant = round(random.uniform(montant_min_retrait, montant_max_retrait), 0)
        date_tx = now - timedelta(days=random.randint(0, max(jours, 1)),
                                   hours=random.randint(6, 21), minutes=random.randint(0, 59))
        transactions.append((
            client_id, TYPE_RETRAIT, montant, None, operateur,
            f"SIM-{uuid.uuid4().hex[:10].upper()}",
            "Transaction simulée — retrait marchand", date_tx.isoformat()
        ))

    if transactions:
        db.add_transactions_bulk(transactions)
    logger.info(f"Simulation transactions marchandes client {client_id} : "
                f"{len(transactions)} transaction(s) générée(s).")
    return len(transactions)
