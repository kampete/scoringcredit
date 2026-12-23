# Tableau de bord recentré sur les agents — module Agent

## Demande traitée

Dans le module Agent (compte de rôle `agent` — le personnel qui gère les
agents commerciaux Orange/MTN), l'onglet **"Tableau de bord"** utilisait
jusqu'ici la même page générique que l'espace Admin (`DashboardPage`) :
total clients, scores de crédit, score moyen, partenaires, crédits
approuvés, messages — des indicateurs sans rapport avec les agents
commerciaux.

Le tableau de bord du module Agent doit désormais ne gérer/afficher **que**
les agents :
- nombre d'agents commerciaux enregistrés,
- montant d'approvisionnement reçu par chaque agent,
- objectif hebdomadaire à atteindre par chaque agent.

## Ce qui a changé

### Nouvelle page `AgentsDashboardPage` (`main.py`)

- 3 cartes de synthèse en haut :
  - **Agents enregistrés** (nombre total, tous opérateurs — Orange + MTN)
  - **Approvisionnement reçu** (somme, sur tous les agents, de tout
    l'approvisionnement historique reçu)
  - **Objectif hebdomadaire cumulé** (somme des objectifs de tous les
    agents)
- Un tableau détaillé, un agent par ligne :
  **Agent | Opérateur | Ville | Approvisionnement reçu | Objectif
  hebdomadaire | Progression de la semaine** (montant vendu cette semaine
  / objectif, en %, avec un code couleur : rouge sous 50 %, orange entre
  50 et 100 %, vert à l'objectif atteint).

### Base de données (`stock_database.py`)

- Nouvelle fonction `total_approvisionnement_recu(agent_stock_id)` :
  somme de tous les mouvements de type `reapprovisionnement` de l'agent
  (montant total reçu depuis sa création, tous cycles confondus) —
  distincte de `dernier_reapprovisionnement()` qui ne renvoyait que le
  dernier montant.

### Câblage (`main.py`, `MainWindow`)

- `self.page_dashboard` utilise désormais `AgentsDashboardPage` quand
  l'utilisateur connecté a le rôle `agent`, et conserve l'ancien
  `DashboardPage` générique pour le rôle `admin` (aucun changement pour
  l'espace Admin).

## Fichiers modifiés

- `main.py` : nouvelle classe `AgentsDashboardPage` (juste avant
  `AgentsCommerciauxPage`) ; `MainWindow._setup_ui()` bascule sur cette
  page pour le rôle `agent`.
- `stock_database.py` : nouvelle fonction `total_approvisionnement_recu()`.

Aucune migration de schéma : tout est calculé à la volée depuis
`agents_stock` et `stock_mouvements`, déjà en place.

## Tests effectués

- Compilation (`ast.parse`) de `main.py` et `stock_database.py`.
- Scénario de bout en bout (offscreen) : deux agents créés (Orange/Maroua,
  MTN/Garoua) avec objectifs hebdomadaires et ventes, un réapprovisionnement
  supplémentaire pour l'un des deux → vérifié le nombre d'agents, le
  cumul d'approvisionnement reçu par agent (100 000 + 50 000 = 150 000
  FCFA pour l'agent réapprovisionné deux fois), les objectifs affichés et
  le pourcentage de progression de la semaine.
- Vérifié que `MainWindow` avec une session `role='agent'` instancie bien
  `AgentsDashboardPage`, et qu'une session `role='admin'` conserve bien
  `DashboardPage` (aucune régression côté Admin).
