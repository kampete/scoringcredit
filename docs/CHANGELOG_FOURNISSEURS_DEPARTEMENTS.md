# Changelog — Ajout de fournisseur par l'admin (2 profils) + subdivision par département

## 1. Ajout d'un fournisseur par l'administrateur : deux choix explicites

`PartenaireFormDialog` (bouton "Ajouter un partenaire" de l'espace admin)
proposait jusqu'ici uniquement le profil historique (institution finançant
des commerçants). Il propose maintenant, comme l'auto-inscription, un choix
explicite au moment de l'ajout :

- **Fournisseur d'agents commerciaux** — fournit le crédit électronique
  (Mobile Money) que les agents commerciaux revendent à leurs clients.
  Fait apparaître deux champs supplémentaires obligatoires :
  - **Réseau fourni** (Orange / MTN / Les deux)
  - **Département** (l'un des 58 départements du Cameroun) — obligatoire,
    c'est ce champ qui subdivise géographiquement les fournisseurs d'agents
    entre eux.
- **Fournisseur de commerçants** (comportement historique, inchangé) —
  institution (banque, IMF, coopérative) qui finance des commerçants
  souhaitant étendre leurs ventes sur la base de leur historique de
  dépôt/retrait marchand.

Le tableau admin des fournisseurs affiche désormais le type et le
département de chaque fournisseur.

## 2. Les 58 départements du Cameroun

Nouvelle constante `DEPARTEMENTS_CAMEROUN_PAR_REGION` (et sa version à plat
`DEPARTEMENTS_CAMEROUN`) dans `config.py` : les 58 départements, regroupés
par région, utilisés par tous les sélecteurs de département de
l'application.

## 3. Base de données

- `partenaires` : nouvelle colonne `departement` (migration additive). Ne
  s'applique qu'au type `'agents'` ; `NULL` pour tous les fournisseurs
  `'commercants'` et pour les comptes `'agents'` créés avant cette mise à
  jour (traités comme "visibles quel que soit le département" pour rester
  compatibles).
- `register_partenaire()` (auto-inscription) et `add_partenaire()`
  (ajout par l'admin) acceptent et valident ce nouveau champ : un
  fournisseur de type `'agents'` sans département est refusé.
- `get_fournisseurs_agents(operateur=None, departement=None)` : filtre
  maintenant aussi par département.
- `agents_stock` (`stock_database.py`) : nouvelle colonne `departement`
  (migration additive), renseignée à l'inscription de l'agent (formulaire
  d'auto-inscription agent et dialogue admin "Nouveau cycle de stock") et
  propagée par `creer_ou_maj_agent_stock()`. Un agent sans département
  renseigné reste visible par tous les fournisseurs (compatibilité avec les
  agents déjà existants).

## 4. Espace fournisseur d'agents commerciaux

- **Messagerie** (`_contacts_fournisseur_agents`) : la liste des agents
  contactables par un fournisseur d'agents est maintenant filtrée à la fois
  sur le réseau fourni ET sur le département du fournisseur.
- **Nouvel onglet "📈 Évolution des ventes"** (`FournisseurAgentsVentesPage`)
  dans `FournisseurAgentsWindow` : pour chaque agent de son
  réseau/département, affiche le stock initial du cycle en cours, le
  montant vendu depuis le début de la semaine calendaire, l'objectif
  hebdomadaire, le montant restant à écouler pour l'atteindre, et une
  progression en %. Réutilise la même logique que le tableau de bord de
  l'agent lui-même (`stock_initial_cycle`,
  `total_ventes_semaine_courante()`, `objectif_hebdomadaire`).
- L'onglet "💰 Financement" existant (montant recommandé pour le prochain
  réapprovisionnement) n'est pas modifié dans sa logique, seule la liste
  d'agents qu'il couvre profite indirectement du nouveau champ département
  via les contacts partagés.

## Tests effectués

- Compilation de tous les fichiers modifiés.
- Migration à froid sur une base vide : création des tables/colonnes sans
  erreur.
- Inscription d'un fournisseur `'agents'` avec département → succès ;
  sans département → refusé avec message clair.
- Inscription d'un fournisseur `'commercants'` (comportement historique)
  → succès, département ignoré.
- Ajout d'un fournisseur `'agents'` via `add_partenaire()` (chemin admin)
  → succès, département bien enregistré.
- `get_fournisseurs_agents(departement=...)` : ne retourne que les
  fournisseurs du département demandé (+ ceux sans département renseigné).
- Inscription d'un agent avec département, création de son cycle de stock,
  enregistrement d'une vente, vérification de `total_ventes_semaine_courante`.
