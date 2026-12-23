# Durcissement avant mise en production — comptes par défaut, CORS, HTTPS

## 1. Comptes administrateur par défaut (correctif de sécurité)
**Problème** : `init_database()` créait NDAPPA (super_admin), aisatou (admin) et superbe avec des
mots de passe écrits dans `database.py`. Sur un serveur exposé, n'importe qui connaissant le code
pouvait se connecter en super_admin (et, depuis l'API v7, consulter toutes les pièces d'identité).
- `database.py` : mot de passe initial via `CREDITSCORE_INITIAL_PASSWORD_<NOM>` ; refus de démarrer
  en prod s'il manque ; mot de passe aléatoire en dev (`data/.dev_initial_passwords`) ;
  `verifier_mots_de_passe_par_defaut()` détecte les bases déjà créées avec les anciens mots de passe
  (bloquant en prod) ; `valider_mot_de_passe_admin()`.
- `config.py` : `ENV` / `IS_PROD`.
- **Nouveau** `reset_admin_password.py` (`--check`, changement interactif ou via variable
  d'environnement, ferme les sessions, lève le verrouillage, audit).

## 2. Réseau : CORS, hôtes, HTTPS
- **Nouveau** `api/settings.py` : configuration lue dans l'environnement, validée strictement en prod.
- `api/main.py` : fabrique `creer_app()` ; hôtes autorisés (TrustedHost) ; CORS restreint aux origines
  déclarées (aucune par défaut en prod, méthodes/en-têtes limités, sans cookies) ; refus du HTTP clair
  derrière proxy ; en-têtes de sécurité ; `/docs` masqué en prod.
- **Nouveau** `deploy/` : configuration nginx (TLS, HSTS, limites, relais), unité systemd durcie,
  modèle `api.env.example`, guide `README_DEPLOIEMENT.md`.
- `tests/test_comptes_par_defaut.py`, `tests/test_reseau_https_cors.py`.

## Changement de comportement à connaître
- En production, l'API ne démarre plus sans `CREDITSCORE_ALLOWED_HOSTS` et sans mots de passe initiaux
  (ou avec un compte resté sur un ancien mot de passe par défaut).
- Le desktop en dev n'est pas bloqué : simple avertissement pour une base existante.
