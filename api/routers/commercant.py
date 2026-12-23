"""
Module commerçant — doit couvrir EXACTEMENT les mêmes fonctionnalités que
CommercantWindow dans l'app desktop (main.py), ni plus ni moins :

  CommercantWindow desktop          ->  Endpoint API
  ─────────────────────────────────────────────────────────────────────
  Onglet "Transactions"             ->  GET  /commercant/transactions
  Onglet "Mon Score" (+ bandeau)    ->  GET  /commercant/moi
  Onglet "Financement"              ->  GET  /commercant/fournisseurs
                                         POST /commercant/financement
                                         GET  /commercant/financement
  Onglet "Message" (vers admin)     ->  POST /commercant/message
                                         GET  /commercant/messages/envoyes
  Onglet "Boîte de réception"       ->  GET  /commercant/inbox
                                         POST /commercant/inbox/{id}/lu
  Onglet "Mon Rapport"              ->  GET  /commercant/rapport
  "Supprimer mon compte" (sidebar)  ->  POST /commercant/demander-suppression
  (nouveau côté API)                ->  GET  /commercant/pieces-identite
                                         GET  /commercant/pieces-identite/{piece}
                                         PUT  /commercant/pieces-identite/{piece}
"""
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from typing import Literal, Optional
import database
import pieces_identite
from api.deps import require_role

router = APIRouter(prefix="/commercant", tags=["commercant"])
_require_commercant = require_role("commercant")


def _client_id(current_user: dict) -> int:
    client = database.get_client_by_user_id(current_user["id"])
    if not client:
        raise HTTPException(status_code=404, detail="Aucun profil client associé à ce compte.")
    return client["id"]


@router.get("/moi")
def moi(current_user: dict = Depends(_require_commercant)):
    """Équivalent de l'onglet 'Mon Score' + le bandeau d'infos commerce
    injecté par CommercantWindow._inject_business_banner()."""
    client_id = _client_id(current_user)
    client = database.get_client_by_id(client_id)
    commercant = pieces_identite.masquer_references(
        database.get_commercant_by_user_id(current_user["id"]))
    score = database.get_latest_score(client_id)
    return {"client": client, "commercant": commercant, "score": score}


@router.get("/transactions")
def transactions(limit: int = 300, current_user: dict = Depends(_require_commercant)):
    client_id = _client_id(current_user)
    return database.get_client_transactions(client_id, limit)


@router.get("/fournisseurs")
def fournisseurs(current_user: dict = Depends(_require_commercant)):
    """Fournisseurs (banques/IMF) auxquels adresser une demande de financement."""
    return database.get_fournisseurs_commercants()


class DemandeFinancementRequest(BaseModel):
    montant_demande: float
    duree_mois: int
    articles_a_financer: str
    fournisseur_id: int
    motif: Optional[str] = None


@router.post("/financement", status_code=status.HTTP_201_CREATED)
def creer_demande_financement(payload: DemandeFinancementRequest, current_user: dict = Depends(_require_commercant)):
    client_id = _client_id(current_user)
    if not payload.articles_a_financer.strip() or not payload.montant_demande:
        raise HTTPException(status_code=422, detail="Montant et articles à financer sont obligatoires.")
    latest_score = database.get_latest_score(client_id)
    score_id = latest_score.get("id") if latest_score else None
    demande_id = database.create_demande_financement(
        client_id=client_id, montant_demande=payload.montant_demande,
        duree_mois=payload.duree_mois, motif=payload.motif,
        articles_a_financer=payload.articles_a_financer, score_id=score_id,
        partenaire_id=payload.fournisseur_id, type_demande="financement_stock",
    )
    return {"id": demande_id}


@router.get("/financement")
def historique_financement(current_user: dict = Depends(_require_commercant)):
    client_id = _client_id(current_user)
    return [d for d in database.get_demandes_credit_by_client(client_id)
            if d.get("type_demande") == "financement_stock"]


class MessageRequest(BaseModel):
    sujet: Optional[str] = None
    contenu: str


@router.post("/message", status_code=status.HTTP_201_CREATED)
def envoyer_message(payload: MessageRequest, current_user: dict = Depends(_require_commercant)):
    if not payload.contenu.strip():
        raise HTTPException(status_code=422, detail="Le message ne peut pas être vide.")
    client_id = _client_id(current_user)
    msg_id = database.envoyer_message(current_user["id"], client_id, payload.sujet, payload.contenu)
    return {"id": msg_id}


@router.get("/messages/envoyes")
def messages_envoyes(current_user: dict = Depends(_require_commercant)):
    return database.get_messages_client(current_user["id"])


@router.get("/inbox")
def inbox(current_user: dict = Depends(_require_commercant)):
    return database.get_messages_recus_client(current_user["id"])


@router.post("/inbox/{message_id}/lu")
def marquer_lu(message_id: int, current_user: dict = Depends(_require_commercant)):
    database.marquer_message_lu(message_id)
    return {"ok": True}


@router.get("/rapport")
def rapport(current_user: dict = Depends(_require_commercant)):
    client_id = _client_id(current_user)
    rapport_signe = database.get_rapport_signe_for_client(client_id)
    if not rapport_signe:
        raise HTTPException(status_code=404, detail="Aucun rapport signé disponible pour le moment.")
    database.log_audit(current_user["id"], "RAPPORT_TELECHARGE", "clients", client_id)
    return rapport_signe


@router.post("/demander-suppression")
def demander_suppression(current_user: dict = Depends(_require_commercant)):
    client_id = _client_id(current_user)
    database.demander_suppression_compte(client_id, demandeur_id=current_user["id"])
    return {"ok": True}


# ─── Pièces d'identité (CNI commerçant + témoin) ─────────────────────────────

PieceNom = Literal["cni_recto", "cni_verso", "temoin1_cni_recto", "temoin1_cni_verso"]


def _commercant_courant(current_user: dict) -> dict:
    # L'identifiant vient TOUJOURS du token, jamais d'un paramètre d'URL :
    # un commerçant ne peut donc jamais atteindre les pièces d'un autre.
    commercant = database.get_commercant_by_user_id(current_user["id"])
    if not commercant:
        raise HTTPException(status_code=404, detail="Aucun profil commerçant associé à ce compte.")
    return commercant


def reponse_piece(reference: str) -> Response:
    """Réponse HTTP pour une pièce d'identité : jamais mise en cache (ni par
    le navigateur, ni par un proxy), jamais interprétée autrement que comme image."""
    try:
        octets, media_type = pieces_identite.lire(reference)
    except pieces_identite.PieceIntrouvable:
        raise HTTPException(status_code=404, detail="Fichier de la pièce d'identité introuvable.")
    return Response(content=octets, media_type=media_type, headers={
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": 'inline; filename="piece-identite"',
    })


@router.get("/pieces-identite")
def statut_pieces_identite(current_user: dict = Depends(_require_commercant)):
    """Quelles pièces sont enregistrées (booléens uniquement, aucune référence)."""
    commercant = _commercant_courant(current_user)
    return pieces_identite.masquer_references(commercant)["pieces_identite"]


@router.get("/pieces-identite/{piece}")
def lire_ma_piece_identite(piece: PieceNom, current_user: dict = Depends(_require_commercant)):
    commercant = _commercant_courant(current_user)
    reference = commercant.get(piece)
    if not reference:
        raise HTTPException(status_code=404, detail="Cette pièce n'a pas été fournie.")
    database.log_audit(current_user["id"], "PIECE_IDENTITE_CONSULTEE", "commercants",
                       commercant["id"], f"piece={piece} (par le titulaire)")
    return reponse_piece(reference)


@router.put("/pieces-identite/{piece}")
def remplacer_ma_piece_identite(piece: PieceNom, fichier: UploadFile = File(...),
                                current_user: dict = Depends(_require_commercant)):
    """Remplace une pièce (CNI expirée, photo à refaire). Mêmes contrôles qu'à
    l'inscription ; l'ancien fichier n'est effacé qu'une fois le nouveau
    enregistré en base."""
    commercant = _commercant_courant(current_user)
    try:
        donnees = pieces_identite.lire_flux(fichier.file)
        prete = pieces_identite.preparer(
            donnees, attendre_visage=pieces_identite.PIECES_TELEVERSABLES[piece])
    except pieces_identite.PieceRejetee as e:
        raise HTTPException(status_code=422, detail={
            "message": "Photo refusée. Reprenez-la.",
            "pieces": {piece: {"code": e.code, "messages": e.messages}}})

    nouvelle = pieces_identite.stocker(prete)
    try:
        ancienne = database.update_commercant_piece_identite(commercant["id"], piece, nouvelle)
    except Exception:
        pieces_identite.supprimer(nouvelle)
        raise
    pieces_identite.supprimer(ancienne)
    database.log_audit(current_user["id"], "PIECE_IDENTITE_REMPLACEE", "commercants",
                       commercant["id"], f"piece={piece}")
    return {"ok": True, "piece": piece, "avertissements": prete.avertissements}
