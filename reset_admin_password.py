# =============================================================================
# CréditScore AI Cameroun - Changer / vérifier les mots de passe administrateur
# =============================================================================
"""
Sert à corriger les bases créées AVANT la suppression des mots de passe par
défaut en dur (NDAPPA, aisatou, superbe), et plus généralement à changer le mot
de passe d'un compte en cas de besoin (oubli, départ d'un collaborateur...).

Usage :
    python reset_admin_password.py --check             # liste les comptes encore vulnérables
    python reset_admin_password.py NDAPPA              # demande le nouveau mot de passe (invisible)
    python reset_admin_password.py NDAPPA --password-env NOUVEAU_MDP   # non interactif (scripts)

Le nouveau mot de passe doit faire 12 caractères minimum, ne pas contenir le nom
d'utilisateur et ne pas être un ancien mot de passe par défaut. Le changement
déconnecte toutes les sessions ouvertes du compte, lève un éventuel
verrouillage, et est inscrit dans le journal d'audit.

Code de sortie de --check : 0 = aucun compte vulnérable, 1 = au moins un.
"""
import argparse
import getpass
import os
import sys

import database as db


def changer_mot_de_passe(username: str, nouveau: str) -> None:
    """Change le mot de passe ; lève ValueError si le compte est inconnu ou le mot de passe trop faible."""
    erreur = db.valider_mot_de_passe_admin(nouveau, username)
    if erreur:
        raise ValueError(erreur)
    conn = db.get_connection()
    try:
        user = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if not user:
            raise ValueError(f"Compte inconnu : {username}")
        conn.execute("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                     (db.hash_password(nouveau), user["id"]))
        # Toute session ouverte avec l'ancien mot de passe (éventuellement par un
        # intrus) est coupée immédiatement.
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
        conn.commit()
        uid = user["id"]
    finally:
        conn.close()
    db.log_audit(None, "ADMIN_PASSWORD_RESET", "users", uid, "Mot de passe changé via reset_admin_password.py")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("username", nargs="?", help="compte dont il faut changer le mot de passe")
    parser.add_argument("--check", action="store_true", help="liste les comptes avec mot de passe par défaut, sans rien modifier")
    parser.add_argument("--password-env", metavar="VARIABLE",
                        help="lit le nouveau mot de passe dans cette variable d'environnement (mode non interactif)")
    args = parser.parse_args(argv)

    if args.check:
        vulnerables = _comptes_vulnerables()
        if vulnerables:
            print("⚠ Mot de passe par défaut encore actif : " + ", ".join(vulnerables))
            return 1
        print("✓ Aucun compte n'utilise un mot de passe par défaut.")
        return 0

    if not args.username:
        parser.error("indiquez un compte, ou utilisez --check")

    if args.password_env:
        nouveau = os.environ.get(args.password_env, "")
    else:
        nouveau = getpass.getpass(f"Nouveau mot de passe pour {args.username} : ")
        if nouveau != getpass.getpass("Confirmez : "):
            print("Les deux saisies diffèrent. Rien n'a été modifié.")
            return 2
    try:
        changer_mot_de_passe(args.username, nouveau)
    except ValueError as e:
        print(f"Refusé : {e}")
        return 2
    print(f"✓ Mot de passe de {args.username} changé ; ses sessions ouvertes ont été fermées.")
    return 0


def _comptes_vulnerables() -> list:
    """Comme db.verifier_mots_de_passe_par_defaut(), mais sans jamais lever d'exception."""
    conn = db.get_connection()
    try:
        return [u for u, ancien in db._ANCIENS_MOTS_DE_PASSE_PAR_DEFAUT.items()
                if (r := conn.execute("SELECT password_hash FROM users WHERE username=?", (u,)).fetchone())
                and db.verify_password(ancien, r["password_hash"])]
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
