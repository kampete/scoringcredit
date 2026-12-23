"""
Module admin — dashboard global et pilotage du modèle de scoring.

  Fonction desktop                     ->  Endpoint API
  ─────────────────────────────────────────────────────────────
  Statistiques globales (get_dashboard_stats, utilisées par
  DashboardPage)                        ->  GET  /admin/dashboard
  Paramètres > 🤖 Modèle IA — infos      ->  GET  /admin/model-info
  Paramètres > 🤖 Modèle IA — réentraîner -> POST /admin/train-model
  (nouveau côté API) liste des commerçants   -> GET  /admin/commercants
  (nouveau côté API) consulter une pièce     -> GET  /admin/commercants/{id}/pieces-identite/{piece}
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
import database
import ml_model
import pieces_identite
from api.deps import require_role
from api.routers.commercant import PieceNom, reponse_piece

router = APIRouter(prefix="/admin", tags=["admin"])
_require_admin = require_role("admin", "super_admin")


@router.get("/dashboard")
def dashboard(current_user: dict = Depends(_require_admin)):
    return database.get_dashboard_stats()


@router.get("/model-info")
def model_info(current_user: dict = Depends(_require_admin)):
    info = ml_model.get_model_info()
    if info is None:
        raise HTTPException(status_code=404, detail="Aucun modèle entraîné pour le moment.")
    return info


class TrainModelRequest(BaseModel):
    n_clients: int = 600
    test_size: float = 0.25


@router.post("/train-model")
def train_model(payload: TrainModelRequest, current_user: dict = Depends(_require_admin)):
    """
    Synchrone pour ce MVP (comme le fait le desktop, en arrière-plan via un
    QThread pour ne pas geler l'UI) : avec n_clients=600 par défaut,
    l'entraînement prend quelques secondes. Pour des volumes plus importants,
    il faudra passer par une tâche de fond (FastAPI BackgroundTasks ou une
    file de jobs) pour ne pas bloquer la requête HTTP — pas fait ici pour
    rester simple tant que ça reste rapide.
    """
    if payload.n_clients < 50:
        raise HTTPException(status_code=422, detail="n_clients doit être d'au moins 50 pour un entraînement significatif.")
    if not (0.05 <= payload.test_size <= 0.5):
        raise HTTPException(status_code=422, detail="test_size doit être compris entre 0.05 et 0.5.")
    try:
        metadata = ml_model.train_model(n_clients=payload.n_clients, test_size=payload.test_size)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Échec de l'entraînement : {e}")
    database.log_audit(current_user["id"], "MODELE_REENTRAINE",
                        details=f"n_clients={payload.n_clients}, metrics={metadata.get('metrics')}")
    return metadata


@router.get("/commercants")
def liste_commercants(search: str = "", current_user: dict = Depends(_require_admin)):
    """Commerçants inscrits (sans aucune référence de fichier), avec pour
    chacun l'indication des pièces d'identité fournies."""
    return [pieces_identite.masquer_references(c) for c in database.get_all_commercants(search)]


@router.get("/commercants/{commercant_id}/pieces-identite/{piece}")
def consulter_piece_identite(commercant_id: int, piece: PieceNom,
                             current_user: dict = Depends(_require_admin)):
    """Consultation d'une pièce d'identité par un administrateur. Chaque accès
    est écrit dans le journal d'audit (qui a regardé quelle pièce, quand)."""
    commercant = database.get_commercant_by_id(commercant_id)
    if not commercant:
        raise HTTPException(status_code=404, detail="Commerçant introuvable.")
    reference = commercant.get(piece)
    if not reference:
        raise HTTPException(status_code=404, detail="Cette pièce n'a pas été fournie.")
    database.log_audit(current_user["id"], "PIECE_IDENTITE_CONSULTEE", "commercants",
                       commercant_id, f"piece={piece} (par un administrateur)")
    return reponse_piece(reference)
