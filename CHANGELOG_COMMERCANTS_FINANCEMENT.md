# Changelog — Espace Commerçant & Demandes de Financement de Stock

## Contexte

Le module `CHANGELOG_AGENTS_COMMERCIAUX.md` explique que l'espace client
individuel (`ClientUserWindow` et ses pages Score / Transactions / Messages /
Inbox / Rapport) avait été retiré de `main.py` lors du pivot vers la gestion
des agents commerciaux Orange/MTN — mais que **rien n'avait été supprimé côté
`database.py`** (tables `clients`, `transactions`, `credit_scores`,
`demandes_credit`...).

Cette mise à jour réutilise exactement cette base intacte pour répondre à un
nouveau besoin métier : permettre à un **commerçant / vendeur** de s'inscrire
lui-même sur la plateforme et de solliciter, auprès des banques et
institutions partenaires déjà présentes dans l'app, un **financement pour
élargir ses articles** (agrandir son stock de marchandises), sur la base de
l'historique de ses transactions Mobile Money — les **dépôts et retraits**
qu'il effectue régulièrement dans son activité.

## Ce qui a été ajouté

### Base de données (`database.py`)

- Nouvelle table **`commercants`** : fiche métier liée 1-1 à un compte
  `users` (rôle `commercant`) et à une fiche `clients` (pour réutiliser tel
  quel le moteur de scoring IA basé sur les dépôts/retraits). Contient
  `nom_commerce`, `secteur_activite`, `type_articles`, `ville`, `quartier`,
  `numero_marchand`, `montant_stock_estime`, `objectif_financement`.
- Nouvelles colonnes sur **`demandes_credit`** (migration automatique via
  `PRAGMA table_info` au démarrage, comme pour les migrations existantes) :
  `type_demande` (`'pret'` ou `'financement_stock'`), `articles_a_financer`,
  `partenaire_id`.
- Fonctions ajoutées : `register_commercant()`, `get_commercant_by_user_id()`,
  `get_commercant_by_client_id()`, `get_all_commercants()`,
  `create_demande_financement()`, `get_demandes_credit_by_client()`,
  `get_demandes_financement()`, `get_demande_credit_by_id()`,
  `decision_demande_financement()`.
- `delete_client()` nettoie désormais aussi la fiche `commercants` associée.
- `get_dashboard_stats()` expose `total_commercants` et
  `demandes_financement_en_attente`.

### Interface (`main.py`)

- **Espace Client réintégré** : `ClientUserWindow` et ses pages
  (`ClientScorePage`, `ClientTransactionsPage`, `ClientMessagePage`,
  `ClientInboxPage`, `ClientRapportPage`) ont été portées depuis
  `creditscore_ai.zip` (version pré-pivot) et raccrochées au routage des
  rôles `client_user` / `admin_user`, qui pointaient par erreur vers
  l'interface admin complète.
- **Inscription Commerçant** : 3ᵉ carte de profil dans `RegisterWindow`
  (aux côtés de "Agent commercial" et "Fournisseur / Partenaire"), avec un
  formulaire dédié (commerce, secteur, articles vendus, numéro marchand,
  ville, objectif de financement) → `register_commercant()`.
- **`ClientFinancementPage`** (nouvelle) : le commerçant y consulte son
  score de crédit calculé automatiquement, et y dépose une demande de
  financement (montant, durée, articles/stock à financer, motif), avec
  historique et statut (en attente / approuvée / rejetée).
- **`CommercantWindow`** (nouvelle, hérite de `ClientUserWindow`) : espace
  du commerçant avec les mêmes onglets Score / Transactions / Messages /
  Inbox / Rapport, plus l'onglet **Financement**, et un bandeau résumant son
  commerce en haut de la page Score.
- **`PartenaireFinancementPage`** (nouvelle) : côté banque/IMF/coopérative,
  liste des demandes de financement en attente avec le profil du commerçant
  (secteur, articles, score de crédit), et actions Approuver / Rejeter avec
  commentaire — ajoutée comme nouvel onglet "Demandes Financement" dans
  `PartenaireWindow`.
- Traductions FR/EN complètes pour toutes ces nouvelles pages.
- `commercant` ajouté aux icônes de rôle et au filtrage de la liste des
  utilisateurs dans les Paramètres admin.

## Ce qui n'a pas changé

- Le moteur de scoring (`ml_engine.py`) n'a pas été modifié : le commerçant
  bénéficie du même calcul de score que n'importe quel client, basé sur
  l'historique dépôts/retraits/paiements/épargne/remboursements.
- Les rôles `agent` (revendeur Mobile Money) et le module stock/redistribution
  ne sont pas affectés.
