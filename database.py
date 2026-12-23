# =============================================================================
# CréditScore AI Cameroun - Base de Données & Sécurité
# Version 2.0 - Rôles: admin, agent, client_user, partenaire
# =============================================================================
import sqlite3
import hashlib
import hmac
import secrets
import json
import logging
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from config import (DB_PATH, DB_BACKUP_DIR, SECRET_KEY, MAX_LOGIN_ATTEMPTS, LOCKOUT_DURATION_MIN,
                    LOGS_DIR, PASSWORD_MIN_LENGTH, DATA_DIR, IS_PROD)
from security_utils import chiffrer_client_dict, dechiffrer_client_dict

logging.basicConfig(
    filename=LOGS_DIR / "app.log",
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


def get_connection():
    conn = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


# ─── Comptes administrateur créés au premier démarrage ──────────────────────
# Historique : ces trois comptes étaient créés avec des mots de passe ÉCRITS EN
# DUR dans ce fichier (donc connus de quiconque a le code). Sur un serveur
# exposé, c'était une porte d'entrée super_admin/admin ouverte à tous.
#
# Désormais :
#   - le mot de passe initial vient d'une variable d'environnement
#     CREDITSCORE_INITIAL_PASSWORD_<NOM> (12 caractères minimum) ;
#   - en production, s'il manque, le démarrage est REFUSÉ (rien n'est créé) ;
#   - en développement, un mot de passe aléatoire est généré et rangé dans
#     data/.dev_initial_passwords (lisible par vous seul) ;
#   - les anciens mots de passe en dur ne sont conservés QUE pour détecter les
#     bases déjà créées avec eux (verifier_mots_de_passe_par_defaut).
ADMIN_PASSWORD_MIN_LENGTH = 12
_ANCIENS_MOTS_DE_PASSE_PAR_DEFAUT = {"NDAPPA": "AncienMotDePasse1!", "aisatou": "AncienMotDePasse2!", "superbe": "AncienMotDePasse3!"}
_DEV_INITIAL_PASSWORDS_FILE = DATA_DIR / ".dev_initial_passwords"


class ConfigurationError(RuntimeError):
    """Configuration de sécurité invalide : l'application refuse de démarrer."""


def valider_mot_de_passe_admin(mot_de_passe: str, username: str = "") -> str | None:
    """Retourne un message d'erreur si le mot de passe est trop faible pour un
    compte administrateur, sinon None."""
    if len(mot_de_passe) < ADMIN_PASSWORD_MIN_LENGTH:
        return f"Le mot de passe administrateur doit contenir au moins {ADMIN_PASSWORD_MIN_LENGTH} caractères."
    if mot_de_passe in _ANCIENS_MOTS_DE_PASSE_PAR_DEFAUT.values():
        return "Ce mot de passe est un ancien mot de passe par défaut, publiquement connu."
    if username and username.lower() in mot_de_passe.lower():
        return "Le mot de passe ne doit pas contenir le nom d'utilisateur."
    return None


def _mot_de_passe_initial(username: str) -> str:
    """Mot de passe à donner à un compte admin créé au premier démarrage."""
    variable = f"CREDITSCORE_INITIAL_PASSWORD_{username.upper()}"
    valeur = os.environ.get(variable)
    if valeur:
        erreur = valider_mot_de_passe_admin(valeur, username)
        if erreur:
            raise ConfigurationError(f"{variable} refusée : {erreur}")
        return valeur
    if IS_PROD:
        raise ConfigurationError(
            f"Le compte '{username}' doit être créé mais {variable} n'est pas définie. "
            f"Définissez-la (12 caractères minimum, jamais dans le code) avant de démarrer "
            f"en production.")
    # Développement : mot de passe aléatoire persisté localement.
    existants = {}
    if _DEV_INITIAL_PASSWORDS_FILE.exists():
        for ligne in _DEV_INITIAL_PASSWORDS_FILE.read_text().splitlines():
            if ":" in ligne:
                nom, _, pwd = ligne.partition(":")
                existants[nom] = pwd
    if username not in existants:
        existants[username] = secrets.token_urlsafe(12)
        _DEV_INITIAL_PASSWORDS_FILE.write_text(
            "".join(f"{n}:{p}\n" for n, p in existants.items()))
        try:
            os.chmod(_DEV_INITIAL_PASSWORDS_FILE, 0o600)
        except OSError:
            pass
        logger.warning(
            f"Compte '{username}' créé avec un mot de passe aléatoire de DÉVELOPPEMENT, "
            f"lisible dans {_DEV_INITIAL_PASSWORDS_FILE}. En production, définissez {variable}.")
    return existants[username]


def verifier_mots_de_passe_par_defaut() -> list:
    """Liste les comptes qui ont ENCORE leur ancien mot de passe en dur (base
    créée avant ce correctif). En production, c'est une erreur bloquante ; en
    développement, un avertissement. Corriger avec reset_admin_password.py."""
    conn = get_connection()
    try:
        vulnerables = []
        for username, ancien in _ANCIENS_MOTS_DE_PASSE_PAR_DEFAUT.items():
            row = conn.execute("SELECT password_hash FROM users WHERE username=?", (username,)).fetchone()
            if row and verify_password(ancien, row["password_hash"]):
                vulnerables.append(username)
    finally:
        conn.close()
    if vulnerables:
        message = (f"Comptes avec un mot de passe par défaut publiquement connu : {', '.join(vulnerables)}. "
                   f"Changez-les : python reset_admin_password.py <compte>")
        if IS_PROD:
            raise ConfigurationError(message + " — démarrage refusé en production.")
        logger.warning("⚠ " + message)
    return vulnerables


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"{salt}:{key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, key_hex = stored.split(":")
        key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
        return hmac.compare_digest(key.hex(), key_hex)
    except Exception:
        return False


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def init_database():
    conn = get_connection()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE,
            role TEXT DEFAULT 'agent',
            is_active INTEGER DEFAULT 1,
            failed_attempts INTEGER DEFAULT 0,
            locked_until TEXT,
            last_login TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_code TEXT UNIQUE NOT NULL,
            nom TEXT NOT NULL,
            prenom TEXT NOT NULL,
            telephone TEXT UNIQUE NOT NULL,
            cni TEXT UNIQUE,
            date_naissance TEXT,
            ville TEXT,
            quartier TEXT,
            profession TEXT,
            operateur TEXT,
            numero_momo TEXT,
            anciennete_mois INTEGER DEFAULT 0,
            statut TEXT DEFAULT 'actif',
            score_actuel INTEGER DEFAULT 0,
            user_id INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER,
            FOREIGN KEY(created_by) REFERENCES users(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER NOT NULL,
            type_transaction TEXT NOT NULL,
            montant REAL NOT NULL,
            solde_apres REAL,
            operateur TEXT,
            reference TEXT UNIQUE,
            description TEXT,
            date_transaction TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(client_id) REFERENCES clients(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS credit_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER NOT NULL,
            score INTEGER NOT NULL,
            categorie TEXT NOT NULL,
            plafond_credit REAL,
            taux_interet REAL,
            details_json TEXT,
            rapport_genere INTEGER DEFAULT 0,
            rapport_path TEXT,
            modele_version TEXT DEFAULT '1.0',
            calcule_par INTEGER,
            calcule_le TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(client_id) REFERENCES clients(id),
            FOREIGN KEY(calcule_par) REFERENCES users(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS demandes_credit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER NOT NULL,
            montant_demande REAL NOT NULL,
            duree_mois INTEGER NOT NULL,
            motif TEXT,
            score_id INTEGER,
            statut TEXT DEFAULT 'en_attente',
            decision_par INTEGER,
            decision_le TEXT,
            commentaire TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(client_id) REFERENCES clients(id),
            FOREIGN KEY(score_id) REFERENCES credit_scores(id)
        )
    """)

    # Messages client -> admin (demande de rapport)
    c.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            expediteur_id INTEGER NOT NULL,
            destinataire_id INTEGER,
            client_id INTEGER,
            sujet TEXT,
            contenu TEXT NOT NULL,
            type_message TEXT DEFAULT 'demande_rapport',
            lu INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(expediteur_id) REFERENCES users(id),
            FOREIGN KEY(client_id) REFERENCES clients(id)
        )
    """)

    # Partenaires (banques/IMF)
    c.execute("""
        CREATE TABLE IF NOT EXISTS partenaires (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            nom_institution TEXT NOT NULL,
            type_institution TEXT DEFAULT 'banque',
            adresse TEXT,
            contact_principal TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # Clients d'un partenaire (ayant reçu un prêt)
    c.execute("""
        CREATE TABLE IF NOT EXISTS partenaire_clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            partenaire_id INTEGER NOT NULL,
            client_id INTEGER NOT NULL,
            montant_pret REAL,
            date_pret TEXT,
            statut_pret TEXT DEFAULT 'en_cours',
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(partenaire_id, client_id),
            FOREIGN KEY(partenaire_id) REFERENCES partenaires(id),
            FOREIGN KEY(client_id) REFERENCES clients(id)
        )
    """)

    # ── Commerçants / Vendeurs (auto-inscription) ──
    # Un commerçant est un compte utilisateur (role='commercant') lié à une
    # fiche 'clients' (pour bénéficier du même moteur de scoring basé sur
    # l'historique de transactions dépôt/retrait) et à une fiche métier
    # décrivant son commerce, utilisée pour ses demandes de financement de
    # stock/articles auprès des partenaires (banques, IMF, coopératives).
    c.execute("""
        CREATE TABLE IF NOT EXISTS commercants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            client_id INTEGER UNIQUE NOT NULL,
            nom_commerce TEXT NOT NULL,
            secteur_activite TEXT,
            type_articles TEXT,
            ville TEXT,
            quartier TEXT,
            region TEXT,
            departement TEXT,
            arrondissement TEXT,
            numero_marchand TEXT,
            montant_stock_estime REAL DEFAULT 0,
            objectif_financement TEXT,
            photo_profil TEXT,
            cni_recto TEXT,
            cni_verso TEXT,
            temoin1_nom TEXT,
            temoin1_cni_recto TEXT,
            temoin1_cni_verso TEXT,
            temoin2_nom TEXT,
            temoin2_cni_recto TEXT,
            temoin2_cni_verso TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(client_id) REFERENCES clients(id)
        )
    """)

    # Notifications partenaires (admin -> partenaire)
    c.execute("""
        CREATE TABLE IF NOT EXISTS notifications_partenaire (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            partenaire_id INTEGER NOT NULL,
            client_id INTEGER NOT NULL,
            admin_id INTEGER NOT NULL,
            titre TEXT NOT NULL,
            contenu TEXT NOT NULL,
            type_alerte TEXT DEFAULT 'info',
            lu INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(partenaire_id) REFERENCES partenaires(id),
            FOREIGN KEY(client_id) REFERENCES clients(id),
            FOREIGN KEY(admin_id) REFERENCES users(id)
        )
    """)

    # Messagerie (agents <-> fournisseurs <-> administrateur du système).
    # destinataire_id est nul lorsque le message est adressé au rôle
    # 'admin' en général (n'importe quel administrateur peut répondre) ;
    # sinon il cible un utilisateur précis (ex: un fournisseur donné).
    c.execute("""
        CREATE TABLE IF NOT EXISTS messagerie (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            expediteur_id INTEGER NOT NULL,
            destinataire_id INTEGER,
            destinataire_role TEXT,
            sujet TEXT,
            contenu TEXT NOT NULL,
            lu INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(expediteur_id) REFERENCES users(id),
            FOREIGN KEY(destinataire_id) REFERENCES users(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action TEXT NOT NULL,
            table_cible TEXT,
            record_id INTEGER,
            details TEXT,
            ip_address TEXT,
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token TEXT UNIQUE NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # ── Migration: ajouter colonnes rapport_genere / rapport_path si absentes ──
    c.execute("PRAGMA table_info(credit_scores)")
    cs_cols = [row[1] for row in c.fetchall()]
    if "rapport_genere" not in cs_cols:
        c.execute("ALTER TABLE credit_scores ADD COLUMN rapport_genere INTEGER DEFAULT 0")
        logger.info("Colonne rapport_genere ajoutée à credit_scores.")
    if "rapport_path" not in cs_cols:
        c.execute("ALTER TABLE credit_scores ADD COLUMN rapport_path TEXT")
        logger.info("Colonne rapport_path ajoutée à credit_scores.")

    # ── Migration: ajouter colonne photo_profil dans clients si absente ──
    c.execute("PRAGMA table_info(clients)")
    cl_cols2 = [row[1] for row in c.fetchall()]
    if "photo_profil" not in cl_cols2:
        c.execute("ALTER TABLE clients ADD COLUMN photo_profil TEXT")
        logger.info("Colonne photo_profil ajoutée à clients.")

    # ── Migration: ajouter colonne user_id dans clients si absente ──
    c.execute("PRAGMA table_info(clients)")
    cl_cols = [row[1] for row in c.fetchall()]
    if "user_id" not in cl_cols:
        c.execute("ALTER TABLE clients ADD COLUMN user_id INTEGER REFERENCES users(id)")
        logger.info("Colonne user_id ajoutée à clients.")

    # ── Migration: colonnes 'demandes de financement commerçant' dans demandes_credit ──
    # type_demande distingue un prêt classique ('pret') d'une demande de
    # financement pour élargir le stock d'articles d'un commerçant
    # ('financement_stock'). articles_a_financer décrit les articles/le
    # stock que le commerçant souhaite financer, et partenaire_id permet de
    # cibler une institution précise (optionnel).
    c.execute("PRAGMA table_info(demandes_credit)")
    dc_cols = [row[1] for row in c.fetchall()]
    if "type_demande" not in dc_cols:
        c.execute("ALTER TABLE demandes_credit ADD COLUMN type_demande TEXT DEFAULT 'pret'")
        logger.info("Colonne type_demande ajoutée à demandes_credit.")
    if "articles_a_financer" not in dc_cols:
        c.execute("ALTER TABLE demandes_credit ADD COLUMN articles_a_financer TEXT")
        logger.info("Colonne articles_a_financer ajoutée à demandes_credit.")
    if "partenaire_id" not in dc_cols:
        c.execute("ALTER TABLE demandes_credit ADD COLUMN partenaire_id INTEGER REFERENCES partenaires(id)")
        logger.info("Colonne partenaire_id ajoutée à demandes_credit.")

    # ── Migration: distinguer les deux types de fournisseurs ──
    # 'agents' = fournit du crédit électronique aux agents commerciaux
    # (Orange/MTN...) ; 'commercants' = institution financière (banque, IMF,
    # coopérative) qui finance les commerçants souhaitant étendre leurs
    # ventes. operateur_fournis ne s'applique qu'au type 'agents'.
    c.execute("PRAGMA table_info(partenaires)")
    part_cols = [row[1] for row in c.fetchall()]
    if "type_fournisseur" not in part_cols:
        c.execute("ALTER TABLE partenaires ADD COLUMN type_fournisseur TEXT DEFAULT 'commercants'")
        logger.info("Colonne type_fournisseur ajoutée à partenaires.")
    if "operateur_fournis" not in part_cols:
        c.execute("ALTER TABLE partenaires ADD COLUMN operateur_fournis TEXT")
        logger.info("Colonne operateur_fournis ajoutée à partenaires.")

    # ── Migration: subdivision géographique des fournisseurs d'agents ──
    # Un fournisseur d'agents commerciaux (type_fournisseur='agents') est
    # rattaché à UN département parmi les 58 départements du Cameroun,
    # choisi par l'administrateur lors de son ajout. Ne s'applique pas au
    # type 'commercants'.
    if "departement" not in part_cols:
        c.execute("ALTER TABLE partenaires ADD COLUMN departement TEXT")
        logger.info("Colonne departement ajoutée à partenaires.")

    # ── Migration: découpage administratif + photo de profil des commerçants ──
    # Permet de rattacher un commerçant à une région/département/arrondissement
    # (comme pour les agents et fournisseurs) et de lui associer une photo de
    # profil téléversée lors de la création de son compte.
    c.execute("PRAGMA table_info(commercants)")
    com_cols = [row[1] for row in c.fetchall()]
    if "region" not in com_cols:
        c.execute("ALTER TABLE commercants ADD COLUMN region TEXT")
        logger.info("Colonne region ajoutée à commercants.")
    if "departement" not in com_cols:
        c.execute("ALTER TABLE commercants ADD COLUMN departement TEXT")
        logger.info("Colonne departement ajoutée à commercants.")
    if "arrondissement" not in com_cols:
        c.execute("ALTER TABLE commercants ADD COLUMN arrondissement TEXT")
        logger.info("Colonne arrondissement ajoutée à commercants.")
    if "photo_profil" not in com_cols:
        c.execute("ALTER TABLE commercants ADD COLUMN photo_profil TEXT")
        logger.info("Colonne photo_profil ajoutée à commercants.")

    # ── Migration: pièces d'identité (CNI) du commerçant et de ses témoins ──
    # Photos recto/verso téléversées à l'inscription et vérifiées par
    # l'algorithme de vision par ordinateur (voir id_vision.py) avant
    # enregistrement, pour fiabiliser les dossiers de financement.
    colonnes_pieces_identite = [
        "cni_recto", "cni_verso",
        "temoin1_nom", "temoin1_cni_recto", "temoin1_cni_verso",
        "temoin2_nom", "temoin2_cni_recto", "temoin2_cni_verso",
    ]
    for colonne in colonnes_pieces_identite:
        if colonne not in com_cols:
            c.execute(f"ALTER TABLE commercants ADD COLUMN {colonne} TEXT")
            logger.info(f"Colonne {colonne} ajoutée à commercants.")

    # ── Migration: autorisation d'accès aux messages de transaction ──
    # Consentement de l'agent (demandé à l'inscription) pour exploiter ses
    # messages de transaction (SMS Mobile Money) et alimenter automatiquement
    # son suivi de stock/ventes hebdomadaire.
    c.execute("PRAGMA table_info(users)")
    users_cols = [row[1] for row in c.fetchall()]
    if "autorisation_acces_messages" not in users_cols:
        c.execute("ALTER TABLE users ADD COLUMN autorisation_acces_messages INTEGER DEFAULT 0")
        logger.info("Colonne autorisation_acces_messages ajoutée à users.")

    # ── Supprimer l'ancien admin et créer NDAPPA (portail super_admin) ──
    c.execute("SELECT COUNT(*) FROM users WHERE username='NDAPPA'")
    if c.fetchone()[0] == 0:
        try:
            _pwd_ndappa = _mot_de_passe_initial("NDAPPA")   # avant toute modification de la base
        except ConfigurationError:
            conn.rollback()
            conn.close()
            raise
        # Récupérer l'id de l'ancien admin 'admin' s'il existe
        c.execute("SELECT id FROM users WHERE username='admin'")
        old_admin = c.fetchone()
        if old_admin:
            old_id = old_admin[0]
            c.execute("DELETE FROM sessions WHERE user_id=?", (old_id,))
            c.execute("DELETE FROM audit_logs WHERE user_id=?", (old_id,))
            c.execute("DELETE FROM notifications_partenaire WHERE admin_id=?", (old_id,))
            c.execute("UPDATE clients SET created_by=NULL WHERE created_by=?", (old_id,))
            c.execute("PRAGMA table_info(clients)")
            cols = [row[1] for row in c.fetchall()]
            if "user_id" in cols:
                c.execute("UPDATE clients SET user_id=NULL WHERE user_id=?", (old_id,))
            c.execute("UPDATE credit_scores SET calcule_par=NULL WHERE calcule_par=?", (old_id,))
            c.execute("UPDATE partenaires SET created_by=NULL WHERE created_by=?", (old_id,))
            c.execute("UPDATE messages SET expediteur_id=NULL WHERE expediteur_id=?", (old_id,))
            c.execute("DELETE FROM partenaires WHERE user_id=?", (old_id,))
            c.execute("DELETE FROM users WHERE id=?", (old_id,))
        # NDAPPA = portail d'entrée des administrateurs (rôle super_admin)
        # On libère l'email sup@gmail.com s'il est pris par un autre compte
        c.execute("UPDATE users SET email=NULL WHERE email='sup@gmail.com'")
        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role)
            VALUES (?, ?, ?, ?, ?)
        """, ("NDAPPA", hash_password(_pwd_ndappa), "Ndappa Kampete",
              "ndappa@creditscore.cm", "super_admin"))
        logger.info("Compte portail NDAPPA (super_admin) créé.")

    # ── Créer le compte admin système (aisatou) si absent ──
    c.execute("SELECT COUNT(*) FROM users WHERE username='aisatou'")
    if c.fetchone()[0] == 0:
        try:
            _pwd_aisatou = _mot_de_passe_initial("aisatou")
        except ConfigurationError:
            conn.rollback()
            conn.close()
            raise
        c.execute("UPDATE users SET email=NULL WHERE email='aisatou@gmail.com'")
        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role)
            VALUES (?, ?, ?, ?, ?)
        """, ("aisatou", hash_password(_pwd_aisatou), "Aisatou Administrateur",
              "aisatou@gmail.com", "admin"))
        logger.info("Compte admin système aisatou créé.")

    # ── Créer le compte utilisateur de l'admin (superbe) si absent ──
    c.execute("SELECT COUNT(*) FROM users WHERE username='superbe'")
    if c.fetchone()[0] == 0:
        try:
            _pwd_superbe = _mot_de_passe_initial("superbe")
        except ConfigurationError:
            conn.rollback()
            conn.close()
            raise
        c.execute("UPDATE users SET email=NULL WHERE email='sup@gmail.com'")
        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role)
            VALUES (?, ?, ?, ?, ?)
        """, ("superbe", hash_password(_pwd_superbe), "Superbe (Admin en mode Utilisateur)",
              "sup@gmail.com", "admin_user"))
        logger.info("Compte admin_user superbe créé.")

    conn.commit()
    conn.close()
    logger.info("Base de données initialisée avec succès.")
    # Migration automatique des nouvelles colonnes
    migrate_add_repayment_date()
    migrate_add_consentement()
    verifier_mots_de_passe_par_defaut()


# ─── Authentification ────────────────────────────────────────────────────────

def authenticate_user(username: str, password: str) -> dict | None:
    """Authentifie par username OU par email (le champ username peut contenir un email).

    NOTE SÉCURITÉ (corrigé) : la version précédente faisait un `return` direct
    dans les branches d'échec, à l'intérieur du bloc try/finally. En Python,
    un `return` dans un `try` déclenche le `finally` PUIS sort immédiatement
    de la fonction : le code de `log_audit()` placé après le bloc try/finally
    n'était donc JAMAIS exécuté pour un utilisateur inconnu ou un mauvais mot
    de passe. Les tentatives d'intrusion n'étaient pas journalisées. On utilise
    maintenant un point de sortie unique (variables result/uid/uname/audit_*)
    pour garantir que log_audit() est toujours appelé, quel que soit le cas.
    """
    conn = get_connection()
    result = None
    uid = None
    uname = username
    audit_action = None
    audit_details = None
    try:
        c = conn.cursor()
        # Cherche d'abord par username, sinon par email
        c.execute("SELECT * FROM users WHERE username=? AND is_active=1", (username,))
        user = c.fetchone()
        if not user:
            c.execute("SELECT * FROM users WHERE email=? AND is_active=1", (username,))
            user = c.fetchone()

        if not user:
            audit_action = "LOGIN_FAILED"
            audit_details = f"Utilisateur inconnu: {uname}"

        elif user["locked_until"] and datetime.now() < datetime.fromisoformat(user["locked_until"]):
            lock_time = datetime.fromisoformat(user["locked_until"])
            result = {"error": "locked", "until": lock_time.strftime("%H:%M")}
            uid = user["id"]
            audit_action = "LOGIN_BLOCKED"
            audit_details = "Compte verrouillé (trop de tentatives)"

        elif not verify_password(password, user["password_hash"]):
            attempts = user["failed_attempts"] + 1
            locked_until = None
            if attempts >= MAX_LOGIN_ATTEMPTS:
                locked_until = (datetime.now() + timedelta(minutes=LOCKOUT_DURATION_MIN)).isoformat()
            c.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                      (attempts, locked_until, user["id"]))
            conn.commit()
            uid = user["id"]
            audit_action = "LOGIN_FAILED"
            audit_details = f"Mot de passe incorrect (tentative {attempts}/{MAX_LOGIN_ATTEMPTS})"

        else:
            token = generate_token()
            expires = (datetime.now() + timedelta(hours=8)).isoformat()
            c.execute("UPDATE users SET failed_attempts=0, locked_until=NULL, last_login=? WHERE id=?",
                      (datetime.now().isoformat(), user["id"]))
            c.execute("INSERT INTO sessions (user_id, token, expires_at) VALUES (?,?,?)",
                      (user["id"], token, expires))
            conn.commit()

            partenaire_info = None
            if user["role"] == "partenaire":
                c.execute("SELECT * FROM partenaires WHERE user_id=?", (user["id"],))
                p = c.fetchone()
                if p:
                    partenaire_info = dict(p)

            client_id = None
            if user["role"] in ("client_user", "admin_user"):
                c.execute("SELECT id FROM clients WHERE user_id=?", (user["id"],))
                cl = c.fetchone()
                if cl:
                    client_id = cl["id"]

            result = {
                "id": user["id"], "username": user["username"],
                "full_name": user["full_name"], "role": user["role"],
                "token": token, "partenaire_info": partenaire_info,
                "client_id": client_id
            }
            uid = user["id"]
            audit_action = "LOGIN_SUCCESS"
    finally:
        conn.close()

    log_audit(uid, audit_action, details=audit_details)
    return result


def log_audit(user_id, action, table_cible=None, record_id=None, details=None):
    try:
        conn = get_connection()
        conn.execute("""
            INSERT INTO audit_logs (user_id, action, table_cible, record_id, details)
            VALUES (?,?,?,?,?)
        """, (user_id, action, table_cible, record_id, details))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Erreur log audit: {e}")


# ─── Sessions ────────────────────────────────────────────────────────────────
# NOTE SÉCURITÉ : jusqu'ici, un token était créé dans la table `sessions` à
# chaque connexion, mais rien ne le vérifiait ni ne le supprimait ensuite -
# ni à l'expiration (TOKEN_EXPIRY_HOURS n'était jamais appliqué), ni à la
# déconnexion (le bouton "Déconnexion" fermait juste la fenêtre). Les tokens
# n'avaient donc aucune utilité réelle de contrôle d'accès. Ces fonctions
# permettent de vérifier un token côté serveur et de le révoquer proprement.

def verify_session_token(token: str) -> dict | None:
    """Vérifie qu'un token existe et n'est pas expiré. Retourne les infos
    utilisateur associées, ou None si le token est invalide/expiré."""
    if not token:
        return None
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT s.expires_at, u.id, u.username, u.full_name, u.role, u.is_active
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token=?
        """, (token,))
        row = c.fetchone()
        if not row:
            return None
        if not row["is_active"]:
            return None
        if datetime.now() >= datetime.fromisoformat(row["expires_at"]):
            c.execute("DELETE FROM sessions WHERE token=?", (token,))
            conn.commit()
            return None
        return {"id": row["id"], "username": row["username"],
                "full_name": row["full_name"], "role": row["role"]}
    finally:
        conn.close()


def invalidate_session(token: str):
    """Supprime un token de session (à appeler explicitement à la déconnexion)."""
    if not token:
        return
    conn = get_connection()
    try:
        conn.execute("DELETE FROM sessions WHERE token=?", (token,))
        conn.commit()
    finally:
        conn.close()


def cleanup_expired_sessions():
    """Purge les sessions expirées. À appeler périodiquement (ex. au démarrage)."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (datetime.now().isoformat(),))
        n = c.rowcount
        conn.commit()
        if n:
            logger.info(f"{n} session(s) expirée(s) purgée(s).")
        return n
    finally:
        conn.close()


def backup_database():
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = DB_BACKUP_DIR / f"creditscore_backup_{ts}.db"
    shutil.copy2(str(DB_PATH), str(dest))
    logger.info(f"Backup créé: {dest}")
    return str(dest)


# ─── CRUD Clients ────────────────────────────────────────────────────────────

def generate_client_code():
    with get_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM clients")
        n = c.fetchone()[0] + 1
    return f"CS{datetime.now().year}{n:05d}"


def add_client(data: dict, user_id: int) -> int:
    data = chiffrer_client_dict(data)  # chiffre cni + date_naissance avant stockage
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM clients")
        n = c.fetchone()[0] + 1
        code = f"CS{datetime.now().year}{n:05d}"
        c.execute("""
            INSERT INTO clients
            (client_code,nom,prenom,telephone,cni,date_naissance,ville,quartier,
             profession,operateur,numero_momo,anciennete_mois,photo_profil,created_by)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (code, data["nom"], data["prenom"], data["telephone"], data.get("cni"),
              data.get("date_naissance"), data.get("ville"), data.get("quartier"),
              data.get("profession"), data.get("operateur"), data.get("numero_momo"),
              data.get("anciennete_mois", 0), data.get("photo_profil"), user_id))
        client_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(user_id, "CLIENT_CREATED", "clients", client_id,
              f"Client: {data['nom']} {data['prenom']}")
    return client_id


def add_client_with_account(data: dict, admin_id: int) -> tuple:
    """Crée client + compte utilisateur (role=client_user). Retourne (client_id, user_id, username, password)."""
    username = data.get("username") or data["telephone"].replace("+", "").replace(" ", "")
    password = data.get("password") or data["telephone"][-6:]
    data = chiffrer_client_dict(data)  # chiffre cni + date_naissance avant stockage
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role, created_by)
            VALUES (?,?,?,?,?,?)
        """, (username, hash_password(password),
              f"{data['prenom']} {data['nom']}", data.get("email"), "client_user", admin_id))
        new_user_id = c.lastrowid
        c.execute("SELECT COUNT(*) FROM clients")
        n = c.fetchone()[0] + 1
        code = f"CS{datetime.now().year}{n:05d}"
        c.execute("""
            INSERT INTO clients
            (client_code,nom,prenom,telephone,cni,date_naissance,ville,quartier,
             profession,operateur,numero_momo,anciennete_mois,photo_profil,user_id,created_by)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (code, data["nom"], data["prenom"], data["telephone"], data.get("cni"),
              data.get("date_naissance"), data.get("ville"), data.get("quartier"),
              data.get("profession"), data.get("operateur"), data.get("numero_momo"),
              data.get("anciennete_mois", 0), data.get("photo_profil"), new_user_id, admin_id))
        client_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "CLIENT_WITH_ACCOUNT_CREATED", "clients", client_id,
              f"Client: {data['nom']} {data['prenom']} | Login: {username}")
    return client_id, new_user_id, username, password


def _validate_registration_common(username: str, password: str, email: str, c) -> str | None:
    """Validations partagées par les inscriptions agent/partenaire. Retourne un
    message d'erreur (str) si invalide, ou None si tout est correct."""
    if len(username) < 3:
        return "Le nom d'utilisateur doit contenir au moins 3 caractères."
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Le mot de passe doit contenir au moins {PASSWORD_MIN_LENGTH} caractères."
    if email and "@" not in email:
        return "Adresse e-mail invalide."
    c.execute("SELECT COUNT(*) FROM users WHERE username=?", (username,))
    if c.fetchone()[0] > 0:
        return "Ce nom d'utilisateur est déjà pris."
    if email:
        c.execute("SELECT COUNT(*) FROM users WHERE email=?", (email,))
        if c.fetchone()[0] > 0:
            return "Cette adresse e-mail est déjà utilisée."
    return None


def register_agent(username: str, password: str, full_name: str, operateur: str,
                    ville: str, quartier: str = None, email: str = None,
                    numero_commercial: str = None,
                    autorisation_acces_messages: bool = False) -> dict:
    """Auto-inscription d'un agent commercial (revendeur de crédit Orange/MTN).

    Crée uniquement le compte utilisateur (rôle='agent'). Le suivi de stock
    (agents_stock) est initialisé séparément par l'appelant via
    stock_database.creer_ou_maj_agent_stock, pour éviter toute dépendance
    circulaire entre database.py et stock_database.py.

    `autorisation_acces_messages` : consentement donné (ou non) par l'agent
    pour que l'application exploite ses messages de transaction (SMS Mobile
    Money) afin d'alimenter automatiquement son suivi hebdomadaire de stock
    et de ventes. Peut être accordé plus tard depuis son espace agent s'il
    ne le donne pas à l'inscription.

    Retourne :
        {"success": True, "user_id": int}
        {"success": False, "error": "message lisible"}
    """
    username = (username or "").strip()
    full_name = (full_name or "").strip()
    operateur = (operateur or "").strip()
    ville = (ville or "").strip()
    quartier = (quartier or "").strip() or None
    email = (email or "").strip() or None
    numero_commercial = (numero_commercial or "").strip() or None

    if not username or not password or not full_name or not operateur or not ville:
        return {"success": False, "error": "Veuillez remplir tous les champs obligatoires."}

    conn = get_connection()
    try:
        c = conn.cursor()
        err = _validate_registration_common(username, password, email, c)
        if err:
            return {"success": False, "error": err}

        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role, autorisation_acces_messages)
            VALUES (?, ?, ?, ?, 'agent', ?)
        """, (username, hash_password(password), full_name, email, 1 if autorisation_acces_messages else 0))
        new_user_id = c.lastrowid
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Erreur lors de l'inscription agent '{username}': {e}")
        return {"success": False, "error": "Une erreur est survenue lors de l'inscription."}
    finally:
        conn.close()

    log_audit(new_user_id, "REGISTER_AGENT_SUCCESS", "users", new_user_id,
              f"Nouveau compte agent auto-inscrit : {username}")
    return {"success": True, "user_id": new_user_id, "operateur": operateur,
            "ville": ville, "quartier": quartier, "numero_commercial": numero_commercial}


def definir_autorisation_acces_messages(user_id: int, autorisation: bool):
    """Change à tout moment le consentement d'un agent pour l'exploitation
    de ses messages de transaction (accordable/révocable depuis son espace)."""
    conn = get_connection()
    try:
        conn.execute("UPDATE users SET autorisation_acces_messages=? WHERE id=?",
                     (1 if autorisation else 0, user_id))
        conn.commit()
    finally:
        conn.close()


def register_partenaire(username: str, password: str, nom_institution: str,
                         contact_principal: str = None, type_institution: str = "banque",
                         adresse: str = None, email: str = None,
                         type_fournisseur: str = "commercants",
                         operateur_fournis: str = None,
                         departement: str = None) -> dict:
    """Auto-inscription d'un fournisseur. Deux profils possibles
    (`type_fournisseur`) :

    - 'agents' : fournit le crédit électronique (Mobile Money) aux agents
      commerciaux revendeurs (Orange/MTN/Les deux via `operateur_fournis`),
      rattaché à un `departement` (l'un des 58 départements du Cameroun) qui
      subdivise géographiquement les fournisseurs d'agents entre eux.
    - 'commercants' (défaut, comportement historique) : institution
      financière (banque, IMF, coopérative) qui finance les commerçants
      souhaitant étendre leurs ventes (vendeurs d'articles autres que le
      crédit Mobile Money — vêtements, etc.). `departement` ne s'applique
      pas à ce profil.

    Crée le compte utilisateur (rôle='partenaire') et sa fiche dans la
    table partenaires.

    Retourne :
        {"success": True, "user_id": int, "partenaire_id": int}
        {"success": False, "error": "message lisible"}
    """
    username = (username or "").strip()
    nom_institution = (nom_institution or "").strip()
    contact_principal = (contact_principal or "").strip() or None
    adresse = (adresse or "").strip() or None
    email = (email or "").strip() or None
    type_fournisseur = (type_fournisseur or "commercants").strip() or "commercants"
    operateur_fournis = (operateur_fournis or "").strip() or None
    departement = (departement or "").strip() or None
    if type_fournisseur != "agents":
        departement = None

    if not username or not password or not nom_institution:
        return {"success": False, "error": "Veuillez remplir tous les champs obligatoires."}
    if type_fournisseur == "agents" and not departement:
        return {"success": False, "error": "Veuillez choisir le département de ce fournisseur d'agents commerciaux."}

    conn = get_connection()
    try:
        c = conn.cursor()
        err = _validate_registration_common(username, password, email, c)
        if err:
            return {"success": False, "error": err}

        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role)
            VALUES (?, ?, ?, ?, 'partenaire')
        """, (username, hash_password(password), nom_institution, email))
        new_user_id = c.lastrowid

        c.execute("""
            INSERT INTO partenaires (user_id, nom_institution, type_institution, adresse,
                                      contact_principal, type_fournisseur, operateur_fournis,
                                      departement)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (new_user_id, nom_institution, type_institution, adresse, contact_principal,
              type_fournisseur, operateur_fournis, departement))
        partenaire_id = c.lastrowid
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Erreur lors de l'inscription partenaire '{username}': {e}")
        return {"success": False, "error": "Une erreur est survenue lors de l'inscription."}
    finally:
        conn.close()

    log_audit(new_user_id, "REGISTER_PARTENAIRE_SUCCESS", "partenaires", partenaire_id,
              f"Nouveau compte partenaire auto-inscrit : {username} ({nom_institution}, "
              f"type={type_fournisseur}, departement={departement})")
    return {"success": True, "user_id": new_user_id, "partenaire_id": partenaire_id,
            "type_fournisseur": type_fournisseur}


def register_commercant(username: str, password: str, full_name: str, nom_commerce: str,
                         ville: str, secteur_activite: str = None, type_articles: str = None,
                         quartier: str = None, telephone: str = None, email: str = None,
                         numero_marchand: str = None, objectif_financement: str = None,
                         region: str = None, departement: str = None, arrondissement: str = None,
                         photo_profil: str = None, cni_recto: str = None, cni_verso: str = None,
                         temoin1_nom: str = None, temoin1_cni_recto: str = None,
                         temoin1_cni_verso: str = None, temoin2_nom: str = None,
                         temoin2_cni_recto: str = None, temoin2_cni_verso: str = None) -> dict:
    """Auto-inscription d'un commerçant / vendeur qui cherche un financement
    auprès des banques (partenaires) pour élargir ses articles (stock de
    marchandises), sur la base de l'historique de ses transactions
    (dépôts/retraits qu'il effectue régulièrement).

    Crée en une seule opération :
      - un compte utilisateur (rôle='commercant') ;
      - une fiche 'clients' pour lui, afin de réutiliser tel quel le moteur
        de scoring IA existant (basé sur les dépôts/retraits) ;
      - une fiche 'commercants' avec les informations de son commerce, qui
        sert de base aux demandes de financement adressées aux partenaires.

    Retourne :
        {"success": True, "user_id": int, "client_id": int, "commercant_id": int}
        {"success": False, "error": "message lisible"}
    """
    username = (username or "").strip()
    full_name = (full_name or "").strip()
    nom_commerce = (nom_commerce or "").strip()
    ville = (ville or "").strip()
    secteur_activite = (secteur_activite or "").strip() or None
    type_articles = (type_articles or "").strip() or None
    quartier = (quartier or "").strip() or None
    telephone = (telephone or "").strip() or None
    email = (email or "").strip() or None
    numero_marchand = (numero_marchand or "").strip() or None
    objectif_financement = (objectif_financement or "").strip() or None
    region = (region or "").strip() or None
    departement = (departement or "").strip() or None
    arrondissement = (arrondissement or "").strip() or None
    photo_profil = (photo_profil or "").strip() or None
    cni_recto = (cni_recto or "").strip() or None
    cni_verso = (cni_verso or "").strip() or None
    temoin1_nom = (temoin1_nom or "").strip() or None
    temoin1_cni_recto = (temoin1_cni_recto or "").strip() or None
    temoin1_cni_verso = (temoin1_cni_verso or "").strip() or None
    temoin2_nom = (temoin2_nom or "").strip() or None
    temoin2_cni_recto = (temoin2_cni_recto or "").strip() or None
    temoin2_cni_verso = (temoin2_cni_verso or "").strip() or None

    if not username or not password or not full_name or not nom_commerce or not ville:
        return {"success": False, "error": "Veuillez remplir tous les champs obligatoires."}
    if not cni_recto or not cni_verso:
        return {"success": False,
                "error": "Veuillez charger le recto et le verso de votre CNI."}
    # Un seul témoin est obligatoire par commerçant (NB_TEMOINS_REQUIS=1
    # dans config.py). Le second jeu de champs (temoin2_*) est conservé
    # dans le schéma pour rester compatible avec un besoin futur d'un
    # deuxième témoin, mais n'est plus exigé ici.
    if not all([temoin1_nom, temoin1_cni_recto, temoin1_cni_verso]):
        return {"success": False,
                "error": "Veuillez renseigner votre témoin avec sa CNI recto/verso."}

    conn = get_connection()
    try:
        c = conn.cursor()
        err = _validate_registration_common(username, password, email, c)
        if err:
            return {"success": False, "error": err}

        if telephone:
            c.execute("SELECT COUNT(*) FROM clients WHERE telephone=?", (telephone,))
            if c.fetchone()[0] > 0:
                return {"success": False, "error": "Ce numéro de téléphone est déjà utilisé."}

        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role)
            VALUES (?, ?, ?, ?, 'commercant')
        """, (username, hash_password(password), full_name, email))
        new_user_id = c.lastrowid

        # Fiche client (support du scoring par historique dépôt/retrait).
        client_code = generate_client_code()
        nom_parts = full_name.split(" ", 1)
        prenom = nom_parts[0] if nom_parts else full_name
        nom = nom_parts[1] if len(nom_parts) > 1 else nom_commerce
        telephone_client = telephone or f"NA-{secrets.token_hex(4)}"
        c.execute("""
            INSERT INTO clients (client_code, nom, prenom, telephone, ville, quartier,
                                  profession, numero_momo, user_id, created_by, photo_profil)
            VALUES (?, ?, ?, ?, ?, ?, 'Commerçant(e)', ?, ?, ?, ?)
        """, (client_code, nom, prenom, telephone_client, ville, quartier,
              numero_marchand, new_user_id, new_user_id, photo_profil))
        new_client_id = c.lastrowid

        c.execute("""
            INSERT INTO commercants (user_id, client_id, nom_commerce, secteur_activite,
                                      type_articles, ville, quartier, region, departement,
                                      arrondissement, numero_marchand, objectif_financement,
                                      photo_profil, cni_recto, cni_verso,
                                      temoin1_nom, temoin1_cni_recto, temoin1_cni_verso,
                                      temoin2_nom, temoin2_cni_recto, temoin2_cni_verso)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (new_user_id, new_client_id, nom_commerce, secteur_activite, type_articles,
              ville, quartier, region, departement, arrondissement, numero_marchand,
              objectif_financement, photo_profil, cni_recto, cni_verso,
              temoin1_nom, temoin1_cni_recto, temoin1_cni_verso,
              temoin2_nom, temoin2_cni_recto, temoin2_cni_verso))
        commercant_id = c.lastrowid
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Erreur lors de l'inscription commerçant '{username}': {e}")
        return {"success": False, "error": "Une erreur est survenue lors de l'inscription."}
    finally:
        conn.close()

    log_audit(new_user_id, "REGISTER_COMMERCANT_SUCCESS", "commercants", commercant_id,
              f"Nouveau compte commerçant auto-inscrit : {username} ({nom_commerce})")
    return {"success": True, "user_id": new_user_id, "client_id": new_client_id,
            "commercant_id": commercant_id}


def get_commercant_by_user_id(user_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM commercants WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def get_commercant_by_id(commercant_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM commercants WHERE id=?", (commercant_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def update_commercant_piece_identite(commercant_id: int, colonne: str, reference: str) -> str | None:
    """Remplace la référence d'une pièce d'identité (voir pieces_identite.py) et
    retourne l'ANCIENNE référence, pour que l'appelant supprime l'ancien
    fichier une fois la base à jour. `colonne` est validée contre une liste
    blanche : elle est injectée dans le SQL, elle ne doit jamais venir
    telle quelle d'un client."""
    from pieces_identite import COLONNES  # import différé : évite de charger OpenCV/Pillow avec la base
    if colonne not in COLONNES:
        raise ValueError(f"Colonne de pièce d'identité inconnue: {colonne!r}")
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute(f"SELECT {colonne} FROM commercants WHERE id=?", (commercant_id,))
        row = c.fetchone()
        if row is None:
            raise ValueError(f"Commerçant {commercant_id} introuvable")
        ancienne = row[0]
        c.execute(f"UPDATE commercants SET {colonne}=? WHERE id=?", (reference, commercant_id))
        conn.commit()
        return ancienne
    finally:
        conn.close()


def get_commercant_by_client_id(client_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM commercants WHERE client_id=?", (client_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_commercants(search: str = "") -> list:
    conn = get_connection()
    c = conn.cursor()
    if search:
        c.execute("""
            SELECT co.*, cl.nom, cl.prenom, cl.telephone, cl.score_actuel, cl.client_code
            FROM commercants co JOIN clients cl ON cl.id = co.client_id
            WHERE co.nom_commerce LIKE ? OR cl.nom LIKE ? OR cl.prenom LIKE ?
            ORDER BY co.created_at DESC
        """, (f"%{search}%",)*3)
    else:
        c.execute("""
            SELECT co.*, cl.nom, cl.prenom, cl.telephone, cl.score_actuel, cl.client_code
            FROM commercants co JOIN clients cl ON cl.id = co.client_id
            ORDER BY co.created_at DESC
        """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ─── Demandes de financement (crédit classique OU élargissement de stock) ────

def create_demande_financement(client_id: int, montant_demande: float, duree_mois: int,
                                motif: str = None, articles_a_financer: str = None,
                                score_id: int = None, partenaire_id: int = None,
                                type_demande: str = "financement_stock") -> int:
    """Crée une demande de financement. Pour un commerçant qui souhaite
    élargir ses articles (stock de marchandises), `type_demande` reste
    'financement_stock' et `articles_a_financer` décrit les articles visés.
    Retourne l'id de la demande créée."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO demandes_credit (client_id, montant_demande, duree_mois, motif,
                                          score_id, statut, type_demande, articles_a_financer,
                                          partenaire_id)
            VALUES (?, ?, ?, ?, ?, 'en_attente', ?, ?, ?)
        """, (client_id, montant_demande, duree_mois, motif, score_id,
              type_demande, articles_a_financer, partenaire_id))
        demande_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(None, "DEMANDE_FINANCEMENT_CREEE", "demandes_credit", demande_id,
              f"Demande ({type_demande}) de {montant_demande:,.0f} FCFA pour client_id={client_id}")
    return demande_id


def get_demandes_credit_by_client(client_id: int) -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT dc.*, p.nom_institution AS fournisseur_choisi
        FROM demandes_credit dc
        LEFT JOIN partenaires p ON p.id = dc.partenaire_id
        WHERE dc.client_id=? ORDER BY dc.created_at DESC
    """, (client_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_demandes_financement(statut: str = None, type_demande: str = "financement_stock",
                              partenaire_id: int = None) -> list:
    """Liste les demandes de financement (par défaut : demandes d'élargissement
    de stock des commerçants), avec les infos du commerçant et du client
    associés — utilisé par l'espace Partenaire pour instruire les dossiers.

    partenaire_id : si fourni, ne renvoie que les demandes adressées à ce
    fournisseur précis (le commerçant l'a choisi à l'envoi), plus les
    demandes historiques sans fournisseur choisi (créées avant l'ajout de
    ce choix, pour ne rien faire disparaître). Sans ce filtre, renvoie
    toutes les demandes (utilisé côté admin)."""
    conn = get_connection()
    c = conn.cursor()
    query = """
        SELECT dc.*, cl.nom, cl.prenom, cl.telephone, cl.score_actuel, cl.client_code,
               co.nom_commerce, co.secteur_activite, co.type_articles,
               p.nom_institution AS fournisseur_choisi
        FROM demandes_credit dc
        JOIN clients cl ON cl.id = dc.client_id
        LEFT JOIN commercants co ON co.client_id = dc.client_id
        LEFT JOIN partenaires p ON p.id = dc.partenaire_id
        WHERE dc.type_demande = ?
    """
    params = [type_demande]
    if statut:
        query += " AND dc.statut = ?"
        params.append(statut)
    if partenaire_id:
        query += " AND (dc.partenaire_id = ? OR dc.partenaire_id IS NULL)"
        params.append(partenaire_id)
    query += " ORDER BY dc.created_at DESC"
    c.execute(query, params)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_demande_credit_by_id(demande_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM demandes_credit WHERE id=?", (demande_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def decision_demande_financement(demande_id: int, statut: str, decision_par: int,
                                  commentaire: str = None) -> bool:
    """Enregistre la décision d'un partenaire (banque/IMF) sur une demande de
    financement : statut parmi 'approuvé' ou 'rejeté'."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            UPDATE demandes_credit
            SET statut=?, decision_par=?, decision_le=CURRENT_TIMESTAMP, commentaire=?
            WHERE id=?
        """, (statut, decision_par, commentaire, demande_id))
        conn.commit()
        updated = c.rowcount > 0
    finally:
        conn.close()
    log_audit(decision_par, "DEMANDE_FINANCEMENT_DECISION", "demandes_credit", demande_id,
              f"Statut => {statut}" + (f" | {commentaire}" if commentaire else ""))
    return updated


def get_all_clients(search=""):
    conn = get_connection()
    c = conn.cursor()
    if search:
        c.execute("""
            SELECT * FROM clients WHERE statut='actif' AND (
                nom LIKE ? OR prenom LIKE ? OR telephone LIKE ? OR client_code LIKE ?
            ) ORDER BY created_at DESC
        """, (f"%{search}%",)*4)
    else:
        c.execute("SELECT * FROM clients WHERE statut='actif' ORDER BY created_at DESC")
    rows = [dechiffrer_client_dict(dict(r)) for r in c.fetchall()]
    conn.close()
    return rows


def get_client_by_id(client_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM clients WHERE id=?", (client_id,))
    row = c.fetchone()
    conn.close()
    return dechiffrer_client_dict(dict(row)) if row else None


def get_client_by_user_id(user_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM clients WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    return dechiffrer_client_dict(dict(row)) if row else None


def get_client_transactions(client_id: int, limit=100) -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM transactions WHERE client_id=?
        ORDER BY date_transaction DESC LIMIT ?
    """, (client_id, limit))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_client_transactions_split(client_id: int, date_pret: str) -> tuple:
    """Retourne (avant_pret, apres_pret)."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM transactions WHERE client_id=? AND date_transaction < ?
        ORDER BY date_transaction DESC
    """, (client_id, date_pret))
    avant = [dict(r) for r in c.fetchall()]
    c.execute("""
        SELECT * FROM transactions WHERE client_id=? AND date_transaction >= ?
        ORDER BY date_transaction DESC
    """, (client_id, date_pret))
    apres = [dict(r) for r in c.fetchall()]
    conn.close()
    return avant, apres


def add_transactions_bulk(transactions: list):
    conn = get_connection()
    try:
        conn.executemany("""
            INSERT OR IGNORE INTO transactions
            (client_id,type_transaction,montant,solde_apres,operateur,reference,description,date_transaction)
            VALUES (?,?,?,?,?,?,?,?)
        """, transactions)
        conn.commit()
    finally:
        conn.close()


def save_score(client_id: int, score: int, categorie: str, plafond: float,
               taux: float, details: dict, user_id: int) -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO credit_scores
            (client_id, score, categorie, plafond_credit, taux_interet, details_json, calcule_par)
            VALUES (?,?,?,?,?,?,?)
        """, (client_id, score, categorie, plafond, taux, json.dumps(details), user_id))
        score_id = c.lastrowid
        c.execute("UPDATE clients SET score_actuel=? WHERE id=?", (score, client_id))
        conn.commit()
    finally:
        conn.close()
    log_audit(user_id, "SCORE_CALCULATED", "credit_scores", score_id,
              f"Client {client_id}: score={score}")
    return score_id


def get_latest_score(client_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM credit_scores WHERE client_id=?
        ORDER BY calcule_le DESC LIMIT 1
    """, (client_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def mark_rapport_genere(score_id: int, rapport_path: str):
    conn = get_connection()
    try:
        conn.execute("UPDATE credit_scores SET rapport_genere=1, rapport_path=? WHERE id=?",
                     (rapport_path, score_id))
        conn.commit()
    finally:
        conn.close()


def signer_rapport(score_id: int, admin_id: int, signature: str) -> bool:
    """Signe numériquement un rapport. Retourne True si succès."""
    conn = get_connection()
    try:
        c = conn.cursor()
        # Migration: ajouter colonnes signature si absentes
        c.execute("PRAGMA table_info(credit_scores)")
        cols = [row[1] for row in c.fetchall()]
        if "signature_admin" not in cols:
            c.execute("ALTER TABLE credit_scores ADD COLUMN signature_admin TEXT")
        if "signe_le" not in cols:
            c.execute("ALTER TABLE credit_scores ADD COLUMN signe_le TEXT")
        if "signe_par" not in cols:
            c.execute("ALTER TABLE credit_scores ADD COLUMN signe_par INTEGER REFERENCES users(id)")
        if "rapport_signe_path" not in cols:
            c.execute("ALTER TABLE credit_scores ADD COLUMN rapport_signe_path TEXT")
        conn.execute(
            "UPDATE credit_scores SET signature_admin=?, signe_le=?, signe_par=? WHERE id=?",
            (signature, datetime.now().isoformat(), admin_id, score_id)
        )
        conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "RAPPORT_SIGNE", "credit_scores", score_id)
    return True


def mark_rapport_signe_path(score_id: int, rapport_signe_path: str):
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("PRAGMA table_info(credit_scores)")
        cols = [row[1] for row in c.fetchall()]
        if "rapport_signe_path" not in cols:
            c.execute("ALTER TABLE credit_scores ADD COLUMN rapport_signe_path TEXT")
        conn.execute("UPDATE credit_scores SET rapport_signe_path=? WHERE id=?",
                     (rapport_signe_path, score_id))
        conn.commit()
    finally:
        conn.close()


def get_rapport_signe_for_client(client_id: int) -> dict | None:
    """Retourne le dernier rapport signé disponible pour un client."""
    conn = get_connection()
    c = conn.cursor()
    # S'assurer que les colonnes existent
    c.execute("PRAGMA table_info(credit_scores)")
    cols = [row[1] for row in c.fetchall()]
    if "rapport_signe_path" not in cols:
        conn.close()
        return None
    c.execute("""
        SELECT cs.*, u.full_name as admin_nom
        FROM credit_scores cs
        LEFT JOIN users u ON cs.signe_par = u.id
        WHERE cs.client_id=? AND cs.rapport_signe_path IS NOT NULL
        ORDER BY cs.signe_le DESC LIMIT 1
    """, (client_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_rapports() -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT cs.*, cl.nom, cl.prenom, cl.client_code, cl.telephone, cl.ville
        FROM credit_scores cs
        JOIN clients cl ON cs.client_id = cl.id
        WHERE cs.rapport_genere=1
        ORDER BY cs.calcule_le DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ─── Messages ────────────────────────────────────────────────────────────────

def envoyer_message(expediteur_id: int, client_id: int, sujet: str, contenu: str) -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id FROM users WHERE role='admin' LIMIT 1")
        admin = c.fetchone()
        destinataire_id = admin["id"] if admin else None
        c.execute("""
            INSERT INTO messages (expediteur_id, destinataire_id, client_id, sujet, contenu, type_message)
            VALUES (?,?,?,?,?,'demande_rapport')
        """, (expediteur_id, destinataire_id, client_id, sujet, contenu))
        msg_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    return msg_id


def envoyer_message_admin_client(admin_id: int, client_user_id: int, client_id: int,
                                  sujet: str, contenu: str) -> int:
    """L'admin envoie un message à un client spécifique."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO messages (expediteur_id, destinataire_id, client_id, sujet, contenu, type_message)
            VALUES (?,?,?,?,?,'admin_message')
        """, (admin_id, client_user_id, client_id, sujet, contenu))
        msg_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "MESSAGE_ENVOYE_CLIENT", "messages", msg_id,
              f"Admin→Client user_id={client_user_id}")
    return msg_id


def get_messages_recus_client(user_id: int) -> list:
    """Messages reçus par le client (envoyés par l'admin)."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT m.*, u.full_name as expediteur_nom
        FROM messages m
        JOIN users u ON m.expediteur_id = u.id
        WHERE m.destinataire_id=? AND m.type_message='admin_message'
        ORDER BY m.created_at DESC
    """, (user_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def count_unread_messages_client(user_id: int) -> int:
    """Compte messages non lus reçus par le client."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT COUNT(*) FROM messages
        WHERE destinataire_id=? AND type_message='admin_message' AND lu=0
    """, (user_id,))
    n = c.fetchone()[0]
    conn.close()
    return n


def get_messages_admin() -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT m.*, u.full_name as expediteur_nom, u.username,
               cl.nom as client_nom, cl.prenom as client_prenom, cl.client_code
        FROM messages m
        JOIN users u ON m.expediteur_id = u.id
        LEFT JOIN clients cl ON m.client_id = cl.id
        WHERE m.type_message='demande_rapport'
        ORDER BY m.created_at DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_messages_client(user_id: int) -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM messages WHERE expediteur_id=? ORDER BY created_at DESC", (user_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def marquer_message_lu(message_id: int):
    conn = get_connection()
    try:
        conn.execute("UPDATE messages SET lu=1 WHERE id=?", (message_id,))
        conn.commit()
    finally:
        conn.close()


def count_unread_messages() -> int:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM messages WHERE lu=0 AND type_message='demande_rapport'")
    n = c.fetchone()[0]
    conn.close()
    return n


# ─── Partenaires ─────────────────────────────────────────────────────────────

def add_partenaire(data: dict, admin_id: int) -> tuple:
    """Ajout d'un fournisseur par l'administrateur. Deux profils possibles,
    portés par `data['type_fournisseur']` ('agents' | 'commercants',
    défaut 'commercants' pour compatibilité) :

    - 'agents' : fournisseur d'agents commerciaux (fournit le crédit
      électronique Mobile Money aux agents). Attend `data['operateur_fournis']`
      (Orange/MTN/Les deux) et `data['departement']` (obligatoire — l'un des
      58 départements du Cameroun, choisi par l'administrateur), qui
      subdivise géographiquement les fournisseurs d'agents entre eux.
    - 'commercants' : institution financière (banque, IMF, coopérative) qui
      finance des commerçants souhaitant étendre leurs ventes. Comportement
      historique, inchangé.
    """
    type_fournisseur = (data.get("type_fournisseur") or "commercants").strip() or "commercants"
    operateur_fournis = (data.get("operateur_fournis") or "").strip() or None
    departement = (data.get("departement") or "").strip() or None
    if type_fournisseur != "agents":
        operateur_fournis = None
        departement = None

    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role, created_by)
            VALUES (?,?,?,?,?,?)
        """, (data["username"], hash_password(data["password"]),
              data["nom_institution"], data.get("email"), "partenaire", admin_id))
        user_id = c.lastrowid
        c.execute("""
            INSERT INTO partenaires (user_id, nom_institution, type_institution, adresse,
                                      contact_principal, created_by, type_fournisseur,
                                      operateur_fournis, departement)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (user_id, data["nom_institution"], data.get("type_institution", "banque"),
              data.get("adresse"), data.get("contact_principal"), admin_id,
              type_fournisseur, operateur_fournis, departement))
        partenaire_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "PARTENAIRE_CREATED", "partenaires", partenaire_id,
              f"Partenaire: {data['nom_institution']} (type={type_fournisseur}, "
              f"departement={departement})")
    return partenaire_id, user_id


def get_all_partenaires() -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT p.*, u.username, u.email, u.is_active
        FROM partenaires p JOIN users u ON p.user_id=u.id
        ORDER BY p.created_at DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_partenaire_by_user_id(user_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM partenaires WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def get_partenaire_by_id(partenaire_id: int) -> dict | None:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM partenaires WHERE id=?", (partenaire_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def get_fournisseurs_agents(operateur: str = None, departement: str = None) -> list:
    """Liste des fournisseurs de type 'agents' (fournissent le crédit
    électronique aux agents commerciaux), éventuellement filtrée par réseau
    fourni (Orange/MTN) et/ou par département (subdivision géographique
    des fournisseurs d'agents parmi les 58 départements du Cameroun). Un
    fournisseur ayant choisi 'Les deux' apparaît quel que soit le filtre
    réseau ; un fournisseur sans département renseigné apparaît quel que
    soit le filtre département (compatibilité avec les comptes créés avant
    cette subdivision)."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT p.*, u.username, u.email, u.is_active
        FROM partenaires p JOIN users u ON p.user_id = u.id
        WHERE p.type_fournisseur = 'agents' AND u.is_active = 1
        ORDER BY p.nom_institution
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    if operateur:
        rows = [r for r in rows if not r.get("operateur_fournis")
                 or r["operateur_fournis"] == operateur or r["operateur_fournis"] == "Les deux"]
    if departement:
        rows = [r for r in rows if not r.get("departement") or r["departement"] == departement]
    return rows


def get_fournisseurs_commercants() -> list:
    """Liste des fournisseurs de type 'commercants' (banques, IMF,
    coopératives finançant l'élargissement des articles des commerçants),
    actifs — utilisée pour proposer au commerçant un choix de fournisseur
    auquel adresser sa demande de financement."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT p.*, u.username, u.email, u.is_active
        FROM partenaires p JOIN users u ON p.user_id = u.id
        WHERE p.type_fournisseur = 'commercants' AND u.is_active = 1
        ORDER BY p.nom_institution
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_tous_agents_utilisateurs() -> list:
    """Liste des comptes utilisateurs ayant le rôle 'agent' (pour les
    contacts d'un fournisseur ou de l'administrateur dans la messagerie)."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT id, username, full_name FROM users
        WHERE role = 'agent' AND is_active = 1
        ORDER BY full_name
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_admin_user_ids() -> list:
    """Identifiants des comptes administrateurs (destinataires possibles
    d'un message adressé au rôle 'admin')."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM users WHERE role IN ('admin', 'super_admin') AND is_active = 1")
    ids = [row[0] for row in c.fetchall()]
    conn.close()
    return ids


def envoyer_message_agent(expediteur_id: int, contenu: str, sujet: str = None,
                           destinataire_id: int = None, destinataire_role: str = None) -> int:
    """Envoie un message dans la messagerie agents <-> fournisseurs <->
    administrateur. Soit `destinataire_id` cible un utilisateur précis
    (ex: un fournisseur donné), soit `destinataire_role='admin'` adresse le
    message à n'importe quel administrateur."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO messagerie (expediteur_id, destinataire_id, destinataire_role, sujet, contenu)
            VALUES (?, ?, ?, ?, ?)
        """, (expediteur_id, destinataire_id, destinataire_role, sujet or None, contenu))
        msg_id = c.lastrowid
        conn.commit()
        return msg_id
    finally:
        conn.close()


def get_conversation_messagerie(user_id: int, autre_id: int = None, autre_role: str = None,
                                 user_role: str = None) -> list:
    """Messages échangés entre `user_id` et un contact donné.

    - `autre_role='admin'` : `user_id` (un agent ou un fournisseur) discute
      avec le groupe des administrateurs — inclut les messages qu'il a
      adressés au rôle admin, et ceux qu'un admin lui a envoyés directement.
    - `autre_id` précisé et `user_role` est admin/super_admin : l'admin
      ouvre le fil d'un agent/fournisseur donné — inclut aussi bien les
      messages que ce contact lui a envoyés à lui personnellement que ceux
      qu'il a adressés au rôle admin en général (n'importe quel admin peut
      donc voir et poursuivre la conversation).
    - `autre_id` précisé sinon : conversation directe classique entre deux
      utilisateurs précis (ex: agent <-> fournisseur)."""
    conn = get_connection()
    c = conn.cursor()
    if autre_role == "admin":
        admin_ids = get_admin_user_ids()
        placeholders = ",".join("?" for _ in admin_ids) or "-1"
        c.execute(f"""
            SELECT m.*, u.full_name AS expediteur_nom
            FROM messagerie m JOIN users u ON u.id = m.expediteur_id
            WHERE (m.expediteur_id = ? AND m.destinataire_role = 'admin')
               OR (m.destinataire_id = ? AND m.expediteur_id IN ({placeholders}))
            ORDER BY m.created_at ASC
        """, (user_id, user_id, *admin_ids))
    elif user_role in ("admin", "super_admin"):
        c.execute("""
            SELECT m.*, u.full_name AS expediteur_nom
            FROM messagerie m JOIN users u ON u.id = m.expediteur_id
            WHERE (m.expediteur_id = ? AND m.destinataire_id = ?)
               OR (m.expediteur_id = ? AND (m.destinataire_id = ? OR m.destinataire_role = 'admin'))
            ORDER BY m.created_at ASC
        """, (user_id, autre_id, autre_id, user_id))
    else:
        c.execute("""
            SELECT m.*, u.full_name AS expediteur_nom
            FROM messagerie m JOIN users u ON u.id = m.expediteur_id
            WHERE (m.expediteur_id = ? AND m.destinataire_id = ?)
               OR (m.expediteur_id = ? AND m.destinataire_id = ?)
            ORDER BY m.created_at ASC
        """, (user_id, autre_id, autre_id, user_id))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def marquer_conversation_lue(user_id: int, autre_id: int = None, autre_role: str = None,
                              user_role: str = None):
    conn = get_connection()
    try:
        c = conn.cursor()
        if autre_role == "admin":
            c.execute("""
                UPDATE messagerie SET lu = 1
                WHERE destinataire_id = ? AND expediteur_id IN
                    (SELECT id FROM users WHERE role IN ('admin', 'super_admin'))
            """, (user_id,))
        elif autre_id is not None and user_role in ("admin", "super_admin"):
            c.execute("""
                UPDATE messagerie SET lu = 1 WHERE expediteur_id = ?
                AND (destinataire_id = ? OR destinataire_role = 'admin')
            """, (autre_id, user_id))
        elif autre_id is not None:
            c.execute("UPDATE messagerie SET lu = 1 WHERE destinataire_id = ? AND expediteur_id = ?",
                       (user_id, autre_id))
        conn.commit()
    finally:
        conn.close()


def count_messages_non_lus(user_id: int, role: str = None) -> int:
    """Nombre de messages non lus adressés à `user_id`. Si `role='admin'`,
    inclut aussi les messages adressés au rôle admin en général."""
    conn = get_connection()
    c = conn.cursor()
    if role in ("admin", "super_admin"):
        c.execute("""
            SELECT COUNT(*) FROM messagerie
            WHERE lu = 0 AND (destinataire_id = ? OR destinataire_role = 'admin')
        """, (user_id,))
    else:
        c.execute("SELECT COUNT(*) FROM messagerie WHERE lu = 0 AND destinataire_id = ?", (user_id,))
    n = c.fetchone()[0]
    conn.close()
    return n


def add_client_partenaire(partenaire_id: int, client_id: int,
                           montant_pret: float, date_pret: str, notes: str = "",
                           date_remboursement: str = None) -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        # S'assurer que la colonne date_remboursement existe
        c.execute("PRAGMA table_info(partenaire_clients)")
        cols = [row[1] for row in c.fetchall()]
        if "date_remboursement" not in cols:
            c.execute("ALTER TABLE partenaire_clients ADD COLUMN date_remboursement TEXT")
        c.execute("""
            INSERT OR REPLACE INTO partenaire_clients
            (partenaire_id, client_id, montant_pret, date_pret, notes, date_remboursement)
            VALUES (?,?,?,?,?,?)
        """, (partenaire_id, client_id, montant_pret, date_pret, notes, date_remboursement))
        pc_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    return pc_id


def get_clients_partenaire(partenaire_id: int) -> list:
    conn = get_connection()
    c = conn.cursor()
    # S'assurer que la colonne date_remboursement existe
    c.execute("PRAGMA table_info(partenaire_clients)")
    cols = [row[1] for row in c.fetchall()]
    if "date_remboursement" not in cols:
        c.execute("ALTER TABLE partenaire_clients ADD COLUMN date_remboursement TEXT")
        conn.commit()
    c.execute("""
        SELECT pc.*, cl.nom, cl.prenom, cl.client_code, cl.telephone,
               cl.ville, cl.operateur, cl.score_actuel
        FROM partenaire_clients pc
        JOIN clients cl ON pc.client_id = cl.id
        WHERE pc.partenaire_id=?
        ORDER BY pc.created_at DESC
    """, (partenaire_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ─── Notifications Partenaires ────────────────────────────────────────────────

def envoyer_notification_partenaire(admin_id: int, partenaire_id: int,
                                     client_id: int, titre: str, contenu: str,
                                     type_alerte: str = "info") -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO notifications_partenaire
            (partenaire_id, client_id, admin_id, titre, contenu, type_alerte)
            VALUES (?,?,?,?,?,?)
        """, (partenaire_id, client_id, admin_id, titre, contenu, type_alerte))
        notif_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "NOTIFICATION_SENT", "notifications_partenaire", notif_id,
              f"Partenaire {partenaire_id}, Client {client_id}")
    return notif_id


def get_notifications_partenaire(partenaire_id: int) -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT n.*, cl.nom as client_nom, cl.prenom as client_prenom,
               cl.client_code, u.full_name as admin_nom
        FROM notifications_partenaire n
        JOIN clients cl ON n.client_id = cl.id
        JOIN users u ON n.admin_id = u.id
        WHERE n.partenaire_id=?
        ORDER BY n.created_at DESC
    """, (partenaire_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def count_unread_notifications(partenaire_id: int) -> int:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM notifications_partenaire WHERE partenaire_id=? AND lu=0",
              (partenaire_id,))
    n = c.fetchone()[0]
    conn.close()
    return n


def marquer_notification_lue(notif_id: int):
    conn = get_connection()
    try:
        conn.execute("UPDATE notifications_partenaire SET lu=1 WHERE id=?", (notif_id,))
        conn.commit()
    finally:
        conn.close()


# ─── Dashboard Stats ──────────────────────────────────────────────────────────

def get_dashboard_stats() -> dict:
    conn = get_connection()
    c = conn.cursor()
    stats = {}
    c.execute("SELECT COUNT(*) FROM clients WHERE statut='actif'")
    stats["total_clients"] = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM credit_scores")
    stats["total_scores"] = c.fetchone()[0]
    c.execute("SELECT AVG(score) FROM credit_scores")
    avg = c.fetchone()[0]
    stats["avg_score"] = round(avg, 1) if avg else 0
    c.execute("SELECT COUNT(*) FROM demandes_credit WHERE statut='approuvé'")
    stats["credits_approuves"] = c.fetchone()[0]
    c.execute("SELECT SUM(montant) FROM transactions WHERE type_transaction='Dépôt'")
    total = c.fetchone()[0]
    stats["volume_transactions"] = total or 0
    c.execute("SELECT categorie, COUNT(*) as nb FROM credit_scores GROUP BY categorie ORDER BY nb DESC")
    stats["repartition_scores"] = {r["categorie"]: r["nb"] for r in c.fetchall()}
    c.execute("""
        SELECT strftime('%Y-%m', calcule_le) as mois, COUNT(*) as nb, AVG(score) as avg_score
        FROM credit_scores GROUP BY mois ORDER BY mois DESC LIMIT 12
    """)
    stats["evolution_mensuelle"] = [dict(r) for r in c.fetchall()]
    c.execute("SELECT COUNT(*) FROM partenaires WHERE is_active=1")
    stats["total_partenaires"] = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM messages WHERE lu=0 AND type_message='demande_rapport'")
    stats["messages_non_lus"] = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM commercants WHERE is_active=1")
    stats["total_commercants"] = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM demandes_credit WHERE type_demande='financement_stock' AND statut='en_attente'")
    stats["demandes_financement_en_attente"] = c.fetchone()[0]
    conn.close()
    return stats


def get_all_users() -> list:
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT id, username, full_name, email, role, is_active, last_login, created_at
        FROM users ORDER BY created_at DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def creer_compte_agent(username: str, password: str, full_name: str,
                        email: str = None, created_by: int = None) -> int:
    """Crée un compte utilisateur de rôle 'agent' (agent commercial revendeur
    de crédit Orange/MTN). Prérequis pour utiliser le module Stock &
    Redistribution : agents_stock.user_id référence users.id avec role='agent'."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users WHERE username=?", (username,))
        if c.fetchone()[0] > 0:
            raise ValueError(f"Le nom d'utilisateur '{username}' existe déjà")
        c.execute("""
            INSERT INTO users (username, password_hash, full_name, email, role, created_by)
            VALUES (?, ?, ?, ?, 'agent', ?)
        """, (username, hash_password(password), full_name, email, created_by))
        new_user_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()
    log_audit(created_by, "AGENT_CREATED", "users", new_user_id, f"Compte agent créé : {username}")
    return new_user_id


def toggle_user_active(user_id: int, admin_id: int):
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT is_active FROM users WHERE id=?", (user_id,))
        row = c.fetchone()
        if row:
            new_status = 0 if row["is_active"] else 1
            c.execute("UPDATE users SET is_active=? WHERE id=?", (new_status, user_id))
            conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "USER_TOGGLE_ACTIVE", "users", user_id)


# ─── Suppression Clients & Partenaires ───────────────────────────────────────

def delete_client(client_id: int, admin_id: int = None):
    """
    Supprime un client et toutes ses données associées
    (transactions, scores, messages, liens partenaires).
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        # Récupérer infos pour l'audit avant suppression
        c.execute("SELECT nom, prenom FROM clients WHERE id=?", (client_id,))
        row = c.fetchone()
        nom_client = f"{row['prenom']} {row['nom']}" if row else str(client_id)

        # Supprimer dans l'ordre des dépendances (clés étrangères ON)
        c.execute("DELETE FROM partenaire_clients WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM notifications_partenaire WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM messages WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM demandes_credit WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM credit_scores WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM transactions WHERE client_id=?", (client_id,))
        # Références des pièces d'identité à effacer du disque APRÈS le commit :
        # sans cela, le droit à l'effacement ne supprimerait que la ligne en
        # base et laisserait les photos de CNI orphelines sur le serveur.
        from pieces_identite import COLONNES as _COLS_PIECES
        c.execute(f"SELECT {', '.join(_COLS_PIECES)} FROM commercants WHERE client_id=?", (client_id,))
        pieces_a_supprimer = [v for r in c.fetchall() for v in tuple(r) if v]
        c.execute("DELETE FROM commercants WHERE client_id=?", (client_id,))
        # Dissocier le compte utilisateur client_user sans le supprimer
        c.execute("UPDATE clients SET user_id=NULL WHERE id=?", (client_id,))
        c.execute("DELETE FROM clients WHERE id=?", (client_id,))
        conn.commit()
    finally:
        conn.close()
    from pieces_identite import supprimer as _supprimer_piece
    for _ref in pieces_a_supprimer:
        _supprimer_piece(_ref)
    log_audit(admin_id, "CLIENT_DELETED", "clients", client_id,
              f"Client supprimé: {nom_client}")


def delete_partenaire(partenaire_id: int, admin_id: int = None):
    """
    Supprime un partenaire, son compte utilisateur associé,
    ses notifications et liens clients.
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        # Récupérer user_id et nom pour l'audit
        c.execute("SELECT user_id, nom_institution FROM partenaires WHERE id=?", (partenaire_id,))
        row = c.fetchone()
        if not row:
            return
        user_id_part = row["user_id"]
        nom_inst = row["nom_institution"]

        c.execute("DELETE FROM notifications_partenaire WHERE partenaire_id=?", (partenaire_id,))
        c.execute("DELETE FROM partenaire_clients WHERE partenaire_id=?", (partenaire_id,))
        c.execute("DELETE FROM partenaires WHERE id=?", (partenaire_id,))
        # Supprimer le compte utilisateur partenaire
        if user_id_part:
            c.execute("DELETE FROM sessions WHERE user_id=?", (user_id_part,))
            c.execute("DELETE FROM users WHERE id=?", (user_id_part,))
        conn.commit()
    finally:
        conn.close()
    log_audit(admin_id, "PARTENAIRE_DELETED", "partenaires", partenaire_id,
              f"Partenaire supprimé: {nom_inst}")


def update_loan_repayment_date(client_id: int, repayment_date: str, partenaire_id: int = None):
    """
    Met à jour la date de remboursement du prêt dans partenaire_clients.
    Si partenaire_id est fourni, met à jour la ligne spécifique.
    Sinon met à jour la colonne date_remboursement_pret dans clients (migration auto).
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        if partenaire_id:
            c.execute("PRAGMA table_info(partenaire_clients)")
            cols = [row[1] for row in c.fetchall()]
            if "date_remboursement" not in cols:
                c.execute("ALTER TABLE partenaire_clients ADD COLUMN date_remboursement TEXT")
                logger.info("Colonne date_remboursement ajoutée à partenaire_clients.")
            c.execute(
                "UPDATE partenaire_clients SET date_remboursement=? WHERE client_id=? AND partenaire_id=?",
                (repayment_date, client_id, partenaire_id)
            )
        else:
            c.execute("PRAGMA table_info(clients)")
            cols = [row[1] for row in c.fetchall()]
            if "date_remboursement_pret" not in cols:
                c.execute("ALTER TABLE clients ADD COLUMN date_remboursement_pret TEXT")
                logger.info("Colonne date_remboursement_pret ajoutée à clients.")
            c.execute(
                "UPDATE clients SET date_remboursement_pret=? WHERE id=?",
                (repayment_date, client_id)
            )
        conn.commit()
    finally:
        conn.close()


def migrate_add_repayment_date():
    """
    Migration : ajoute les colonnes date_remboursement_pret (clients)
    et date_remboursement (partenaire_clients) si elles n'existent pas encore.
    Appelée automatiquement au démarrage depuis init_database().
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("PRAGMA table_info(clients)")
        cl_cols = [row[1] for row in c.fetchall()]
        if "date_remboursement_pret" not in cl_cols:
            c.execute("ALTER TABLE clients ADD COLUMN date_remboursement_pret TEXT")
            logger.info("Migration: colonne date_remboursement_pret ajoutée à clients.")

        c.execute("PRAGMA table_info(partenaire_clients)")
        pc_cols = [row[1] for row in c.fetchall()]
        if "date_remboursement" not in pc_cols:
            c.execute("ALTER TABLE partenaire_clients ADD COLUMN date_remboursement TEXT")
            logger.info("Migration: colonne date_remboursement ajoutée à partenaire_clients.")

        conn.commit()
    finally:
        conn.close()


# ─── Consentement, rétention et droit à l'effacement ────────────────────────
# NOTE CONFORMITÉ : rien ne traçait jusqu'ici l'accord du client pour
# l'utilisation de ses données Mobile Money à des fins de scoring, ni de
# procédure de suppression sur demande. Ces fonctions ajoutent : (1) un
# enregistrement horodaté du consentement, auditable ; (2) une demande de
# suppression que le client peut déclencher lui-même, traitée ensuite par
# un admin (delete_client() existe déjà et fait une vraie suppression, pas
# un archivage) ; (3) une fonction de purge par ancienneté d'inactivité.

def migrate_add_consentement():
    """
    Migration : ajoute les colonnes de suivi du consentement et de demande
    de suppression sur la table clients, si elles n'existent pas encore.
    Appelée automatiquement au démarrage depuis init_database().
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("PRAGMA table_info(clients)")
        cols = [row[1] for row in c.fetchall()]
        if "consentement_donnees" not in cols:
            c.execute("ALTER TABLE clients ADD COLUMN consentement_donnees INTEGER DEFAULT 0")
            logger.info("Migration: colonne consentement_donnees ajoutée à clients.")
        if "date_consentement" not in cols:
            c.execute("ALTER TABLE clients ADD COLUMN date_consentement TEXT")
            logger.info("Migration: colonne date_consentement ajoutée à clients.")
        if "suppression_demandee_le" not in cols:
            c.execute("ALTER TABLE clients ADD COLUMN suppression_demandee_le TEXT")
            logger.info("Migration: colonne suppression_demandee_le ajoutée à clients.")
        conn.commit()
    finally:
        conn.close()


def enregistrer_consentement(client_id: int, accepte: bool, acteur_id: int = None):
    """
    Enregistre l'accord (ou le refus) explicite du client à l'utilisation de
    ses données Mobile Money pour le calcul du score de crédit. À appeler
    lors de la création du client ou depuis son espace personnel.
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute(
            "UPDATE clients SET consentement_donnees=?, date_consentement=? WHERE id=?",
            (1 if accepte else 0, datetime.now().isoformat(), client_id)
        )
        conn.commit()
    finally:
        conn.close()
    log_audit(acteur_id, "CONSENTEMENT_ENREGISTRE", "clients", client_id,
              f"Consentement: {'accordé' if accepte else 'refusé'}")


def a_consenti(client_id: int) -> bool:
    """Retourne True si le client a explicitement consenti à l'usage de ses données."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT consentement_donnees FROM clients WHERE id=?", (client_id,))
        row = c.fetchone()
        return bool(row and row["consentement_donnees"])
    finally:
        conn.close()


def demander_suppression_compte(client_id: int, demandeur_id: int = None):
    """
    Enregistre une demande de suppression de compte (droit à l'effacement).
    Ne supprime rien immédiatement : marque la demande pour qu'un admin la
    traite via delete_client() après vérification (ex. absence de crédit en
    cours). Évite qu'un clic accidentel ou une usurpation supprime des
    données définitivement sans contrôle.
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("UPDATE clients SET suppression_demandee_le=? WHERE id=?",
                  (datetime.now().isoformat(), client_id))
        conn.commit()
    finally:
        conn.close()
    log_audit(demandeur_id, "SUPPRESSION_DEMANDEE", "clients", client_id,
              "Demande de suppression de compte enregistrée par le client")


def get_demandes_suppression() -> list:
    """Liste les clients ayant demandé la suppression de leur compte, pour traitement admin."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT id, client_code, nom, prenom, suppression_demandee_le
        FROM clients WHERE suppression_demandee_le IS NOT NULL
        ORDER BY suppression_demandee_le ASC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def purger_clients_inactifs(mois_inactivite: int = 36, admin_id: int = None, dry_run: bool = True) -> list:
    """
    Politique de rétention : identifie (et, si dry_run=False, supprime) les
    clients sans transaction ni connexion depuis plus de `mois_inactivite`
    mois. Par défaut dry_run=True : ne fait que retourner la liste des
    clients concernés, sans rien supprimer, pour validation manuelle avant
    toute purge automatique.
    """
    seuil = (datetime.now() - timedelta(days=mois_inactivite * 30)).isoformat()
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT cl.id, cl.client_code, cl.nom, cl.prenom,
                   MAX(t.date_transaction) as derniere_transaction
            FROM clients cl
            LEFT JOIN transactions t ON t.client_id = cl.id
            GROUP BY cl.id
            HAVING derniere_transaction IS NULL OR derniere_transaction < ?
        """, (seuil,))
        candidats = [dict(r) for r in c.fetchall()]
    finally:
        conn.close()

    if not dry_run:
        for cl in candidats:
            delete_client(cl["id"], admin_id=admin_id)
        log_audit(admin_id, "PURGE_RETENTION", details=f"{len(candidats)} client(s) purgé(s) (inactivité)")

    return candidats
