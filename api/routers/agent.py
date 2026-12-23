"""
Module agent — doit couvrir EXACTEMENT les mêmes fonctionnalités que ce que
voit un agent connecté dans l'app desktop (main.py), ni plus ni moins :

  Page desktop (rôle agent)         ->  Endpoint API
  ─────────────────────────────────────────────────────────────────────
  📊 Tableau de bord                ->  GET  /agent/dashboard
  🧑‍💼 Agents Commerciaux (Orange/MTN) -> GET  /agent/pairs
     -> clients fictifs d'un agent  ->  GET  /agent/pairs/{agent_stock_id}/clients-fictifs
  📦 Mon Stock                      ->  GET  /agent/stock
     -> bandeau consentement        ->  POST /agent/consentement
     -> "Déclarer mon approvisionnement" -> POST /agent/approvisionnement
     -> "Enregistrer une vente"     ->  POST /agent/vente

Messages (💬) : déjà couvert par api/routers/messagerie.py (contacts déjà
filtrés pour le rôle agent), pas dupliqué ici.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import Optional
import database
import stock_database as sdb
import agents_commerciaux as ac
import financement_agents as fin_agents
from api.deps import require_role

router = APIRouter(prefix="/agent", tags=["agent"])
_require_agent = require_role("agent")


# ── 📊 Tableau de bord (mêmes calculs que AgentsDashboardPage.refresh) ──────
@router.get("/dashboard")
def dashboard(current_user: dict = Depends(_require_agent)):
    agents = sdb.get_tous_agents_stock(actifs_seulement=False)
    lignes = []
    total_approvisionnement = 0.0
    total_objectif = 0.0
    for a in agents:
        recu = sdb.total_approvisionnement_recu(a["id"])
        objectif = a.get("objectif_hebdomadaire") or 0.0
        if not objectif:
            reco = fin_agents.recommander_financement_agent(a["id"])
            if "erreur" not in reco:
                objectif = reco.get("montant_recommande_financement") or 0.0
        vendu_semaine = sdb.total_ventes_semaine_courante(a["id"])
        total_approvisionnement += recu
        total_objectif += objectif
        lignes.append({
            "agent_stock_id": a["id"],
            "nom": a.get("full_name") or a.get("username") or "—",
            "operateur": a.get("operateur"),
            "ville": a.get("ville"),
            "approvisionnement_recu": recu,
            "objectif_hebdomadaire": objectif or None,
            "vendu_semaine": vendu_semaine,
            "progression_pct": min(100, round(100 * vendu_semaine / objectif)) if objectif else None,
        })
    return {
        "nb_agents": len(agents),
        "total_approvisionnement_recu": total_approvisionnement,
        "total_objectif_hebdomadaire": total_objectif,
        "agents": lignes,
    }


# ── 🧑‍💼 Agents Commerciaux : vue Orange/MTN (AgentsCommerciauxPage) ───────
@router.get("/pairs")
def pairs(current_user: dict = Depends(_require_agent)):
    groupes = ac.get_agents_par_operateur()
    agents_orange, agents_mtn, autres = [], [], []
    for operateur, agents in groupes.items():
        cible = agents_orange if "orange" in operateur.lower() else \
            (agents_mtn if "mtn" in operateur.lower() else autres)
        for agent in agents:
            resume = ac.resume_ventes_agent(agent["id"])
            cible.append({
                "agent_stock_id": agent["id"],
                "nom": agent.get("full_name") or agent.get("username") or "—",
                "numero_commercial": agent.get("numero_commercial"),
                "ville": agent.get("ville"),
                "vendu_aujourdhui": resume["vendu_aujourdhui"],
                "vendu_7_jours": resume["vendu_7_derniers_jours"],
                "vendu_31_jours": resume["vendu_31_derniers_jours"],
                "clients_distincts": resume["nb_clients_distincts"],
            })
    return {"orange": agents_orange, "mtn": agents_mtn, "autres": autres}


@router.get("/pairs/{agent_stock_id}/clients-fictifs")
def clients_fictifs(agent_stock_id: int, current_user: dict = Depends(_require_agent)):
    return ac.get_clients_fictifs_agent(agent_stock_id)


# ── 📦 Mon Stock (AgentStockPage) ───────────────────────────────────────────
@router.get("/stock")
def mon_stock(current_user: dict = Depends(_require_agent)):
    row = database.get_connection().execute(
        "SELECT autorisation_acces_messages FROM users WHERE id=?", (current_user["id"],)
    ).fetchone()
    autorisation_donnee = bool(row[0]) if row else False

    blocs = []
    for agent_stock in sdb.get_tous_agent_stock_par_user(current_user["id"]):
        montant_initial = agent_stock.get("stock_initial_cycle") or 0.0
        vendu_semaine = sdb.total_ventes_semaine_courante(agent_stock["id"])
        objectif = agent_stock.get("objectif_hebdomadaire") or montant_initial
        dernier_reappro = sdb.dernier_reapprovisionnement(agent_stock["id"])
        date_reappro = agent_stock.get("date_debut_cycle")
        if dernier_reappro and dernier_reappro.get("date_mouvement"):
            date_reappro = dernier_reappro["date_mouvement"]
        blocs.append({
            "agent_stock_id": agent_stock["id"],
            "operateur": agent_stock["operateur"],
            "numero_commercial": agent_stock.get("numero_commercial"),
            "montant_initial_approvisionnement": montant_initial,
            "date_dernier_approvisionnement": date_reappro,
            "stock_actuel": agent_stock.get("stock_actuel") or 0.0,
            "vendu_cette_semaine": vendu_semaine,
            "objectif_hebdomadaire": objectif,
            "reste_a_ecouler": max(0.0, objectif - vendu_semaine),
            "progression_pct": min(100, round(100 * vendu_semaine / objectif)) if objectif else 0,
        })
    return {"autorisation_acces_messages": autorisation_donnee, "stocks": blocs}


@router.post("/consentement")
def autoriser_acces_messages(current_user: dict = Depends(_require_agent)):
    database.definir_autorisation_acces_messages(current_user["id"], True)
    return {"ok": True}


class ApprovisionnementRequest(BaseModel):
    operateur: str
    ville: str
    quartier: Optional[str] = None
    montant: float


@router.post("/approvisionnement", status_code=status.HTTP_201_CREATED)
def declarer_approvisionnement(payload: ApprovisionnementRequest, current_user: dict = Depends(_require_agent)):
    if payload.montant <= 0:
        raise HTTPException(status_code=422, detail="Le montant doit être positif.")
    agent_stock_id = sdb.creer_ou_maj_agent_stock(
        user_id=current_user["id"], operateur=payload.operateur,
        ville=payload.ville, quartier=payload.quartier, stock_initial=payload.montant,
    )
    database.log_audit(current_user["id"], "AGENT_DECLARE_APPROVISIONNEMENT",
                        details=f"{payload.montant} FCFA ({payload.operateur})")
    return {"agent_stock_id": agent_stock_id}


class VenteRequest(BaseModel):
    agent_stock_id: int
    montant: float
    numero_client_fictif: Optional[str] = None


@router.post("/vente", status_code=status.HTTP_201_CREATED)
def enregistrer_vente(payload: VenteRequest, current_user: dict = Depends(_require_agent)):
    mes_stocks_ids = {s["id"] for s in sdb.get_tous_agent_stock_par_user(current_user["id"])}
    if payload.agent_stock_id not in mes_stocks_ids:
        raise HTTPException(status_code=403, detail="Ce stock n'appartient pas à votre compte.")
    if payload.montant <= 0:
        raise HTTPException(status_code=422, detail="Le montant vendu doit être positif.")
    try:
        result = sdb.enregistrer_vente(
            agent_stock_id=payload.agent_stock_id, montant=payload.montant,
            source="manuel", numero_client_fictif=payload.numero_client_fictif,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return result
