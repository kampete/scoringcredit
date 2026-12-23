# Changelog — Espace Stock agent simplifié + consentement messages de transaction

## 1. Espace agent : page "Stock" simplifiée

Côté agent commercial, l'onglet Stock (partagé jusqu'ici avec la page
complète d'administration — import CSV, redistribution, entraînement du
modèle de prévision, vue financement…) est remplacé par une nouvelle page
dédiée et minimale, `AgentStockPage` :

Pour chaque réseau que l'agent revend (généralement un seul), elle
affiche uniquement :

- **Montant initial d'approvisionnement** du cycle en cours, avec la date
  de réception.
- **Montant vendu cette semaine** (semaine calendaire, du lundi 00:00 à
  aujourd'hui).
- **Stock restant**.
- **Reste à écouler pour atteindre l'objectif de la semaine** — l'objectif
  est celui fixé par l'administrateur (`objectif_hebdomadaire`) ou, à
  défaut, le montant initial d'approvisionnement (l'idée par défaut : tout
  écouler dans la semaine) — avec une barre de progression.

Un seul bouton d'action reste disponible : **🧾 Enregistrer une vente**
(nécessaire pour alimenter ces chiffres tant que le suivi automatique par
SMS n'est pas branché — voir point 2). Toutes les fonctions
d'administration (import/export CSV, redistribution entre agents,
entraînement du modèle de prévision, vue fournisseur) restent réservées à
l'admin/analyste via `StockRedistributionPage`, inchangée pour ces rôles.

### Base de données

- `agents_stock` : nouvelle colonne `objectif_hebdomadaire` (nullable).
- Nouvelles fonctions `stock_database.py` : `total_ventes_semaine_courante`,
  `dernier_reapprovisionnement`, `definir_objectif_hebdomadaire`,
  `get_tous_agent_stock_par_user`.

## 2. Consentement d'accès aux messages de transaction

À l'inscription, un agent commercial se voit maintenant proposer une case
à cocher (optionnelle) : *"J'autorise l'application à accéder à mes
messages de transactions (SMS Mobile Money) pour suivre automatiquement
mon approvisionnement et mes ventes..."*.

- Nouvelle colonne `users.autorisation_acces_messages` (0/1).
- `register_agent()` accepte le paramètre `autorisation_acces_messages`.
- Nouvelle fonction `definir_autorisation_acces_messages()` pour
  accorder/révoquer ce consentement à tout moment.
- Si l'agent n'a pas encore donné son accord, un bandeau s'affiche en haut
  de son espace Stock avec un bouton "Autoriser" pour le faire à tout
  moment.

**Limite technique assumée** : cette version reste une application de
bureau (PyQt5) ; elle ne peut pas littéralement lire les SMS d'un
téléphone Android. Le consentement est donc capté et stocké dès
maintenant (prêt pour l'intégration d'un pont mobile ou d'un import
automatisé des SMS exportés), mais tant que cette intégration n'existe
pas, les mouvements de stock/vente continuent d'être alimentés par la
saisie manuelle (bouton "Enregistrer une vente") ou l'import CSV côté
administration — c'est cette même donnée que la page Stock de l'agent
affiche.

### Tests effectués

- Compilation de tous les fichiers modifiés.
- Inscription d'un agent avec et sans consentement (via la base et via le
  formulaire UI), vérification de la valeur stockée.
- Vérification que le rôle agent obtient bien `AgentStockPage` et que
  admin/analyste conservent `StockRedistributionPage` inchangée.
- Calcul du total vendu sur la semaine calendaire en cours après
  plusieurs ventes, vérification du montant initial affiché, du stock
  restant, et du reste à écouler par rapport à l'objectif.
- Octroi du consentement directement depuis le bandeau de la page Stock.
- Enregistrement d'une vente depuis la page simplifiée et vérification de
  la mise à jour du stock restant après rafraîchissement.
