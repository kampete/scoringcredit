# =============================================================================
# CréditScore AI Cameroun - Vérification par Vision par Ordinateur des CNI
# =============================================================================
"""
Vérifie automatiquement, au moment du téléversement, les photos de pièces
d'identité (CNI recto/verso) fournies par le commerçant et par ses témoins
lors de l'inscription.

Objectif : détecter immédiatement les photos manifestement inexploitables
(floues, trop sombres, reflet de flash, résolution insuffisante, ou recto
sans visage détectable) pour demander une nouvelle capture tout de suite,
plutôt que de laisser un partenaire financier découvrir le problème bien
plus tard lors de l'étude du dossier de financement.

Choix technique : une analyse d'image "classique" (OpenCV), sans modèle de
deep learning ni connexion réseau, afin de rester légère et de fonctionner
hors-ligne sur le poste du commerçant, comme le reste de l'application.
"""
import logging

logger = logging.getLogger(__name__)

try:
    import cv2
    import numpy as np
    CV2_DISPONIBLE = True
except ImportError:  # OpenCV non installé : la vérification est ignorée
    CV2_DISPONIBLE = False
    logger.warning(
        "OpenCV (opencv-python) n'est pas installé : la vérification "
        "automatique des photos de CNI est désactivée. "
        "Installez-le via : pip install opencv-python")

# Seuils calibrés pour des photos de CNI prises au smartphone, en intérieur.
RESOLUTION_MIN = (500, 320)   # largeur, hauteur minimales en pixels
NETTETE_MIN = 60.0            # variance du Laplacien (plus haut = plus net)
LUMINOSITE_MIN = 40.0         # moyenne des niveaux de gris (0-255)
LUMINOSITE_MAX = 235.0

_face_cascade = None


def _get_face_cascade():
    """Charge le classifieur Haar Cascade de détection de visage fourni
    avec OpenCV, une seule fois, et le garde en cache mémoire."""
    global _face_cascade
    if _face_cascade is None:
        chemin_cascade = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        _face_cascade = cv2.CascadeClassifier(chemin_cascade)
    return _face_cascade


def analyser_piece_identite(chemin_image: str, attendre_visage: bool = False) -> dict:
    """Analyse une photo de pièce d'identité (CNI recto ou verso).

    Args:
        chemin_image: chemin du fichier image déjà copié sur le disque.
        attendre_visage: True pour le recto (qui porte la photo d'identité)
            afin de vérifier la présence d'un visage à titre indicatif ;
            False pour le verso (qui n'en comporte pas).

    Retourne un dict :
        {
            "disponible": bool,        # False si OpenCV n'est pas installé
            "valide": bool,             # False si un défaut bloquant est détecté
            "visage_detecte": bool | None,
            "nettete": float,
            "luminosite": float,
            "messages": [str, ...],     # anomalies à afficher au commerçant
        }
    """
    if not CV2_DISPONIBLE:
        return {"disponible": False, "valide": True, "visage_detecte": None,
                "nettete": None, "luminosite": None, "messages": []}

    image = cv2.imread(chemin_image)
    if image is None:
        return {"disponible": True, "valide": False, "visage_detecte": None,
                "nettete": 0.0, "luminosite": 0.0,
                "messages": ["Fichier image illisible ou corrompu. Veuillez réessayer."]}
    return analyser_image_array(image, attendre_visage=attendre_visage)


def analyser_image_array(image, attendre_visage: bool = False) -> dict:
    """Même analyse que analyser_piece_identite(), mais sur une image déjà
    décodée en mémoire (tableau numpy BGR, comme retourné par cv2.imread).
    Utilisée par l'API serveur, qui reçoit les photos en octets et ne doit
    jamais écrire une pièce d'identité en clair sur le disque avant analyse.
    Suppose OpenCV disponible (CV2_DISPONIBLE=True)."""
    messages = []
    hauteur, largeur = image.shape[:2]
    if largeur < RESOLUTION_MIN[0] or hauteur < RESOLUTION_MIN[1]:
        messages.append(
            f"Résolution trop faible ({largeur}x{hauteur}px) : reprenez la photo de plus près.")

    gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    nettete = float(cv2.Laplacian(gris, cv2.CV_64F).var())
    if nettete < NETTETE_MIN:
        messages.append("Photo floue : stabilisez le téléphone et reprenez la photo.")

    luminosite = float(np.mean(gris))
    if luminosite < LUMINOSITE_MIN:
        messages.append("Photo trop sombre : reprenez la photo dans un endroit mieux éclairé.")
    elif luminosite > LUMINOSITE_MAX:
        messages.append("Photo surexposée ou reflet de flash : évitez le flash direct sur la carte.")

    # La détection de visage (recto uniquement) reste indicative : un mauvais
    # angle ou une CNI ancienne peut faire échouer Haar Cascade sans que la
    # photo soit réellement inexploitable. Elle avertit donc sans bloquer.
    visage_detecte = None
    if attendre_visage:
        try:
            cascade = _get_face_cascade()
            visages = cascade.detectMultiScale(gris, scaleFactor=1.1, minNeighbors=5,
                                                minSize=(40, 40))
            visage_detecte = len(visages) > 0
            if not visage_detecte:
                messages.append(
                    "Aucun visage détecté sur cette photo : vérifiez qu'il s'agit bien du "
                    "recto de la CNI (côté avec la photo d'identité).")
        except Exception as e:
            logger.warning(f"Détection de visage indisponible: {e}")
            visage_detecte = None

    # Seuls la netteté, la luminosité et la résolution sont bloquants ;
    # l'absence de visage détecté n'est qu'un avertissement.
    defauts_bloquants = [m for m in messages if "Aucun visage" not in m]
    valide = len(defauts_bloquants) == 0

    return {"disponible": True, "valide": valide, "visage_detecte": visage_detecte,
            "nettete": round(nettete, 1), "luminosite": round(luminosite, 1),
            "messages": messages}
