"""
Module partenaire — fournisseur d'AGENTS commerciaux (crédit électronique
Orange/MTN, type_fournisseur='agents'). Réplique FournisseurAgentsWindow :

  Onglet desktop              ->  Endpoint API
  ─────────────────────────────────────────────────────────────
  💰 Financement               ->  GET /fournisseur-agents/financement
  📈 Évolution des ventes      ->  GET /fournisseur-agents/ventes

Messages (💬) : déjà couvert par api/routers/messagerie.py, mais son
filtrage des contacts pour le rôle 'partenaire' doit répliquer
_contacts_fournisseur_agents() (filtré par opérateur fourni + département,
comme ici) — voir la note dans messagerie.py.
"""
from fastapi import APIRouter, Depends, HTTPException
import database
import stock_database as sdb
import financement_agents as fin_agents
from api.deps import require_role

router = APIRouter(prefix="/fournisseur-agents", tags=["fournisseur-agents"])
_require_fournisseur_agents = require_role("partenaire")


def _partenaire(current_user: dict) -> dict:
    p = database.get_partenaire_by_user_id(current_user["id"])
    if not p:
        raise HTTPException(status_code=404, detail="Aucun profil partenaire associé à ce compte.")
    if p.get("type_fournisseur") == "commercants":
        raise HTTPException(
            status_code=403,
            detail="Ces routes concernent les fournisseurs d'agents commerciaux. "
                   "Utilisez /partenaire pour un fournisseur de commerçants.",
        )
    return p


def _agents_filtres(partenaire: dict) -> list:
    """Reproduit exactement FournisseurAgentsVentesPage._agents_filtres."""
    operateur = partenaire.get("operateur_fournis")
    operateur = operateur if operateur and operateur != "Les deux" else None
    departement = partenaire.get("departement")
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    if operateur:
        agents = [a for a in agents if a.get("operateur") == operateur]
    if departement:
        agents = [a for a in agents if not a.get("departement") or a.get("departement") == departement]
    return agents


@router.get("/financement")
def financement(current_user: dict = Depends(_require_fournisseur_agents)):
    partenaire = _partenaire(current_user)
    operateur = partenaire.get("operateur_fournis")
    operateur = operateur if operateur and operateur != "Les deux" else None
    recos = fin_agents.recommandations_financement_tous_agents(operateur=operateur)
    synth = fin_agents.synthese_besoin_financement(operateur=operateur)
    return {"synthese": synth, "recommandations": recos}


@router.get("/ventes")
def ventes(current_user: dict = Depends(_require_fournisseur_agents)):
    partenaire = _partenaire(current_user)
    agents = _agents_filtres(partenaire)
    lignes = []
    total_vendu, total_restant, nb_objectif_atteint = 0.0, 0.0, 0
    for a in agents:
        montant_initial = a.get("stock_initial_cycle") or 0.0
        vendu_semaine = sdb.total_ventes_semaine_courante(a["id"])
        objectif = a.get("objectif_hebdomadaire") or montant_initial
        restant = max(0.0, objectif - vendu_semaine)
        progression = (vendu_semaine / objectif * 100) if objectif else 0.0
        total_vendu += vendu_semaine
        total_restant += restant
        if restant <= 0:
            nb_objectif_atteint += 1
        lignes.append({
            "agent_stock_id": a["id"],
            "nom": a.get("full_name") or a.get("username") or "—",
            "ville": a.get("ville"),
            "stock_initial_cycle": montant_initial,
            "vendu_cette_semaine": vendu_semaine,
            "objectif_hebdomadaire": objectif,
            "restant_a_ecouler": restant,
            "progression_pct": round(progression),
        })
    return {
        "total_vendu": total_vendu,
        "total_restant_a_ecouler": total_restant,
        "nb_agents": len(agents),
        "nb_objectif_atteint": nb_objectif_atteint,
        "agents": lignes,
    }
