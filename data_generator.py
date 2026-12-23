# =============================================================================
# CréditScore AI Cameroun - Générateur de Données Simulées
# =============================================================================
import random
import uuid
from datetime import datetime, timedelta
from config import OPERATORS, TRANSACTION_TYPES

NOMS_CM = ["Mbarga","Nkomo","Essomba","Biya","Fotso","Nganou","Tchamba",
           "Kamga","Nguele","Owona","Abomo","Belinga","Ebale","Mvondo"]
PRENOMS_CM = ["Jean","Marie","Pierre","Paul","Alice","Françoise","Emmanuel",
              "Solange","Hervé","Carine","Didier","Nadège","Boris","Estelle"]
VILLES = ["Yaoundé","Douala","Bafoussam","Garoua","Maroua","Bamenda",
          "Ngaoundéré","Bertoua","Ebolowa","Kribi","Limbé","Edéa"]
PROFESSIONS = ["Commerçant(e)","Agriculteur/trice","Artisan(e)","Enseignant(e)",
               "Infirmier/ère","Chauffeur","Couturier/ère","Restaurateur/trice",
               "Mécanicien(ne)","Étudiant(e)","Fonctionnaire","Entrepreneur"]


def generate_phone(operator):
    if "MTN" in operator:
        prefix = random.choice(["670","671","672","673","674","675","676","677","678","679"])
    elif "Orange" in operator:
        prefix = random.choice(["690","691","692","693","694","695","696","697","698","699"])
    else:
        prefix = random.choice(["233","234","235","236","237","238"])
    return f"+237{prefix}{random.randint(100000,999999)}"


def generate_client_data() -> dict:
    operateur = random.choice(OPERATORS[:2])
    return {
        "nom":            random.choice(NOMS_CM),
        "prenom":         random.choice(PRENOMS_CM),
        "telephone":      generate_phone(operateur),
        "cni":            f"CM{random.randint(10000000,99999999)}",
        "date_naissance": (datetime.now() - timedelta(days=random.randint(6570, 21900))).strftime("%Y-%m-%d"),
        "ville":          random.choice(VILLES),
        "quartier":       f"Quartier {random.choice(['Centre','Nord','Sud','Est','Ouest'])}",
        "profession":     random.choice(PROFESSIONS),
        "operateur":      operateur,
        "numero_momo":    generate_phone(operateur),
        "anciennete_mois": random.randint(3, 60),
    }


def generate_transactions(client_id: int, nb: int = 150, profile: str = "moyen") -> list:
    """
    Génère des transactions réalistes selon un profil :
    profil: 'excellent', 'bon', 'moyen', 'faible'
    """
    profiles = {
        "excellent": {"depots_range": (50000,500000), "ratio_depots": 0.45,
                      "epargne_prob": 0.25, "paiement_prob": 0.20},
        "bon":       {"depots_range": (20000,200000), "ratio_depots": 0.40,
                      "epargne_prob": 0.15, "paiement_prob": 0.15},
        "moyen":     {"depots_range": (5000,100000),  "ratio_depots": 0.35,
                      "epargne_prob": 0.08, "paiement_prob": 0.10},
        "faible":    {"depots_range": (1000,30000),   "ratio_depots": 0.25,
                      "epargne_prob": 0.02, "paiement_prob": 0.05},
    }
    p = profiles.get(profile, profiles["moyen"])
    transactions = []
    solde = random.uniform(5000, 50000)
    start_date = datetime.now() - timedelta(days=365)
    operateur = random.choice(OPERATORS[:2])

    for i in range(nb):
        r = random.random()
        if r < p["ratio_depots"]:
            tx_type = "Dépôt"
            montant = random.uniform(*p["depots_range"])
            solde += montant
        elif r < p["ratio_depots"] + 0.30:
            tx_type = "Retrait"
            montant = random.uniform(1000, min(solde * 0.5, 100000))
            solde = max(solde - montant, 0)
        elif r < p["ratio_depots"] + 0.50:
            tx_type = "Transfert envoyé"
            montant = random.uniform(1000, min(solde * 0.3, 50000))
            solde = max(solde - montant, 0)
        elif r < p["ratio_depots"] + 0.60:
            tx_type = "Transfert reçu"
            montant = random.uniform(1000, 100000)
            solde += montant
        elif r < p["ratio_depots"] + 0.60 + p["paiement_prob"]:
            tx_type = "Paiement marchand"
            montant = random.uniform(500, 20000)
            solde = max(solde - montant, 0)
        elif r < p["ratio_depots"] + 0.60 + p["paiement_prob"] + p["epargne_prob"]:
            tx_type = "Épargne"
            montant = random.uniform(5000, 50000)
            solde = max(solde - montant, 0)
        else:
            tx_type = "Paiement facture"
            montant = random.uniform(1000, 15000)
            solde = max(solde - montant, 0)

        date_tx = start_date + timedelta(
            days=random.randint(0, 365),
            hours=random.randint(6, 22),
            minutes=random.randint(0, 59)
        )
        transactions.append((
            client_id, tx_type, round(montant, 0), round(solde, 0),
            operateur, str(uuid.uuid4())[:16].upper(),
            f"Transaction {tx_type.lower()}", date_tx.isoformat()
        ))

    return transactions


def seed_demo_data(db_module, user_id: int, nb_clients: int = 20):
    """Génère des clients de démonstration avec transactions."""
    profiles = ["excellent", "excellent", "bon", "bon", "bon",
                "moyen", "moyen", "moyen", "moyen", "faible"]
    created = 0
    for i in range(nb_clients):
        profile = profiles[i % len(profiles)]
        client_data = generate_client_data()
        try:
            client_id = db_module.add_client(client_data, user_id)
            nb_tx = random.randint(80, 250)
            txs = generate_transactions(client_id, nb_tx, profile)
            db_module.add_transactions_bulk(txs)
            created += 1
        except Exception as e:
            pass  # Doublon téléphone, on ignore
    return created