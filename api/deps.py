"""
Authentification des requêtes API via le système de tokens de session
DÉJÀ existant dans database.py (verify_session_token). On ne réinvente rien :
le desktop, le mobile et l'admin utiliseront tous le même mécanisme de token
que celui déjà en place, simplement transporté en HTTP au lieu d'être géré
en mémoire dans le process PyQt5.
"""
from fastapi import Header, HTTPException, status, Depends
import database


def get_current_user(authorization: str = Header(default=None)) -> dict:
    """
    Attend un header 'Authorization: Bearer <token>'.
    Retourne le dict utilisateur (id, username, full_name, role) si le token
    est valide, sinon lève une 401.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token manquant. Envoyer 'Authorization: Bearer <token>'.",
        )
    token = authorization.removeprefix("Bearer ").strip()
    user = database.verify_session_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalide ou expiré. Reconnexion nécessaire.",
        )
    # On garde le token courant sous la main : utile pour invalidate_session()
    user["_token"] = token
    return user


def require_role(*roles: str):
    """
    Fabrique une dépendance qui vérifie que l'utilisateur courant (déjà
    authentifié par get_current_user) a bien un des rôles autorisés.
    Usage : Depends(require_role("admin", "agent"))
    """
    def dependency(current_user: dict = Depends(get_current_user)) -> dict:
        if current_user["role"] not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Accès réservé aux rôles: {', '.join(roles)}.",
            )
        return current_user
    return dependency
