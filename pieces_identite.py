# =============================================================================
# CréditScore AI Cameroun - Gestion sécurisée des pièces d'identité (CNI)
# =============================================================================
"""
Les photos de CNI (commerçant + témoin) sont les données les plus sensibles
du système. Ce module est le SEUL point d'entrée serveur pour les recevoir,
les stocker, les relire et les supprimer :

  1. Validation du contenu réel du fichier (on ne fait pas confiance à
     l'extension ni au Content-Type envoyé par le client) : JPEG / PNG / WebP
     uniquement, taille et nombre de pixels plafonnés (protection contre les
     "bombes de décompression").
  2. Contrôle qualité par vision par ordinateur (id_vision.py) : flou, trop
     sombre, reflet, résolution — les mêmes règles que sur le desktop.
  3. Nettoyage : l'image est ré-encodée en JPEG. Cela supprime les métadonnées
     EXIF (position GPS, modèle de téléphone...), neutralise tout contenu
     parasite caché dans le fichier, et réduit le poids (max. 2000 px de côté).
  4. Chiffrement au repos (Fernet, même clé que les champs sensibles de la
     base) : un fichier volé sur le disque est illisible sans la clé.
  5. En base, on ne stocke qu'une RÉFÉRENCE opaque ("doc:<32 hex>") — jamais
     l'image, jamais un chemin réel.

Rétrocompatibilité : les anciennes valeurs (chemin de fichier en clair écrit
par le desktop, ou base64 stocké directement en base par la première version
de l'API) restent lisibles via lire(), et migrate_pieces_identite.py permet
de les convertir.
"""
import io
import logging
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

import id_vision
import security_utils
from config import DOCS_ID_DIR

logger = logging.getLogger(__name__)

# Colonnes de la table `commercants` qui contiennent une pièce d'identité.
COLONNES = (
    "cni_recto", "cni_verso",
    "temoin1_cni_recto", "temoin1_cni_verso",
    "temoin2_cni_recto", "temoin2_cni_verso",
)
# Pièces qu'un client peut téléverser via l'API (le 2e témoin n'est plus exigé,
# cf. NB_TEMOINS_REQUIS dans config.py) -> valeur = "on attend un visage ?"
PIECES_TELEVERSABLES = {
    "cni_recto": True,
    "cni_verso": False,
    "temoin1_cni_recto": True,
    "temoin1_cni_verso": False,
}

TAILLE_MAX_OCTETS = int(float(os.environ.get("CREDITSCORE_PIECE_MAX_MB", "6")) * 1024 * 1024)
PIXELS_MAX = int(os.environ.get("CREDITSCORE_PIECE_MAX_MEGAPIXELS", "40")) * 1_000_000
COTE_MAX_STOCKE = 2000      # px : on réduit au-delà (une CNI lisible n'en demande pas plus)
QUALITE_JPEG = 88
FORMATS_ACCEPTES = {"JPEG", "PNG", "WEBP"}

_PREFIXE = "doc:"
_RE_REFERENCE = re.compile(r"^doc:[0-9a-f]{32}$")


class PieceRejetee(Exception):
    """Fichier refusé. `code` : 'taille' | 'format' | 'qualite' | 'indisponible'."""

    def __init__(self, code: str, messages: list[str]):
        super().__init__(" ".join(messages))
        self.code = code
        self.messages = messages


class PieceIntrouvable(Exception):
    """La référence existe en base mais le fichier n'est pas (ou plus) lisible."""


@dataclass
class PiecePreparee:
    octets: bytes          # JPEG nettoyé, PAS ENCORE chiffré
    analyse: dict          # résultat de id_vision (netteté, luminosité, messages...)

    @property
    def avertissements(self) -> list[str]:
        return list(self.analyse.get("messages") or [])


# ─── Lecture d'un flux uploadé avec plafond ──────────────────────────────────

def lire_flux(flux, max_octets: int = None) -> bytes:
    """Lit un fichier uploadé (objet fichier) en refusant au-delà du plafond,
    sans jamais charger plus que plafond+1 octets en mémoire."""
    max_octets = max_octets or TAILLE_MAX_OCTETS
    donnees = flux.read(max_octets + 1)
    if len(donnees) > max_octets:
        raise PieceRejetee("taille", [
            f"Fichier trop volumineux (maximum {max_octets // (1024 * 1024)} Mo). "
            "Réduisez la taille de la photo et réessayez."])
    if not donnees:
        raise PieceRejetee("format", ["Fichier vide."])
    return donnees


# ─── Validation / nettoyage / analyse ────────────────────────────────────────

def _ouvrir_image(donnees: bytes) -> Image.Image:
    """Ouvre l'image en vérifiant le format RÉEL et les dimensions AVANT tout
    décodage complet (Pillow ne lit que l'en-tête à ce stade)."""
    try:
        img = Image.open(io.BytesIO(donnees))
    except Image.DecompressionBombError:
        # Pillow lui-même refuse d'ouvrir les dimensions délirantes (> 2x son plafond).
        raise PieceRejetee("taille", [
            "Image beaucoup trop grande. Réduisez la résolution de la photo."])
    except (UnidentifiedImageError, OSError, ValueError):
        raise PieceRejetee("format", [
            "Le fichier n'est pas une image valide. Formats acceptés : JPEG, PNG, WebP."])
    if img.format not in FORMATS_ACCEPTES:
        raise PieceRejetee("format", [
            f"Format {img.format} non accepté. Formats acceptés : JPEG, PNG, WebP."])
    largeur, hauteur = img.size
    if largeur * hauteur > PIXELS_MAX:
        raise PieceRejetee("taille", [
            f"Image trop grande ({largeur}x{hauteur}px). Réduisez la résolution de la photo."])
    try:
        img.verify()                       # détecte un fichier tronqué/corrompu
        img = Image.open(io.BytesIO(donnees))   # verify() invalide l'objet : on rouvre
        img.load()                         # décodage complet (déjà plafonné ci-dessus)
    except Exception:
        raise PieceRejetee("format", ["Fichier image corrompu. Veuillez reprendre la photo."])
    return img


def _vers_bgr(img_rgb: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(img_rgb)[:, :, ::-1])


def _nettoyer_en_jpeg(img_rgb: Image.Image) -> bytes:
    """JPEG sans aucune métadonnée, côté max. limité."""
    copie = img_rgb.copy()
    if max(copie.size) > COTE_MAX_STOCKE:
        copie.thumbnail((COTE_MAX_STOCKE, COTE_MAX_STOCKE), Image.LANCZOS)
    tampon = io.BytesIO()
    copie.save(tampon, format="JPEG", quality=QUALITE_JPEG, optimize=True)  # pas d'exif=
    return tampon.getvalue()


def _image_rgb_orientee(donnees: bytes) -> Image.Image:
    img = _ouvrir_image(donnees)
    # exif_transpose applique la rotation prévue par le téléphone : sans cela,
    # une CNI photographiée en portrait serait stockée couchée.
    return ImageOps.exif_transpose(img).convert("RGB")


def verifier(donnees: bytes, attendre_visage: bool = False) -> dict:
    """Analyse SANS RIEN STOCKER. Ne lève jamais : renvoie toujours un dict
    {"valide": bool, "messages": [...], ...} exploitable tel quel par un client
    mobile pour guider l'utilisateur ("photo floue, reprenez-la")."""
    if not id_vision.CV2_DISPONIBLE:
        return {"disponible": False, "valide": True, "visage_detecte": None,
                "nettete": None, "luminosite": None, "messages": []}
    try:
        img = _image_rgb_orientee(donnees)
    except PieceRejetee as e:
        return {"disponible": True, "valide": False, "visage_detecte": None,
                "nettete": None, "luminosite": None, "messages": e.messages}
    return id_vision.analyser_image_array(_vers_bgr(img), attendre_visage=attendre_visage)


def preparer(donnees: bytes, attendre_visage: bool = False,
             controle_qualite: bool = True) -> PiecePreparee:
    """Valide, analyse et nettoie une photo. Lève PieceRejetee si elle doit
    être refusée. `controle_qualite=False` sert uniquement à la migration des
    anciens fichiers, déjà acceptés par le passé."""
    if controle_qualite and not id_vision.CV2_DISPONIBLE:
        # On préfère échouer franchement que d'accepter des pièces d'identité
        # sans aucun contrôle : le serveur doit avoir opencv installé.
        raise PieceRejetee("indisponible", [
            "Vérification des pièces d'identité indisponible sur le serveur "
            "(OpenCV non installé). Contactez l'administrateur."])
    img = _image_rgb_orientee(donnees)
    analyse = {"disponible": False, "valide": True, "messages": []}
    if controle_qualite:
        analyse = id_vision.analyser_image_array(_vers_bgr(img), attendre_visage=attendre_visage)
        if not analyse["valide"]:
            raise PieceRejetee("qualite", analyse["messages"])
    return PiecePreparee(octets=_nettoyer_en_jpeg(img), analyse=analyse)


# ─── Stockage chiffré ────────────────────────────────────────────────────────

def _dossier() -> Path:
    dossier = Path(DOCS_ID_DIR)
    dossier.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(dossier, 0o700)
    except OSError:
        pass
    return dossier


def stocker(piece: PiecePreparee) -> str:
    """Chiffre puis écrit la pièce sur disque. Retourne la référence à mettre
    en base. Écriture atomique (fichier temporaire + rename) : jamais de
    fichier à moitié écrit."""
    identifiant = uuid.uuid4().hex
    dossier = _dossier()
    final = dossier / f"{identifiant}.enc"
    temporaire = dossier / f"{identifiant}.enc.tmp"
    try:
        with open(temporaire, "wb") as f:
            f.write(security_utils.encrypt_bytes(piece.octets))
        try:
            os.chmod(temporaire, 0o600)
        except OSError:
            pass
        os.replace(temporaire, final)
    except Exception:
        try:
            temporaire.unlink()
        except OSError:
            pass
        raise
    return _PREFIXE + identifiant


def est_reference_chiffree(valeur) -> bool:
    return bool(valeur) and isinstance(valeur, str) and bool(_RE_REFERENCE.match(valeur))


def _chemin_reference(reference: str) -> Path:
    return _dossier() / f"{reference[len(_PREFIXE):]}.enc"


def _chemin_legacy(valeur: str) -> Path | None:
    """Ancien format desktop : chemin absolu d'un fichier en clair. On accepte
    UNIQUEMENT un fichier situé dans DOCS_ID_DIR (anti path-traversal : la
    valeur vient de la base, pas d'une source de confiance absolue) et on
    retombe sur le nom de fichier seul si la base a été déplacée d'une machine
    à une autre (chemin absolu différent)."""
    if not valeur or len(valeur) > 1024:
        return None
    dossier = _dossier().resolve()
    for candidat in (Path(valeur), dossier / Path(valeur).name):
        try:
            resolu = candidat.resolve()
        except (OSError, ValueError):
            continue
        if resolu.is_file() and resolu.parent == dossier:
            return resolu
    return None


def lire(reference: str) -> tuple[bytes, str]:
    """Retourne (octets_image, media_type) pour une référence de la base.
    Lève PieceIntrouvable si le fichier est absent ou illisible."""
    if est_reference_chiffree(reference):
        chemin = _chemin_reference(reference)
        try:
            jeton = chemin.read_bytes()
        except OSError:
            raise PieceIntrouvable(reference)
        octets = security_utils.decrypt_bytes(jeton)
        if octets is None:
            raise PieceIntrouvable(reference)
        return octets, "image/jpeg"

    chemin = _chemin_legacy(reference)
    if chemin is None:
        raise PieceIntrouvable(reference)
    octets = chemin.read_bytes()
    try:
        format_reel = Image.open(io.BytesIO(octets)).format
    except Exception:
        raise PieceIntrouvable(reference)
    media = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}.get(format_reel)
    if media is None:
        raise PieceIntrouvable(reference)
    return octets, media


def supprimer(reference) -> bool:
    """Supprime le fichier associé à une référence (chiffrée ou legacy).
    Sans effet si la valeur ne correspond à aucun fichier connu."""
    if not reference or not isinstance(reference, str):
        return False
    chemin = _chemin_reference(reference) if est_reference_chiffree(reference) \
        else _chemin_legacy(reference)
    if chemin is None:
        return False
    try:
        chemin.unlink()
        return True
    except OSError as e:
        logger.warning(f"Suppression de pièce d'identité impossible ({chemin.name}): {e}")
        return False


# ─── Aide pour les réponses d'API ────────────────────────────────────────────

def masquer_references(commercant: dict | None) -> dict | None:
    """Copie d'une ligne `commercants` SANS les références de fichiers (qui
    n'ont aucune raison de sortir du serveur), avec à la place un simple
    'fourni ou non' pour chaque pièce téléversable."""
    if commercant is None:
        return None
    sortie = {k: v for k, v in commercant.items() if k not in COLONNES}
    sortie["pieces_identite"] = {cle: bool(commercant.get(cle)) for cle in PIECES_TELEVERSABLES}
    return sortie
