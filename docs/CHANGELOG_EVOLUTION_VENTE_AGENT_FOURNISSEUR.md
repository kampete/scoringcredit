# Évolution de vente par agent — espace Fournisseur

## Demande traitée

Le fournisseur peut :
1. **Sélectionner un agent** commercial et voir son **statut d'évolution de vente**,
   reconstruit depuis l'**historique réel de vente** de cet agent (table
   `stock_mouvements`, mouvements de type `vente`) — et non depuis un simple
   instantané.
2. Voir la **vente totale** de **tous** ses agents commerciaux et le
   **montant total restant à écouler** pour l'ensemble de ces agents.

## Où : Espace Fournisseur → onglet "Évolution des ventes"

### 1. Totaux globaux mis en avant

Deux cartes en haut de la page (`FournisseurAgentsVentesPage`) :
- **Vente totale — tous les agents** : somme des ventes de la semaine en
  cours, sur tous les agents visibles par ce fournisseur (filtrés par
  réseau/département comme avant).
- **Restant total à écouler — tous les agents** : somme, pour chaque agent,
  du montant restant pour atteindre son objectif hebdomadaire.

Ces totaux existaient déjà en texte dans la synthèse ; ils sont maintenant
calculés dans des cartes visuelles dédiées (`StatCard`), et la synthèse
textuelle garde le nombre d'agents et d'objectifs déjà atteints.

### 2. Sélection d'un agent → statut d'évolution de vente

- **Double-clic** sur la ligne d'un agent dans le tableau, ou sélection de la
  ligne puis clic sur **"📊 Voir l'évolution de l'agent sélectionné"**.
- Ouvre une fenêtre `AgentEvolutionVenteDialog` qui interroge
  `stock_database.get_mouvements_agent(agent_id)` (l'historique de stock
  propre à cet agent — ce que la demande appelle "la partie stockée de
  vente de chaque agent") et affiche :
  - **Vendu cette semaine** vs **Vendu semaine précédente**, avec une
    **tendance** (⬆ hausse / ⬇ baisse / ➡ stable, en %) calculée à partir de
    ces deux périodes.
  - **Restant à écouler** vs l'objectif hebdomadaire de l'agent.
  - **Taux de satisfaction de la demande** sur 30 jours (part de la demande
    réellement servie, à partir de `demandes_non_servies`), s'il y a un
    historique de tension.
  - **Évolution journalière** (14 derniers jours) : montant vendu par jour,
    avec un repère visuel (barre proportionnelle) pour voir la tendance
    d'un coup d'œil.
  - **Historique détaillé des ventes** : chaque vente enregistrée (date,
    montant, client, stock restant après), la plus récente en premier.

## Fichiers modifiés

- `main.py` :
  - nouvelle classe `AgentEvolutionVenteDialog` (juste avant
    `FournisseurAgentsFinancementPage`)
  - `FournisseurAgentsVentesPage` : ajout des deux `StatCard` de totaux,
    du bouton de sélection, du double-clic sur ligne, et du stockage de la
    liste d'agents courante (`self._agents_courants`) pour retrouver
    l'agent cliqué
  - ajout de `timedelta` à l'import `datetime`

Aucune modification de schéma de base de données : tout est calculé à la
volée depuis les tables existantes (`agents_stock`, `stock_mouvements`,
`demandes_non_servies`).

## Tests effectués

- Compilation (`ast.parse`) de `main.py`.
- Import complet de l'application (mode `offscreen`).
- Scénario de bout en bout : création d'un agent, ventes réparties sur la
  semaine précédente et la semaine en cours → vérification des cartes de
  totaux, de la tendance calculée (+80 % dans le test), du tableau
  d'évolution journalière et de l'historique détaillé.
