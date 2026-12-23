from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import Optional
import database
import stock_database
from api.deps import get_current_user

router = APIRouter(prefix="/messagerie", tags=["messagerie"])


@router.get("/contacts")
def contacts(current_user: dict = Depends(get_current_user)):
    """
    Règles de contacts par rôle :
    - agent -> ses fournisseurs d'agents (filtrés sur son opérateur) + admin
    - fournisseur d'agents -> les agents (filtrés sur son réseau fourni) + admin
    - fournisseur de commerçants -> les commerçants de son portefeuille et
      demandeurs + admin (NOUVEAU : n'existe pas dans le desktop actuel)
    - commerçant -> le(s) fournisseur(s) avec qui il a une demande de
      financement + admin (NOUVEAU, symétrique du point précédent)
    - admin -> tous les agents + tous les fournisseurs
    """
    role = current_user["role"]
    result = []

    if role == "agent":
        # Un agent peut avoir jusqu'à 2 lignes de stock (Orange/MTN) : on
        # récupère tous ses opérateurs pour ne rien exclure côté fournisseurs.
        stocks = stock_database.get_tous_agent_stock_par_user(current_user["id"])
        operateurs = {s["operateur"] for s in stocks if s.get("operateur")}
        vus = set()
        for op in (operateurs or {None}):
            for f in database.get_fournisseurs_agents(operateur=op):
                if f["user_id"] not in vus:
                    vus.add(f["user_id"])
                    result.append({"id": f["user_id"], "nom": f["nom_institution"], "type": "partenaire"})
        result.append({"id": None, "nom": "Administrateur du système", "type": "admin"})

    elif role == "partenaire":
        partenaire = database.get_partenaire_by_user_id(current_user["id"]) or {}
        if partenaire.get("type_fournisseur") == "commercants":
            # Nouveau (n'existait pas dans le desktop) : un fournisseur de
            # commerçants peut échanger avec les commerçants de son
            # portefeuille et ceux ayant une demande de financement en cours
            # chez lui, ainsi qu'avec l'administrateur.
            vus = set()
            for cl in database.get_clients_partenaire(partenaire["id"]):
                client = database.get_client_by_id(cl["client_id"])
                if client and client.get("user_id") and client["user_id"] not in vus:
                    vus.add(client["user_id"])
                    nom = f"{client.get('prenom','')} {client.get('nom','')}".strip()
                    result.append({"id": client["user_id"], "nom": nom or "—", "type": "commercant"})
            for d in database.get_demandes_financement(
                    type_demande="financement_stock", partenaire_id=partenaire["id"]):
                client = database.get_client_by_id(d["client_id"])
                if client and client.get("user_id") and client["user_id"] not in vus:
                    vus.add(client["user_id"])
                    nom = f"{client.get('prenom','')} {client.get('nom','')}".strip()
                    result.append({"id": client["user_id"], "nom": nom or "—", "type": "commercant"})
            result.append({"id": None, "nom": "Administrateur du système", "type": "admin"})
            return result
        # Fournisseur d'agents : reproduit _contacts_fournisseur_agents
        # (agents filtrés par réseau fourni + département) + admin.
        operateur_fournis = partenaire.get("operateur_fournis")
        operateur_fournis = operateur_fournis if operateur_fournis and operateur_fournis != "Les deux" else None
        departement_fournis = partenaire.get("departement")
        agents = stock_database.get_tous_agents_stock(actifs_seulement=True)
        if operateur_fournis:
            agents = [a for a in agents if a.get("operateur") == operateur_fournis]
        if departement_fournis:
            agents = [a for a in agents if not a.get("departement") or a.get("departement") == departement_fournis]
        vus = set()
        for a in agents:
            if a["user_id"] not in vus:
                vus.add(a["user_id"])
                result.append({"id": a["user_id"], "nom": a.get("full_name") or a.get("username"), "type": "agent"})
        result.append({"id": None, "nom": "Administrateur du système", "type": "admin"})

    elif role == "commercant":
        # Nouveau (n'existait pas dans le desktop) : le commerçant peut
        # contacter le(s) fournisseur(s) de commerçants avec qui il a une
        # demande de financement en cours, en plus de l'admin (déjà
        # disponible séparément via /commercant/message).
        client = database.get_client_by_user_id(current_user["id"])
        vus = set()
        if client:
            for d in database.get_demandes_credit_by_client(client["id"]):
                if d.get("type_demande") != "financement_stock" or not d.get("partenaire_id"):
                    continue
                partenaire = database.get_partenaire_by_id(d["partenaire_id"])
                if partenaire and partenaire["user_id"] not in vus:
                    vus.add(partenaire["user_id"])
                    result.append({"id": partenaire["user_id"], "nom": partenaire["nom_institution"], "type": "partenaire"})
        result.append({"id": None, "nom": "Administrateur du système", "type": "admin"})

    elif role in ("admin", "super_admin"):
        for a in database.get_tous_agents_utilisateurs():
            result.append({"id": a["id"], "nom": a["full_name"], "type": "agent"})
        for f in database.get_fournisseurs_agents():
            result.append({"id": f["user_id"], "nom": f["nom_institution"], "type": "partenaire"})

    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La messagerie n'est pas disponible pour ce rôle.",
        )

    return result


@router.get("/conversation")
def conversation(
    autre_id: Optional[int] = None,
    autre_role: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    msgs = database.get_conversation_messagerie(
        user_id=current_user["id"],
        autre_id=autre_id,
        autre_role=autre_role,
        user_role=current_user["role"],
    )
    database.marquer_conversation_lue(
        user_id=current_user["id"],
        autre_id=autre_id,
        autre_role=autre_role,
        user_role=current_user["role"],
    )
    return msgs


class EnvoyerMessageRequest(BaseModel):
    contenu: str
    sujet: Optional[str] = None
    destinataire_id: Optional[int] = None
    destinataire_role: Optional[str] = None


@router.post("/envoyer")
def envoyer(payload: EnvoyerMessageRequest, current_user: dict = Depends(get_current_user)):
    if not payload.contenu.strip():
        raise HTTPException(status_code=422, detail="Le message ne peut pas être vide.")
    msg_id = database.envoyer_message_agent(
        expediteur_id=current_user["id"],
        contenu=payload.contenu,
        sujet=payload.sujet,
        destinataire_id=payload.destinataire_id,
        destinataire_role=payload.destinataire_role,
    )
    return {"id": msg_id}


@router.get("/non-lus")
def non_lus(current_user: dict = Depends(get_current_user)):
    n = database.count_messages_non_lus(current_user["id"], role=current_user["role"])
    return {"non_lus": n}
