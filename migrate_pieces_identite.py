# =============================================================================
# CréditScore AI Cameroun - Migration : chiffrement des pièces d'identité existantes
# =============================================================================
"""
À lancer sur une base qui contient déjà des commerçants inscrits AVANT la
gestion sécurisée des pièces d'identité. Deux anciens formats sont convertis :

  - chemin d'un fichier EN CLAIR dans data/pieces_identite/ (écrit par
    l'inscription desktop) ;
  - image en base64 stockée directement dans la base (première version de
    l'API, avant l'upload de fichiers).

Pour chaque pièce : contrôle du format, nettoyage (métadonnées EXIF retirées,
côté max. 2000 px), chiffrement, mise à jour de la référence en base, PUIS
suppression du fichier en clair. Sans danger en cas de double exécution
(les pièces déjà converties sont ignorées).

Usage :
    python migrate_pieces_identite.py --dry-run          # simulation, ne modifie rien
    python migrate_pieces_identite.py                    # migration réelle
    python migrate_pieces_identite.py --garder-originaux # ne supprime pas les fichiers en clair

À relancer périodiquement tant que le desktop écrit encore directement dans
la base (il enregistre toujours ses CNI en clair) — jusqu'à ce que le client
desktop passe par l'API.
"""
import argparse
import base64
import logging

import database as db
import pieces_identite as pi

logger = logging.getLogger(__name__)


def _octets_legacy(valeur: str):
    """Retourne (octets, chemin_fichier_ou_None) pour un ancien format, ou (None, None)."""
    chemin = pi._chemin_legacy(valeur)
    if chemin is not None:
        return chemin.read_bytes(), chemin
    v = valeur.strip()
    if v.startswith("data:") and "," in v:
        v = v.split(",", 1)[1]
    if len(v) >= 200:
        try:
            return base64.b64decode(v, validate=True), None
        except Exception:
            pass
    return None, None


def migrer(dry_run: bool = False, garder_originaux: bool = False) -> dict:
    rapport = {"migrees": 0, "deja_chiffrees": 0, "introuvables": [],
               "illisibles": [], "originaux_supprimes": 0}
    conn = db.get_connection()
    try:
        lignes = conn.execute(f"SELECT id, {', '.join(pi.COLONNES)} FROM commercants").fetchall()

        for ligne in lignes:
            commercant_id = ligne["id"]
            for colonne in pi.COLONNES:
                valeur = ligne[colonne]
                if not valeur:
                    continue
                if pi.est_reference_chiffree(valeur):
                    rapport["deja_chiffrees"] += 1
                    continue

                octets, chemin_clair = _octets_legacy(valeur)
                if octets is None:
                    rapport["introuvables"].append((commercant_id, colonne))
                    continue
                try:
                    # Pièces déjà acceptées par le passé : pas de contrôle qualité.
                    prete = pi.preparer(octets, controle_qualite=False)
                except pi.PieceRejetee:
                    rapport["illisibles"].append((commercant_id, colonne))
                    continue

                if dry_run:
                    rapport["migrees"] += 1
                    continue

                reference = pi.stocker(prete)
                try:
                    # Vérifie que ce qu'on vient d'écrire se relit avant de toucher à l'original.
                    pi.lire(reference)
                    conn.execute(f"UPDATE commercants SET {colonne}=? WHERE id=?",
                                 (reference, commercant_id))
                    conn.commit()
                except Exception:
                    conn.rollback()
                    pi.supprimer(reference)
                    raise
                rapport["migrees"] += 1

                if chemin_clair is not None and not garder_originaux:
                    try:
                        chemin_clair.unlink()
                        rapport["originaux_supprimes"] += 1
                    except OSError as e:
                        logger.warning(f"Original en clair non supprimé ({chemin_clair.name}): {e}")
    finally:
        conn.close()
    return rapport


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="simule sans rien modifier")
    parser.add_argument("--garder-originaux", action="store_true",
                        help="ne supprime pas les fichiers en clair après conversion")
    args = parser.parse_args()

    if not args.dry_run:
        print("Sauvegarde de la base avant migration...")
        print(f"  -> Sauvegarde créée : {db.backup_database()}")

    r = migrer(dry_run=args.dry_run, garder_originaux=args.garder_originaux)
    print(f"\n{'[SIMULATION] ' if args.dry_run else ''}Pièces converties : {r['migrees']}")
    print(f"Déjà chiffrées (ignorées) : {r['deja_chiffrees']}")
    print(f"Originaux en clair supprimés : {r['originaux_supprimes']}")
    if r["introuvables"]:
        print(f"⚠ Fichier introuvable (commerçant, colonne) : {r['introuvables']}")
    if r["illisibles"]:
        print(f"⚠ Image illisible/corrompue (commerçant, colonne) : {r['illisibles']}")
    if r["introuvables"] or r["illisibles"]:
        print("  Ces pièces sont laissées telles quelles : demandez aux commerçants concernés "
              "de les renvoyer (PUT /commercant/pieces-identite/{piece}).")


if __name__ == "__main__":
    main()
