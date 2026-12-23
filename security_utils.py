# =============================================================================
# CréditScore AI Cameroun - Chiffrement applicatif des champs sensibles
# =============================================================================
"""
La base SQLite n'est pas chiffrée au repos par défaut. En attendant une
migration vers un moteur chiffré (ex. SQLCipher), ce module chiffre au
niveau applicatif les champs les plus sensibles (CNI, date de naissance)
avec Fernet (AES-128-CBC + HMAC-SHA256), clé dérivée de DB_ENCRYPTION_KEY
(config.py, elle-même issue d'une variable d'environnement).

Rétrocompatibilité : les valeurs déjà en base en clair (créées avant ce
correctif) sont détectées via l'absence du préfixe "enc:" et renvoyées
telles quelles par decrypt_field(). Utiliser migrate_encrypt_existing_data()
(à lancer une fois) pour les chiffrer rétroactivement.
"""
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from config import DB_ENCRYPTION_KEY

logger = logging.getLogger(__name__)

_ENC_PREFIX = "enc:"


def _derive_fernet_key(secret: str) -> bytes:
    """Dérive une clé Fernet valide (32 octets urlsafe-base64) depuis le secret."""
    digest = hashlib.sha256(secret.encode()).digest()
    return base64.urlsafe_b64encode(digest)


_fernet = Fernet(_derive_fernet_key(DB_ENCRYPTION_KEY))

# Champs sensibles chiffrés par table
CHAMPS_SENSIBLES_CLIENT = ["cni", "date_naissance"]


def encrypt_field(value):
    """Chiffre une valeur. Retourne None/"" inchangés. Idempotent (ne re-chiffre pas)."""
    if value is None or value == "":
        return value
    if isinstance(value, str) and value.startswith(_ENC_PREFIX):
        return value  # déjà chiffré
    token = _fernet.encrypt(str(value).encode()).decode()
    return _ENC_PREFIX + token


def decrypt_field(value):
    """Déchiffre une valeur chiffrée avec encrypt_field(). Rétrocompatible avec
    les données en clair (créées avant l'activation du chiffrement)."""
    if value is None or value == "":
        return value
    if not isinstance(value, str) or not value.startswith(_ENC_PREFIX):
        return value  # ancienne donnée non chiffrée
    token = value[len(_ENC_PREFIX):]
    try:
        return _fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        logger.error("Champ illisible : clé de chiffrement invalide ou donnée corrompue")
        return None


def encrypt_bytes(data: bytes) -> bytes:
    """Chiffre un contenu binaire (ex. photo de pièce d'identité) avec la même
    clé applicative que les champs texte. Le résultat est un jeton Fernet
    (authentifié : toute altération du fichier est détectée au déchiffrement)."""
    return _fernet.encrypt(data)


def decrypt_bytes(token: bytes) -> bytes | None:
    """Déchiffre un contenu produit par encrypt_bytes(). Retourne None si la
    clé est invalide ou si le fichier a été corrompu/altéré."""
    try:
        return _fernet.decrypt(token)
    except InvalidToken:
        logger.error("Fichier illisible : clé de chiffrement invalide ou fichier corrompu")
        return None


def chiffrer_client_dict(data: dict) -> dict:
    """Retourne une copie de data avec les champs sensibles chiffrés (pour un INSERT)."""
    out = dict(data)
    for champ in CHAMPS_SENSIBLES_CLIENT:
        if champ in out:
            out[champ] = encrypt_field(out[champ])
    return out


def dechiffrer_client_dict(data: dict) -> dict:
    """Retourne une copie de data avec les champs sensibles déchiffrés (après un SELECT)."""
    if not data:
        return data
    out = dict(data)
    for champ in CHAMPS_SENSIBLES_CLIENT:
        if champ in out:
            out[champ] = decrypt_field(out[champ])
    return out


def migrate_encrypt_existing_data(db_module):
    """
    À exécuter UNE FOIS après avoir déployé ce module sur une base existante :
    chiffre rétroactivement les CNI/dates de naissance stockés en clair.
    Sans danger de double-chiffrement (encrypt_field est idempotent).
    Faire une sauvegarde (db_module.backup_database()) avant de lancer ceci.
    """
    conn = db_module.get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id, cni, date_naissance FROM clients")
        rows = c.fetchall()
        n = 0
        for row in rows:
            cni_enc = encrypt_field(row["cni"])
            dn_enc = encrypt_field(row["date_naissance"])
            if cni_enc != row["cni"] or dn_enc != row["date_naissance"]:
                c.execute("UPDATE clients SET cni=?, date_naissance=? WHERE id=?",
                          (cni_enc, dn_enc, row["id"]))
                n += 1
        conn.commit()
        logger.info(f"Migration chiffrement : {n} client(s) mis à jour sur {len(rows)}.")
        return n
    finally:
        conn.close()
