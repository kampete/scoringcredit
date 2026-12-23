"""
Module partenaire — fournisseur de COMMERÇANTS (institution de financement,
type_fournisseur='commercants'). Réplique PartenaireWindow à l'identique :

  Onglet desktop          ->  Endpoint API
  ─────────────────────────────────────────────────────────────
  📄 Rapports              ->  GET  /partenaire/rapports
  👥 Clients (portefeuille)->  GET  /partenaire/clients
                               POST /partenaire/clients
                               GET  /partenaire/clients/{client_id}/historique
  🛍️ Financement           ->  GET  /partenaire/financement
                               POST /partenaire/financement/{demande_id}/decision
  🔔 Notifications         ->  GET  /partenaire/notifications
                               POST /partenaire/notifications/{id}/lu

NOTE fidèle au comportement actuel du desktop (à confirmer si voulu) :
PartenaireRapportsPage affiche TOUS les rapports de la plateforme, pas
seulement ceux des clients de ce partenaire — reproduit tel quel ici.

Messagerie : la messagerie (/messagerie/*) est disponible pour ce type de
partenaire (extension ajoutée à la demande — le desktop actuel n'a pas
d'onglet Messages dans PartenaireWindow). Contacts = commerçants du
portefeuille et demandeurs + admin. Voir api/routers/messagerie.py.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import Optional
import database
from api.deps import require_role

router = APIRouter(prefix="/partenaire", tags=["partenaire-commercants"])
_require_partenaire = require_role("partenaire")


def _partenaire(current_user: dict) -> dict:
    p = database.get_partenaire_by_user_id(current_user["id"])
    if not p:
        raise HTTPException(status_code=404, detail="Aucun profil partenaire associé à ce compte.")
    if p.get("type_fournisseur") == "agents":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ces routes concernent les fournisseurs de commerçants. "
                   "Utilisez /fournisseur-agents pour un fournisseur d'agents.",
        )
    return p


@router.get("/rapports")
def rapports(current_user: dict = Depends(_require_partenaire)):
    _partenaire(current_user)  # vérifie le type de partenaire, sans filtrer (fidèle au desktop)
    return database.get_all_rapports()


@router.get("/clients")
def clients(current_user: dict = Depends(_require_partenaire)):
    partenaire = _partenaire(current_user)
    return database.get_clients_partenaire(partenaire["id"])


@router.get("/clients/{client_id}/historique")
def historique_client(client_id: int, date_pret: str, current_user: dict = Depends(_require_partenaire)):
    """date_pret au format YYYY-MM-DD, comme saisi lors de l'ajout du client."""
    avant, apres = database.get_client_transactions_split(client_id, date_pret)
    return {"avant_pret": avant, "apres_pret": apres}


class AjouterClientRequest(BaseModel):
    client_id: int
    montant_pret: float
    date_pret: str  # YYYY-MM-DD
    date_remboursement: str  # YYYY-MM-DD
    notes: Optional[str] = None


@router.post("/clients", status_code=status.HTTP_201_CREATED)
def ajouter_client(payload: AjouterClientRequest, current_user: dict = Depends(_require_partenaire)):
    partenaire = _partenaire(current_user)
    if not database.get_client_by_id(payload.client_id):
        raise HTTPException(status_code=404, detail="Client introuvable.")
    database.add_client_partenaire(
        partenaire["id"], payload.client_id, payload.montant_pret,
        payload.date_pret, payload.notes, payload.date_remboursement,
    )
    return {"ok": True}


@router.get("/financement")
def financement(current_user: dict = Depends(_require_partenaire)):
    partenaire = _partenaire(current_user)
    return database.get_demandes_financement(
        type_demande="financement_stock", partenaire_id=partenaire["id"])


class DecisionRequest(BaseModel):
    statut: str  # "approuvé" ou "rejeté"
    commentaire: Optional[str] = None


@router.post("/financement/{demande_id}/decision")
def decider_financement(demande_id: int, payload: DecisionRequest, current_user: dict = Depends(_require_partenaire)):
    if payload.statut not in ("approuvé", "rejeté"):
        raise HTTPException(status_code=422, detail="statut doit être 'approuvé' ou 'rejeté'.")
    database.decision_demande_financement(
        demande_id=demande_id, statut=payload.statut,
        decision_par=current_user["id"], commentaire=payload.commentaire,
    )
    return {"ok": True}


@router.get("/notifications")
def notifications(current_user: dict = Depends(_require_partenaire)):
    partenaire = _partenaire(current_user)
    notifs = database.get_notifications_partenaire(partenaire["id"])
    non_lus = database.count_unread_notifications(partenaire["id"])
    return {"non_lus": non_lus, "notifications": notifs}


@router.post("/notifications/{notif_id}/lu")
def marquer_notification_lue(notif_id: int, current_user: dict = Depends(_require_partenaire)):
    database.marquer_notification_lue(notif_id)
    return {"ok": True}
