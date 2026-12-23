# Modèle IA de prévision : apprentissage explicite montant reçu ↔ ventes réalisées

## Demande

Pouvoir entraîner le modèle de prévision d'approvisionnement sur un dataset
concret (10, 1000+ agents), organisé par semaine sur 3 mois, contenant pour
chaque agent : le montant d'approvisionnement reçu et les ventes réalisées
cette semaine-là — pour que le modèle apprenne la relation entre les deux et
prédise les ventes de la semaine suivante, afin d'aider les fournisseurs à
approvisionner ni trop (surplus) ni trop peu (rupture).

## Ce qui a changé dans le moteur (demand_forecast.py / stock_database.py)

En creusant le code existant pour préparer ce dataset, deux limites
empêchaient concrètement ce scénario :

1. **Le montant reçu n'était jamais un signal du modèle.** Les features ne
   contenaient que des compteurs de jours ("depuis combien de jours dure le
   cycle") — jamais le *montant* réellement reçu. Ajout de deux nouvelles
   features : `montant_dernier_reappro` et `montant_reappro_30j`, calculées
   à partir des mouvements réels de type `reapprovisionnement`.

2. **Fuite de données temporelle pendant l'entraînement (bug préexistant).**
   `extract_forecast_features(..., date_reference=...)` était censé
   reconstituer "les features telles qu'elles étaient à la date T" pour
   apprendre sur l'historique, mais la requête sous-jacente
   (`get_mouvements_agent(depuis_jours=30)`) filtrait en réalité par rapport
   à **maintenant**, pas à `date_reference`. Résultat : pendant
   l'entraînement, tous les points d'un même agent recevaient quasiment les
   mêmes features (celles d'aujourd'hui), quelle que soit la date
   historique simulée. Corrigé en ajoutant un paramètre `avant_date` à
   `get_mouvements_agent()`, utilisé partout où l'entraînement extrait des
   features historiques.

3. **La génération des points d'entraînement supposait une donnée
   quotidienne dense** (découpage par index de ligne : `ventes[i:i+7]`),
   ce qui ne fonctionne pas avec une donnée agrégée par semaine (1 ligne =
   1 semaine). Remplacé par une génération ancrée sur les événements réels
   de réapprovisionnement (le moment où le fournisseur décide du montant à
   donner) : un point d'entraînement par semaine, cible = les ventes
   réelles des 7 jours suivants. Repli automatique sur une grille
   hebdomadaire si un agent n'a pas d'événements de réapprovisionnement
   logués (seulement des ventes, comme dans les données réelles déjà
   fournies).

Aucun changement d'interface : ces trois correctifs rendent simplement le
bouton "🚀 Entraîner le Modèle" (déjà existant) capable d'apprendre
correctement le lien montant reçu ↔ ventes, dès que des mouvements
`reapprovisionnement` sont importés en plus des `vente`.

## Nouveau : générateur de dataset (`generer_dataset_provisionnement_agents.py`)

Script réutilisable pour produire un CSV, dans le format déjà accepté par
"📥 Importer CSV/Excel (ventes)", avec pour chaque agent et chaque semaine
un mouvement `reapprovisionnement` (montant reçu) + un mouvement `vente`
(montant vendu). Configurable en nombre d'agents et de semaines :

```bash
python generer_dataset_provisionnement_agents.py --agents 10 --semaines 12 --sortie mon_dataset.csv
python generer_dataset_provisionnement_agents.py --agents 1000 --semaines 12 --sortie gros_dataset.csv
```

⚠️ Les données produites sont **synthétiques** (profils d'agents avec
tendance et volatilité aléatoires, mais vraisemblables) — utiles pour tester
tout le pipeline (import → entraînement → prédiction) avant de disposer de
3 mois d'historique réel. Un exemple généré est fourni :
`dataset_provisionnement_10agents_12semaines.csv`.

## Tests effectués

- Génération d'un dataset (10 agents × 12 semaines = 240 lignes), import
  réel via `csv_stock_import.importer_csv_stock()` : 240/240 lignes
  importées, 0 erreur.
- Entraînement (`demand_forecast.train_forecast_model()`) sur ce dataset :
  120 échantillons générés, MAE ≈ 9 079 FCFA. En dessous du seuil de
  sécurité par défaut (`STOCK_ML_MIN_SAMPLES = 200`), donc le système garde
  sciemment le modèle désactivé (règles seules) tant que ce seuil n'est pas
  atteint — comportement volontaire, pas un bug.
- Avec un second dataset de 30 agents (soit 40 agents cumulés en base) :
  480 échantillons, seuil de 200 dépassé, MAE ≈ 8 902 FCFA — le modèle
  s'entraîne et s'active normalement.
- Compilation de `demand_forecast.py`, `stock_database.py` et
  `generer_dataset_provisionnement_agents.py` sans erreur.

## À savoir pour la suite

- Les données réelles déjà fournies (`data_reelle_fournie/`) ne contiennent
  que des mouvements `vente`, aucun `reapprovisionnement` — le lien montant
  reçu ↔ ventes ne peut être appris que si vous commencez à importer aussi
  les montants d'approvisionnement réellement donnés à chaque agent, semaine
  par semaine.
- Avec le seuil de sécurité actuel (200 échantillons, 1 par agent et par
  semaine), il faut environ 17-18 agents sur 12 semaines pour l'atteindre
  seul (200/12 ≈ 17) — en dessous, combinez plusieurs mois de recul ou plus
  d'agents. Avec 1000 agents comme vous l'envisagez, ce seuil est atteint
  très largement.
