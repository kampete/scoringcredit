# API centrale CréditScore AI — état d'avancement

## Ce qui existe et a été testé en conditions réelles (pas juste écrit)

- `POST /auth/login` — réutilise `authenticate_user()` telle quelle : mêmes
  règles de verrouillage après échecs, même génération de token.
- `POST /auth/logout`, `GET /auth/me`
- `GET /messagerie/contacts` — reproduit fidèlement les règles déjà en place
  dans l'app desktop (agent → ses fournisseurs filtrés par opérateur(s) + admin ;
  fournisseur → tous les agents + admin ; admin → tout le monde).
- `GET /messagerie/conversation`, `POST /messagerie/envoyer`,
  `GET /messagerie/non-lus`
- **Module commerçant** (`api/routers/commercant.py`) — réplique à l'identique
  `CommercantWindow` : `/commercant/moi`, `/transactions`, `/fournisseurs`,
  `/financement` (créer + historique), `/message`, `/messages/envoyes`,
  `/inbox`, `/rapport`, `/demander-suppression`. Inscription via
  `POST /auth/register/commercant`.
- **Module agent** (`api/routers/agent.py`) — réplique à l'identique ce que
  voit un agent connecté dans l'app desktop :
  - `GET /agent/dashboard` — vue globale (mêmes calculs que `AgentsDashboardPage`)
  - `GET /agent/pairs` — agents Orange/MTN avec métriques de vente
    (`AgentsCommerciauxPage`), `GET /agent/pairs/{id}/clients-fictifs` pour le détail
  - `GET /agent/stock` — mon stock par opérateur (`AgentStockPage`)
  - `POST /agent/consentement` — autoriser l'accès aux messages de transaction
  - `POST /agent/approvisionnement` — déclarer un réapprovisionnement
  - `POST /agent/vente` — enregistrer une vente (avec vérification que le
    stock visé appartient bien à l'agent connecté — pas de contrôle
    équivalent explicite dans le desktop, ajouté ici parce qu'une API est
    exposée à plus que le poste local d'un seul agent)

Testé de bout en bout avec un agent (MTN, Maroua) : approvisionnement,
vente, mise à jour du stock restant, apparition dans la vue Orange/MTN et
dans le dashboard global — tout fonctionne, y compris le refus (403) d'une
vente sur un stock qui n'appartient pas à l'agent connecté.
- **Module partenaire — deux types bien distincts, comme dans le desktop** :
  - `api/routers/partenaire_financement.py` (fournisseur de COMMERÇANTS,
    `type_fournisseur='commercants'`) — réplique `PartenaireWindow` :
    `/partenaire/rapports`, `/clients` (portefeuille + historique + ajout),
    `/financement` (liste + décision approuvé/rejeté), `/notifications`.
    **N'a pas accès à la messagerie** (`/messagerie/*` renvoie 403) — fidèle
    au desktop, qui n'a aucun onglet Messages pour ce type de partenaire.
  - `api/routers/fournisseur_agents.py` (fournisseur d'AGENTS commerciaux,
    `type_fournisseur='agents'`) — réplique `FournisseurAgentsWindow` :
    `/fournisseur-agents/financement` (recommandations de réapprovisionnement)
    et `/ventes` (évolution des ventes de ses agents), tous deux filtrés par
    réseau fourni + département comme dans le desktop. A accès à la
    messagerie (`/messagerie/contacts`), filtrée pareillement.
  - Garde-fous testés dans les deux sens : un fournisseur de commerçants ne
    peut pas appeler les routes `/fournisseur-agents/*` (403) et
    inversement.
  - **Extension ajoutée à la demande** (n'existe pas dans le desktop) : un
    fournisseur de commerçants A DÉSORMAIS accès à `/messagerie/*`. Contacts
    = commerçants de son portefeuille + demandeurs de financement + admin.
    Symétriquement, un commerçant voit désormais dans ses contacts
    `/messagerie/*` le(s) fournisseur(s) avec qui il a une demande de
    financement, en plus de l'admin (déjà joignable séparément via
    `/commercant/message`). Testé de bout en bout dans les deux sens
    (banque -> commerçant et commerçant -> banque), y compris le comptage
    des non-lus. A nécessité l'ajout d'une petite fonction manquante,
    `get_partenaire_by_id()`, symétrique de `get_partenaire_by_user_id()`
    déjà existante — seul changement apporté à `database.py` dans ce projet.

## Décision d'architecture pour la base de données

Contrairement à ce qu'on avait envisagé au départ, **on garde SQLite pour le
moment** plutôt que de migrer tout de suite vers PostgreSQL. Explication :
le problème de SQLite n'était pas SQLite en lui-même, mais le fait que
plusieurs postes ouvraient directement le même fichier. Maintenant que
**seul le processus API** touche la base (`database.py` a déjà
`check_same_thread=False` et `PRAGMA journal_mode=WAL`), ce risque disparaît :
tous les clients (desktop, mobile) passent par l'API, jamais par le fichier
directement. On migrera vers PostgreSQL plus tard uniquement si le volume
d'utilisateurs simultanés le justifie réellement — pas avant.

## Comment lancer le serveur

```bash
cd creditscore_ai
pip install -r api/requirements-api.txt --break-system-packages
export CREDITSCORE_ENV=dev   # ou "prod" avec CREDITSCORE_SECRET_KEY / CREDITSCORE_DB_ENCRYPTION_KEY définies
uvicorn api.main:app --host 0.0.0.0 --port 8000
```

Documentation interactive auto-générée disponible sur `/docs` une fois lancé.

## Prochaines briques à ajouter (dans l'ordre logique)

Tous les modules métier (commerçant, agent, partenaire ×2, admin) sont
désormais couverts côté API. Ce qui reste est du durcissement avant une
vraie mise en production, pas de nouvelle fonctionnalité métier :

1. ~~Vraie gestion des pièces d'identité~~ — **fait**, voir la section
   « Pièces d'identité » ci-dessous.
2. ~~Sécuriser CORS + HTTPS~~ — **fait**, voir `deploy/README_DEPLOIEMENT.md` et la section « Réseau » ci-dessous.
3. Faire passer `/admin/train-model` en tâche de fond si des volumes
   d'entraînement plus importants sont utilisés en production.
4. Adapter le client desktop admin (`main.py`) pour qu'il appelle cette API
   au lieu de `database.py` directement — étape 5 du plan de migration
   initial, jamais encore faite : à ce stade, l'app desktop et l'API
   fonctionnent toujours en parallèle sur le même fichier SQLite local.
5. Construire les apps mobiles (Flutter conseillé, voir discussion
   précédente) qui consomment cette API — le gros chantier restant.

C'est la dernière brique métier manquante avant l'admin : tous les rôles
utilisateurs (commerçant, agent, partenaire sous ses deux formes) ont
maintenant un module API complet et testé.

- **Module admin** (`api/routers/admin.py`) :
  - `GET /admin/dashboard` — mêmes statistiques que `get_dashboard_stats()`
    (nb clients, scores, crédits approuvés, volume transactions, etc.)
  - `GET /admin/model-info` — métadonnées du modèle actuellement chargé
    (version, date d'entraînement, métriques, importance des features)
  - `POST /admin/train-model` — relance un entraînement, comme le fait déjà
    le desktop (Paramètres > 🤖 Modèle IA), avec `n_clients` et `test_size`
    paramétrables. **Synchrone pour ce MVP** (quelques secondes avec les
    valeurs par défaut) — à faire passer en tâche de fond avant d'exposer
    ceci publiquement, si des volumes plus importants sont utilisés.
  - Réservé aux rôles `admin`/`super_admin` — testé qu'un commerçant se
    voit bien refuser l'accès (403).

⚠️ Pendant les tests, un réentraînement a été déclenché avec un jeu de
données réduit (200 clients simulés, à des fins de rapidité), ce qui a
temporairement remplacé `models/credit_model.joblib` par un modèle plus
faible. **Le modèle d'origine (600 échantillons, livré avec le projet) a
été restauré avant l'envoi de ce zip** — mais gardez à l'esprit que chaque
appel réel à `/admin/train-model` réentraîne pour de vrai et écrase le
fichier existant, exactement comme le ferait le bouton du desktop.


## Pièces d'identité (CNI commerçant + témoin) — gestion sécurisée

**Changement d'API** : `POST /auth/register/commercant` n'accepte plus de JSON
avec des images en base64 ; il reçoit du `multipart/form-data` (champs texte +
4 fichiers `cni_recto`, `cni_verso`, `temoin1_cni_recto`, `temoin1_cni_verso`).
Les champs `numero_marchand`, `region`, `departement`, `arrondissement`
(présents dans le desktop) sont désormais aussi acceptés.

Ce que fait le serveur pour chaque photo (module `pieces_identite.py`) :

1. **Valide le contenu réel** (JPEG/PNG/WebP, jamais l'extension ni le
   Content-Type du client), plafonne le poids (6 Mo) et le nombre de pixels
   (40 Mpx, anti « bombe de décompression »).
2. **Contrôle la qualité** avec `id_vision.py` (flou, trop sombre/reflet,
   résolution) — mêmes seuils que le desktop. Une photo refusée bloque
   l'inscription ; « aucun visage détecté » reste un simple avertissement.
3. **Nettoie** : ré-encodage JPEG → métadonnées EXIF (GPS, modèle du
   téléphone) supprimées, orientation appliquée, contenu parasite éliminé,
   côté max. 2000 px.
4. **Chiffre au repos** (Fernet, même clé `CREDITSCORE_DB_ENCRYPTION_KEY` que
   la CNI en base) et écrit dans `data/pieces_identite/<uuid>.enc`
   (dossier 700, fichiers 600). **En base : uniquement une référence
   `doc:<uuid>`**, jamais l'image.
5. **Tout-ou-rien** : si une photo est refusée, ou si l'inscription échoue
   (pseudo pris...), aucun fichier ni compte ne subsiste. La réponse 422
   liste toutes les photos à reprendre :
   `{"detail": {"message": ..., "pieces": {"cni_recto": {"code": "qualite", "messages": [...]}}}}`
   (codes : `taille`, `format`, `qualite`, `indisponible`).

| Endpoint | Qui | Rôle |
|---|---|---|
| `POST /auth/pieces-identite/verifier` | public, limité en débit | Pré-vérifie UNE photo (champ `fichier`, `piece=recto` ou `verso`) pendant que l'utilisateur remplit le formulaire. Ne stocke rien. |
| `GET /commercant/pieces-identite` | commerçant | Quelles pièces existent (booléens). |
| `GET /commercant/pieces-identite/{piece}` | commerçant | Relit SA pièce (l'id vient du token, jamais de l'URL). |
| `PUT /commercant/pieces-identite/{piece}` | commerçant | Remplace une pièce ; l'ancien fichier n'est effacé qu'après succès. |
| `GET /admin/commercants` | admin | Liste des commerçants, sans références de fichiers. |
| `GET /admin/commercants/{id}/pieces-identite/{piece}` | admin | Consulte une pièce. |

`{piece}` ∈ `cni_recto`, `cni_verso`, `temoin1_cni_recto`, `temoin1_cni_verso`.
Chaque consultation (titulaire ou admin) est écrite dans `audit_logs`
(`PIECE_IDENTITE_CONSULTEE`). Réponses en `Cache-Control: no-store`.
`GET /commercant/moi` ne renvoie plus aucune référence de fichier.

**Aucun accès partenaire (banque/IMF)** aux pièces pour l'instant : c'est un
choix volontaire. Le donner (par ex. uniquement pour un commerçant qui lui a
adressé une demande de financement) est une décision métier/juridique à
prendre avant de coder.

**Droit à l'effacement** : `database.delete_client()` supprime désormais aussi
les fichiers de pièces d'identité (avant, seule la ligne en base partait).

### Migration des données existantes

```bash
python migrate_pieces_identite.py --dry-run   # simulation
python migrate_pieces_identite.py             # sauvegarde la base, convertit, supprime les originaux en clair
```

Convertit les anciens formats (fichiers en clair écrits par le desktop,
base64 stocké en base). À relancer tant que le desktop écrit encore ses CNI en
clair dans `data/pieces_identite/` (jusqu'à son passage par l'API).

### Limites connues

- Les seuils de qualité viennent du desktop ; ils n'ont pas été recalibrés
  sur des photos réelles de CNI prises avec les téléphones de vos utilisateurs.
  À valider sur un échantillon avant ouverture publique (risque de faux refus).
- Limiteur de débit et plafond de taille de requête sont **par processus** /
  basés sur `Content-Length` : à doubler par nginx (`client_max_body_size`,
  `limit_req`) à l'étape HTTPS. Derrière un proxy, lancer uvicorn avec
  `--proxy-headers --forwarded-allow-ips=<ip du proxy>`.
- Les sauvegardes de la base (`backup_database()`) ne couvrent PAS le dossier
  `data/pieces_identite/` : à sauvegarder séparément, **avec** la clé
  `CREDITSCORE_DB_ENCRYPTION_KEY` (sans elle, les pièces sont irrécupérables).
- La photo de profil du commerçant (`photo_profil`) n'est pas encore gérée
  par l'API (uniquement par le desktop).
- Tests : `CREDITSCORE_ENV=dev python -m pytest tests/ -v` (images synthétiques — pas de
  vraies CNI).


## Comptes administrateur : plus aucun mot de passe en dur

Avant, `init_database()` créait `NDAPPA` (super_admin), `aisatou` (admin) et
`superbe` avec des mots de passe écrits dans le code. Maintenant :

- le mot de passe initial vient de `CREDITSCORE_INITIAL_PASSWORD_NDAPPA` /
  `_AISATOU` / `_SUPERBE` (12 caractères minimum, sans le nom du compte, jamais
  un ancien mot de passe par défaut) ;
- **en production**, variable absente ⇒ l'API refuse de démarrer et ne crée rien ;
- **en développement**, un mot de passe aléatoire est généré et rangé dans
  `data/.dev_initial_passwords` (droits 600) ;
- **base déjà créée avec les anciens mots de passe** : détectée au démarrage
  (avertissement en dev, **démarrage refusé en prod**). Correction :
  `python reset_admin_password.py --check` puis `python reset_admin_password.py <compte>`
  (ferme aussi les sessions ouvertes, lève un verrouillage, journalise l'action).

> Si votre base locale de développement a déjà ces comptes, rien ne change pour
> vous en dev (simple avertissement), mais changez-les avant toute mise en ligne.

## Réseau : hôtes, CORS, HTTPS (`api/settings.py`)

| Variable | Dev | Prod |
|---|---|---|
| `CREDITSCORE_ALLOWED_HOSTS` | `*` | **obligatoire** (noms de domaine) |
| `CREDITSCORE_CORS_ORIGINS` | `*` | vide par défaut ; `*` et `http://` refusés |
| `CREDITSCORE_EXPOSE_DOCS` | oui | non (`/docs`, `/redoc`, `/openapi.json` en 404) |
| `CREDITSCORE_REQUIRE_HTTPS` | non | oui : `X-Forwarded-Proto: http` ⇒ 403 |

Toutes les réponses portent `X-Content-Type-Options`, `X-Frame-Options`,
`Referrer-Policy`, `Cache-Control: no-store` (+ une CSP `default-src 'none'` quand
`/docs` est masqué). HSTS est posé par nginx. L'application est construite par
`creer_app()` dans `api/main.py` (les tests injectent leurs propres réglages).
