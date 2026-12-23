# Nouveau format d'import : montant reçu et montant vendu en colonnes séparées

## Remarque à l'origine du changement

Dans le format existant (une ligne = un mouvement, `type_mouvement` +
`montant` partagés), le montant d'approvisionnement et le montant des
ventes de la semaine sont bien tous les deux présents — mais sur deux
lignes séparées, distinguées seulement par la colonne `type_mouvement`. En
lisant un fichier, ce n'est pas immédiat de voir "cette semaine, cet agent
a reçu X et vendu Y" d'un coup d'œil, d'où l'impression que le montant des
ventes manquait.

## Ce qui a changé

Nouveau format, plus explicite, accepté **en plus** de l'ancien (pas de
suppression, les deux formats coexistent) :

```
username;operateur;semaine_debut;montant_approvisionnement;montant_ventes_realisees;zone;notes
jean.agent;MTN Mobile Money;2026-09-18;150000;138000;Zone Nord;
```

**Une seule ligne = un agent + une semaine**, avec les deux montants côte à
côte dans deux colonnes séparées. `montant_ventes_realisees` peut être à 0
(semaine sans vente).

- Nouvelle fonction `csv_stock_import.importer_csv_hebdomadaire()` : chaque
  ligne valide crée, en base, exactement les deux mouvements
  (`reapprovisionnement` en début de semaine + `vente` en fin de semaine)
  que l'ancien format aurait créés à partir de deux lignes — même table
  `stock_mouvements`, donc immédiatement compatible avec l'entraînement et
  la prédiction déjà en place.
- Nouvelle fonction `csv_stock_import.generer_template_csv_hebdomadaire()`
  + bouton "📄 Télécharger le modèle CSV (ventes, hebdomadaire)" dans
  Paramètres → Modèle IA.
- **Détection automatique du format** à l'import : nouvelle fonction
  `csv_stock_import.importer_csv_stock_auto()`, qui regarde les en-têtes du
  fichier et appelle le bon import. Les 3 points d'entrée existants
  (import "ventes" dans Paramètres, import du fichier de prédiction, import
  CSV dans l'onglet Stock) utilisent maintenant cette détection — un seul
  bouton, les deux formats acceptés, rien à choisir manuellement.
- Le texte explicatif du bloc d'import (Paramètres → Modèle IA) mentionne
  désormais les deux formats et lequel choisir.

## Datasets régénérés au format hebdomadaire

- `dataset_entrainement_20agents_hebdo.csv` (remplace la version
  "détaillée" précédente) + `comptes_a_creer_20agents.csv` (inchangé).
- `dataset_prediction_agent_demo_1_hebdo.csv`,
  `..._agent_demo_2_hebdo.csv`, `..._agent_demo_3_hebdo.csv` (remplacent
  les versions "détaillées" précédentes) + `comptes_a_creer_3agents_prediction.csv`
  (inchangé).

Chaque fichier montre maintenant, sur une seule ligne par semaine, le
montant reçu et le montant vendu — exactement la lecture demandée.

## Tests effectués

- Compilation de main.py, csv_stock_import.py, generer_dataset_provisionnement_agents.py.
- Génération et relecture du modèle hebdomadaire : import réel (2/2 lignes,
  0 erreur), vérification en base que les mouvements
  `reapprovisionnement`/`vente` attendus ont bien été créés aux bonnes
  dates (la ligne à 0 FCFA de ventes ne crée, comme prévu, aucun mouvement
  de vente).
- Entraînement sur `dataset_entrainement_20agents_hebdo.csv` importé via
  `importer_csv_stock_auto()` (détection automatique) : 240/240 lignes
  importées, 0 erreur, 240 échantillons d'entraînement, MAE ≈ 6 813 FCFA.
- Import + prédiction pour les 3 agents de démonstration (format
  hebdomadaire) : 12/12 lignes importées à chaque fois, 0 erreur,
  prédictions cohérentes (`source: "hybride (règles + ML)"`) pour les 3.
