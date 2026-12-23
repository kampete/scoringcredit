from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from typing import Literal, Optional
import database
import pieces_identite
from api.deps import get_current_user
from api.ratelimit import limite_inscription, limite_verification

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(payload: LoginRequest):
    """
    Utilisé par les 3 clients (desktop admin, mobile agent/commerçant/fournisseur).
    Réutilise authenticate_user() telle quelle : mêmes règles de verrouillage
    après N tentatives, même génération de token que dans l'app desktop.
    """
    result = database.authenticate_user(payload.username, payload.password)
    if result is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Identifiants incorrects.")
    if "error" in result:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Compte verrouillé jusqu'à {result['until']} (trop de tentatives).",
        )
    return result


@router.post("/logout")
def logout(current_user: dict = Depends(get_current_user)):
    database.invalidate_session(current_user["_token"])
    return {"ok": True}


@router.get("/me")
def me(current_user: dict = Depends(get_current_user)):
    return {k: v for k, v in current_user.items() if not k.startswith("_")}


def _detail_rejet(rejets: dict) -> dict:
    """Format d'erreur unique pour tous les refus de pièces d'identité : le
    client mobile sait ainsi exactement QUELLE photo reprendre et pourquoi."""
    return {
        "message": "Une ou plusieurs pièces d'identité sont refusées. Reprenez les photos indiquées.",
        "pieces": {cle: {"code": e.code, "messages": e.messages} for cle, e in rejets.items()},
    }


@router.post("/pieces-identite/verifier", dependencies=[Depends(limite_verification)])
def verifier_piece_identite(
    fichier: UploadFile = File(...),
    piece: Literal["recto", "verso"] = Form("recto"),
):
    """Pré-vérification d'UNE photo (flou, luminosité, résolution, visage)
    pendant que l'utilisateur remplit le formulaire, comme le fait déjà le
    desktop. NE STOCKE RIEN : la photo est analysée en mémoire puis oubliée.
    Répond toujours 200 ; c'est `valide` qui dit si la photo est acceptable."""
    try:
        donnees = pieces_identite.lire_flux(fichier.file)
    except pieces_identite.PieceRejetee as e:
        return {"disponible": True, "valide": False, "messages": e.messages}
    return pieces_identite.verifier(donnees, attendre_visage=(piece == "recto"))


@router.post("/register/commercant", status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(limite_inscription)])
def register_commercant(
    username: str = Form(...),
    password: str = Form(...),
    full_name: str = Form(...),
    nom_commerce: str = Form(...),
    ville: str = Form(...),
    secteur_activite: Optional[str] = Form(None),
    type_articles: Optional[str] = Form(None),
    quartier: Optional[str] = Form(None),
    telephone: Optional[str] = Form(None),
    email: Optional[str] = Form(None),
    numero_marchand: Optional[str] = Form(None),
    objectif_financement: Optional[str] = Form(None),
    region: Optional[str] = Form(None),
    departement: Optional[str] = Form(None),
    arrondissement: Optional[str] = Form(None),
    temoin1_nom: str = Form(...),
    cni_recto: UploadFile = File(...),
    cni_verso: UploadFile = File(...),
    temoin1_cni_recto: UploadFile = File(...),
    temoin1_cni_verso: UploadFile = File(...),
):
    """Inscription commerçant en multipart/form-data : champs texte + 4 photos
    (CNI du commerçant recto/verso, CNI du témoin recto/verso).

    Tout-ou-rien : si une seule photo est refusée, RIEN n'est enregistré (ni
    compte, ni fichier) et la réponse 422 liste toutes les photos à reprendre.
    """
    fichiers = {
        "cni_recto": cni_recto, "cni_verso": cni_verso,
        "temoin1_cni_recto": temoin1_cni_recto, "temoin1_cni_verso": temoin1_cni_verso,
    }

    # 1) Valider + nettoyer les 4 photos EN MÉMOIRE (rien sur le disque encore).
    pretes, rejets = {}, {}
    for cle, upload in fichiers.items():
        try:
            donnees = pieces_identite.lire_flux(upload.file)
            pretes[cle] = pieces_identite.preparer(
                donnees, attendre_visage=pieces_identite.PIECES_TELEVERSABLES[cle])
        except pieces_identite.PieceRejetee as e:
            rejets[cle] = e
    if rejets:
        raise HTTPException(status_code=422, detail=_detail_rejet(rejets))

    # 2) Écrire les fichiers chiffrés, puis créer le compte avec les références.
    references = {}
    try:
        for cle, piece in pretes.items():
            references[cle] = pieces_identite.stocker(piece)
        result = database.register_commercant(
            username=username, password=password, full_name=full_name,
            nom_commerce=nom_commerce, ville=ville, secteur_activite=secteur_activite,
            type_articles=type_articles, quartier=quartier, telephone=telephone,
            email=email, numero_marchand=numero_marchand,
            objectif_financement=objectif_financement, region=region,
            departement=departement, arrondissement=arrondissement,
            temoin1_nom=temoin1_nom, **references)
    except Exception:
        for ref in references.values():
            pieces_identite.supprimer(ref)
        raise

    # 3) Inscription refusée (pseudo déjà pris, mot de passe trop court...) :
    #    ne laisser aucune photo orpheline sur le serveur.
    if not result.get("success"):
        for ref in references.values():
            pieces_identite.supprimer(ref)
        raise HTTPException(status_code=422, detail=result.get("error", "Inscription refusée."))

    result["pieces_identite"] = {cle: {"avertissements": p.avertissements} for cle, p in pretes.items()}
    return result
