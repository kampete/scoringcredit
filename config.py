# =============================================================================
# CréditScore AI Cameroun - Configuration Globale
# =============================================================================
import os
import sys
import secrets
import logging
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()  # charge un fichier .env local s'il existe (jamais versionné)
except ImportError:
    pass  # python-dotenv est optionnel ; les variables peuvent venir de l'environnement système

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
LOGS_DIR = BASE_DIR / "logs"
MODELS_DIR = BASE_DIR / "models"

for d in [DATA_DIR, REPORTS_DIR, LOGS_DIR, MODELS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "creditscore.db"
DB_BACKUP_DIR = DATA_DIR / "backups"
DB_BACKUP_DIR.mkdir(parents=True, exist_ok=True)

# Photos de profil (commerçants, clients...) téléversées depuis l'application.
PHOTOS_DIR = DATA_DIR / "photos_profil"
PHOTOS_DIR.mkdir(parents=True, exist_ok=True)

# Pièces d'identité (CNI recto/verso du commerçant et de ses témoins/garants)
# téléversées lors de l'inscription. Séparées de PHOTOS_DIR car il s'agit de
# documents sensibles (à ne pas confondre avec les photos de profil).
DOCS_ID_DIR = DATA_DIR / "pieces_identite"
DOCS_ID_DIR.mkdir(parents=True, exist_ok=True)

# Nombre de témoins (garants) dont la CNI (recto/verso) est demandée au
# commerçant lors de son inscription : un seul témoin par commerçant.
# Centralisé ici pour pouvoir ajuster facilement cette exigence sans
# toucher au reste du code.
NB_TEMOINS_REQUIS = 1

# --- Sécurité -----------------------------------------------------------
# SECRET_KEY et DB_ENCRYPTION_KEY NE DOIVENT JAMAIS être écrites en dur ici.
# Elles doivent venir d'une variable d'environnement (fichier .env local,
# non versionné dans Git, ou coffre-fort de secrets côté serveur en prod).
#
# Pour générer une clé forte une seule fois :
#   python -c "import secrets; print(secrets.token_urlsafe(48))"
# Puis mettre le résultat dans un fichier .env (voir .env.example) :
#   CREDITSCORE_SECRET_KEY=<valeur générée>
#   CREDITSCORE_DB_ENCRYPTION_KEY=<autre valeur générée>

# Mode d'exécution : "dev" (défaut) ou "prod"/"production". Piloté par la
# variable d'environnement CREDITSCORE_ENV ; en production, plusieurs
# réglages de sécurité deviennent OBLIGATOIRES (voir aussi api/settings.py).
ENV = os.environ.get("CREDITSCORE_ENV", "dev").lower()
IS_PROD = ENV in ("prod", "production")

_SECRET_KEY_ENV = "CREDITSCORE_SECRET_KEY"
SECRET_KEY = os.environ.get(_SECRET_KEY_ENV)

_DB_ENC_KEY_ENV = "CREDITSCORE_DB_ENCRYPTION_KEY"
DB_ENCRYPTION_KEY = os.environ.get(_DB_ENC_KEY_ENV)

_dev_key_file = DATA_DIR / ".dev_secret_key"  # fallback DÉVELOPPEMENT UNIQUEMENT

if not SECRET_KEY or not DB_ENCRYPTION_KEY:
    if os.environ.get("CREDITSCORE_ENV", "dev").lower() in ("prod", "production"):
        # En production, on refuse de démarrer sans clés explicites : mieux
        # vaut un crash au démarrage qu'une clé faible/devinable en prod.
        sys.exit(
            f"ERREUR: {_SECRET_KEY_ENV} et {_DB_ENC_KEY_ENV} doivent être définies "
            f"en production (variables d'environnement ou secret manager). "
            f"Arrêt de l'application."
        )
    # Mode développement : on génère et on persiste une clé locale unique par poste,
    # jamais commitée (ajouter data/.dev_secret_key à .gitignore), pour que les
    # redémarrages successifs restent cohérents.
    logging.warning(
        f"{_SECRET_KEY_ENV}/{_DB_ENC_KEY_ENV} absentes de l'environnement : "
        f"génération de clés de DÉVELOPPEMENT locales dans {_dev_key_file}. "
        f"Ne jamais utiliser ce mode en production."
    )
    if _dev_key_file.exists():
        _lines = _dev_key_file.read_text().splitlines()
        SECRET_KEY = SECRET_KEY or (_lines[0] if len(_lines) > 0 else None)
        DB_ENCRYPTION_KEY = DB_ENCRYPTION_KEY or (_lines[1] if len(_lines) > 1 else None)
    if not SECRET_KEY or not DB_ENCRYPTION_KEY:
        SECRET_KEY = SECRET_KEY or secrets.token_urlsafe(48)
        DB_ENCRYPTION_KEY = DB_ENCRYPTION_KEY or secrets.token_urlsafe(48)
        _dev_key_file.write_text(f"{SECRET_KEY}\n{DB_ENCRYPTION_KEY}\n")
        try:
            os.chmod(_dev_key_file, 0o600)
        except OSError:
            pass

TOKEN_EXPIRY_HOURS = 8
MAX_LOGIN_ATTEMPTS = 3
LOCKOUT_DURATION_MIN = 15
PASSWORD_MIN_LENGTH = 8
SESSION_TIMEOUT_MIN = 30

# --- Scoring ---
SCORE_CATEGORIES = {
    "Excellent":   (800, 1000, "#27AE60"),
    "Très Bon":    (700, 799,  "#2ECC71"),
    "Bon":         (600, 699,  "#F39C12"),
    "Moyen":       (500, 599,  "#E67E22"),
    "Faible":      (350, 499,  "#E74C3C"),
    "Très Faible": (0,   349,  "#C0392B"),
}
CREDIT_LIMITS = {
    (800, 1000): 500_000,
    (700, 799):  300_000,
    (600, 699):  150_000,
    (500, 599):   75_000,
    (350, 499):   25_000,
    (0,   349):        0,
}
INTEREST_RATES = {
    (800, 1000): 2.0,
    (700, 799):  2.5,
    (600, 699):  3.0,
    (500, 599):  3.5,
    (350, 499):  4.5,
    (0,   349):  None,
}

APP_NAME = "CréditScore AI Cameroun"
APP_VERSION = "1.0.0"
CURRENCY = "FCFA"
OPERATORS = ["MTN Mobile Money", "Orange Money", "Express Union"]
TRANSACTION_TYPES = [
    "Dépôt", "Retrait", "Transfert envoyé", "Transfert reçu",
    "Paiement marchand", "Retrait marchand", "Paiement facture", "Épargne", "Remboursement prêt"
]

COLORS = {
    "primary":    "#1A237E",
    "secondary":  "#F57C00",
    "accent":     "#00C853",
    "danger":     "#D32F2F",
    "warning":    "#F9A825",
    "info":       "#0288D1",
    "bg_dark":    "#0D1117",
    "bg_card":    "#161B22",
    "bg_input":   "#1C2128",
    "text_light": "#E6EDF3",
    "text_muted": "#8B949E",
    "border":     "#30363D",
}
FONT_FAMILY = "Segoe UI"
FONT_SIZE_BASE = 10

# --- Modèle ML de scoring (probabilité de défaut) ---
ML_MODEL_PATH = MODELS_DIR / "credit_model.joblib"
ML_MIN_TRAINING_SAMPLES = 300
ML_DEFAULT_TRAINING_SAMPLES = 600
ML_SCORE_WEIGHT = 0.35          # poids du score ML dans le score final (0 à 1)
ML_MODEL_VERSION = "rf-v1"

# --- Gestion du stock de crédit agents (MVP redistribution) ---
STOCK_ALERTE_SEUIL_DEFAUT = 0.20        # alerte si stock restant < 20% du cycle
STOCK_CYCLE_REAPPRO_JOURS_DEFAUT = 7    # à ajuster selon le cycle réel Orange/MTN
STOCK_ML_MODEL_PATH = MODELS_DIR / "demand_forecast_model.joblib"
STOCK_ML_MIN_SAMPLES = 200              # nb de points d'historique réel avant d'activer le ML

# --- Découpage administratif : les 58 départements du Cameroun, regroupés ---
# --- par région. Utilisé pour rattacher chaque fournisseur d'agents        ---
# --- commerciaux et chaque agent commercial à un département, afin de     ---
# --- subdiviser géographiquement l'espace fournisseurs d'agents.          ---
DEPARTEMENTS_CAMEROUN_PAR_REGION = {
    "Adamaoua": ["Djérem", "Faro-et-Déo", "Mayo-Banyo", "Mbéré", "Vina"],
    "Centre": ["Haute-Sanaga", "Lekié", "Mbam-et-Inoubou", "Mbam-et-Kim",
               "Méfou-et-Afamba", "Méfou-et-Akono", "Mfoundi", "Nyong-et-Kellé",
               "Nyong-et-Mfoumou", "Nyong-et-So'o"],
    "Est": ["Boumba-et-Ngoko", "Haut-Nyong", "Kadey", "Lom-et-Djérem"],
    "Extrême-Nord": ["Diamaré", "Logone-et-Chari", "Mayo-Danay", "Mayo-Kani",
                      "Mayo-Sava", "Mayo-Tsanaga"],
    "Littoral": ["Moungo", "Nkam", "Sanaga-Maritime", "Wouri"],
    "Nord": ["Bénoué", "Faro", "Mayo-Louti", "Mayo-Rey"],
    "Nord-Ouest": ["Boyo", "Bui", "Donga-Mantung", "Menchum", "Mezam", "Momo",
                   "Ngo-Ketunjia"],
    "Ouest": ["Bamboutos", "Haut-Nkam", "Hauts-Plateaux", "Koung-Khi", "Menoua",
              "Mifi", "Ndé", "Noun"],
    "Sud": ["Dja-et-Lobo", "Mvila", "Océan", "Vallée-du-Ntem"],
    "Sud-Ouest": ["Fako", "Koupé-Manengouba", "Lebialem", "Manyu", "Meme", "Ndian"],
}

# Liste plate (58 départements), triée alphabétiquement, pour les sélecteurs
# qui n'ont pas besoin du regroupement par région.
DEPARTEMENTS_CAMEROUN = sorted(
    dep for deps in DEPARTEMENTS_CAMEROUN_PAR_REGION.values() for dep in deps
)

# Les 10 régions du Cameroun, dans l'ordre où elles doivent apparaître dans
# les sélecteurs (ordre alphabétique, identique aux clés de
# DEPARTEMENTS_CAMEROUN_PAR_REGION ci-dessus).
REGIONS_CAMEROUN = list(DEPARTEMENTS_CAMEROUN_PAR_REGION.keys())

# --- Arrondissements par département, pour le 3e niveau du sélecteur       ---
# --- région → département → arrondissement de la fiche agent commercial.  ---
# NB : le Cameroun compte 360 arrondissements officiels ; cette liste a été
# compilée à titre indicatif (meilleur effort) pour couvrir les cas les plus
# courants et n'a pas de valeur officielle exhaustive/à jour à 100%. Le champ
# correspondant dans l'interface reste éditable : si l'arrondissement exact
# d'un agent n'apparaît pas ci-dessous, il peut être saisi librement.
ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT = {
    # --- Adamaoua ---
    "Djérem": ["Tibati", "Ngaoundal", "Dir"],
    "Faro-et-Déo": ["Tignère", "Galim-Tignère", "Kontcha", "Mayo-Baléo"],
    "Mayo-Banyo": ["Banyo", "Bankim", "Mayo-Darlé"],
    "Mbéré": ["Meiganga", "Djohong", "Ngaoui"],
    "Vina": ["Ngaoundéré 1er", "Ngaoundéré 2ème", "Ngaoundéré 3ème", "Bélel",
             "Martap", "Mbé", "Ngan-Ha", "Nyambaka"],
    # --- Centre ---
    "Haute-Sanaga": ["Nanga-Eboko", "Bibey", "Mbandjock", "Minta", "Nsem"],
    "Lekié": ["Monatélé", "Batchenga", "Ebebda", "Elig-Mfomo", "Evodoula",
              "Lobo", "Obala", "Okola", "Sa'a"],
    "Mbam-et-Inoubou": ["Bafia", "Bokito", "Deuk", "Kiiki", "Kon-Yambetta",
                        "Makénéné", "Ndikinimeki"],
    "Mbam-et-Kim": ["Ntui", "Yoko", "Ngambè-Tikar"],
    "Méfou-et-Afamba": ["Mfou", "Afanloum", "Assamba", "Awaé", "Edzendouan",
                        "Esse", "Nkolafamba", "Soa"],
    "Méfou-et-Akono": ["Ngoumou", "Akono", "Bikok", "Mbankomo"],
    "Mfoundi": ["Yaoundé 1er", "Yaoundé 2ème", "Yaoundé 3ème", "Yaoundé 4ème",
                "Yaoundé 5ème", "Yaoundé 6ème", "Yaoundé 7ème"],
    "Nyong-et-Kellé": ["Eséka", "Bot-Makak", "Dibang", "Makak", "Matomb",
                       "Messondo", "Ngog-Mapubi", "Nguibassal"],
    "Nyong-et-Mfoumou": ["Akonolinga", "Ayos", "Endom", "Mengang"],
    "Nyong-et-So'o": ["Mbalmayo", "Akoeman", "Dzeng", "Mengueme",
                      "Ngomedzap", "Nkolmetet"],
    # --- Est ---
    "Boumba-et-Ngoko": ["Yokadouma", "Gari-Gombo", "Moloundou", "Salapoumbé"],
    "Haut-Nyong": ["Abong-Mbang", "Angossas", "Atok", "Doumé", "Lomié",
                   "Mboma", "Messamena", "Messok", "Ngoyla", "Nguélémendouka"],
    "Kadey": ["Batouri", "Kette (Kentzou)", "Ndélélé", "Nguélébok", "Ouli"],
    "Lom-et-Djérem": ["Bertoua 1er", "Bertoua 2ème", "Belabo", "Diang",
                      "Garoua-Boulaï", "Mandjou", "Ngoura"],
    # --- Extrême-Nord ---
    "Diamaré": ["Maroua 1er", "Maroua 2ème", "Maroua 3ème", "Bogo",
                "Dargala", "Gazawa", "Méri", "Pette"],
    "Logone-et-Chari": ["Kousséri", "Fotokol", "Goulfey", "Hilé-Alifa",
                        "Logone-Birni", "Makary", "Waza", "Zina"],
    "Mayo-Danay": ["Yagoua", "Datcheka", "Gobo", "Guéré", "Kaï-Kaï",
                   "Kar-Hay", "Maga", "Tchatibali", "Vélé", "Wina"],
    "Mayo-Kani": ["Kaélé", "Guidiguis", "Mindif", "Moutourwa", "Touloum"],
    "Mayo-Sava": ["Mora", "Kolofata", "Tokombéré"],
    "Mayo-Tsanaga": ["Mokolo", "Bourrha", "Hina", "Koza", "Mogodé",
                     "Mozogo", "Soulédé-Roua"],
    # --- Littoral ---
    "Moungo": ["Nkongsamba 1er", "Nkongsamba 2ème", "Nkongsamba 3ème",
               "Baré", "Loum", "Manjo", "Melong", "Mbanga", "Nlonako",
               "Njombé-Penja"],
    "Nkam": ["Yabassi", "Nkondjock", "Ndobian", "Yingui"],
    "Sanaga-Maritime": ["Edéa 1er", "Edéa 2ème", "Dibamba", "Dizangué",
                        "Massock-Songloulou", "Mouanko", "Ndom", "Ngambé",
                        "Ngwei", "Pouma"],
    "Wouri": ["Douala 1er", "Douala 2ème", "Douala 3ème", "Douala 4ème",
              "Douala 5ème", "Douala 6ème"],
    # --- Nord ---
    "Bénoué": ["Garoua 1er", "Garoua 2ème", "Garoua 3ème", "Bibémi",
               "Demsa", "Lagdo", "Mayo-Oulo", "Pitoa"],
    "Faro": ["Poli", "Béka"],
    "Mayo-Louti": ["Guider", "Figuil", "Gaschiga"],
    "Mayo-Rey": ["Tcholliré", "Rey-Bouba", "Madingring", "Touboro"],
    # --- Nord-Ouest ---
    "Boyo": ["Fundong", "Belo", "Bum", "Njinikom"],
    "Bui": ["Kumbo", "Jakiri", "Mbiame", "Noni", "Nkum"],
    "Donga-Mantung": ["Nkambé", "Ako", "Misaje", "Ndu", "Nwa"],
    "Menchum": ["Wum", "Benakuma", "Fungom", "Furu-Awa", "Zhoa"],
    "Mezam": ["Bamenda 1er", "Bamenda 2ème", "Bamenda 3ème", "Bafut",
              "Santa", "Tubah"],
    "Momo": ["Mbengwi", "Andek", "Batibo", "Njikwa", "Widikum"],
    "Ngo-Ketunjia": ["Ndop", "Babessi", "Balikumbat"],
    # --- Ouest ---
    "Bamboutos": ["Mbouda", "Babadjou", "Batcham", "Galim"],
    "Haut-Nkam": ["Bafang", "Bakou", "Banka", "Bandja", "Bana", "Kekem"],
    "Hauts-Plateaux": ["Baham", "Bamendjou", "Bangou", "Batié"],
    "Koung-Khi": ["Bandjoun", "Demdeng", "Poumougne"],
    "Menoua": ["Dschang", "Fokoué", "Fongo-Tongo", "Nkong-Ni",
               "Penka-Michel", "Santchou"],
    "Mifi": ["Bafoussam 1er", "Bafoussam 2ème", "Bafoussam 3ème"],
    "Ndé": ["Bangangté", "Bassamba", "Bangoulap", "Bazou", "Tonga"],
    "Noun": ["Foumban", "Bangourain", "Foumbot", "Kouoptamo", "Koutaba",
             "Magba", "Malantouen", "Massangam", "Njimom"],
    # --- Sud ---
    "Dja-et-Lobo": ["Sangmélima", "Bengbis", "Djoum", "Meyomessala",
                    "Meyomessi", "Mvangan", "Oveng", "Zoétélé"],
    "Mvila": ["Ebolowa 1er", "Ebolowa 2ème", "Biwong-Bane", "Biwong-Bulu",
              "Mengong", "Ngoulemakong"],
    "Océan": ["Kribi 1er", "Kribi 2ème", "Akom II", "Bipindi", "Campo",
              "Lokoundjé", "Lolodorf", "Mvengué", "Niété"],
    "Vallée-du-Ntem": ["Ambam", "Kyé-Ossi", "Ma'an", "Olamzé"],
    # --- Sud-Ouest ---
    "Fako": ["Limbe 1er", "Limbe 2ème", "Limbe 3ème", "Buea", "Idenau",
             "Muyuka", "Tiko"],
    "Koupé-Manengouba": ["Bangem", "Nguti", "Tombel"],
    "Lebialem": ["Alou", "Fontem", "Wabane"],
    "Manyu": ["Mamfe", "Akwaya", "Eyumojock", "Tinto", "Upper Bayang"],
    "Meme": ["Kumba 1er", "Kumba 2ème", "Kumba 3ème", "Konye", "Mbonge"],
    "Ndian": ["Mundemba", "Bamusso", "Ekondo-Titi", "Idabato", "Isangele",
              "Kombo Abedimo", "Kombo Itindi"],
}
