# =============================================================================
# CréditScore AI Cameroun - Migration : chiffrement rétroactif des données
# =============================================================================
"""
À lancer UNE SEULE FOIS après avoir déployé security_utils.py sur une base
qui contient déjà des clients (CNI / dates de naissance en clair).

Usage :
    python migrate_encrypt_data.py

Fait automatiquement une sauvegarde avant de modifier quoi que ce soit.
Sans danger en cas de double exécution (le chiffrement est idempotent).
"""
import database as db
from security_utils import migrate_encrypt_existing_data


def main():
    print("Sauvegarde de la base avant migration...")
    backup_path = db.backup_database()
    print(f"  -> Sauvegarde créée : {backup_path}")

    print("Chiffrement rétroactif des CNI / dates de naissance...")
    n = migrate_encrypt_existing_data(db)
    print(f"\n✅ Migration terminée : {n} client(s) mis à jour.")
    print("En cas de problème, restaurez la sauvegarde ci-dessus.")


if __name__ == "__main__":
    main()
