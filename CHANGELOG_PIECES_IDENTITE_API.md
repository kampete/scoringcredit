# Pièces d'identité — gestion sécurisée côté API

## Problème
`POST /auth/register/commercant` acceptait les CNI en base64 dans du JSON et les
écrivait telles quelles dans la base (SQLite) : données les plus sensibles du
système, non chiffrées, non validées, renvoyées en clair par `GET /commercant/moi`,
et jamais effacées à la suppression d'un compte. Le desktop, lui, laissait des
fichiers en clair dans `data/pieces_identite/`.

## Changements
- **Nouveau** `pieces_identite.py` : validation du format réel, plafonds de taille,
  contrôle qualité (id_vision), nettoyage EXIF, chiffrement Fernet, stockage
  `data/pieces_identite/<uuid>.enc`, lecture, suppression, protection path-traversal.
- `api/routers/auth.py` : inscription commerçant en multipart, tout-ou-rien avec
  nettoyage des fichiers ; nouveau `POST /auth/pieces-identite/verifier` (sans stockage).
- `api/routers/commercant.py` : `/moi` masque les références ; `GET`/`PUT`
  `/commercant/pieces-identite[/{piece}]`.
- `api/routers/admin.py` : `GET /admin/commercants` et consultation d'une pièce (auditée).
- `api/ratelimit.py` (nouveau), plafond de taille de requête dans `api/main.py`.
- `database.py` : `get_commercant_by_id`, `update_commercant_piece_identite`,
  `delete_client` supprime désormais les fichiers de pièces.
- `security_utils.py` : `encrypt_bytes` / `decrypt_bytes`.
- `id_vision.py` : `analyser_image_array()` extraite (le comportement de
  `analyser_piece_identite()` est strictement inchangé — vérifié image par image
  contre l'ancienne version).
- `migrate_pieces_identite.py` : conversion des anciens formats.
- `tests/test_pieces_identite_api.py` : 18 tests.
- `api/requirements-api.txt` ajouté ; `pillow` ajouté à `requirements.txt`.
