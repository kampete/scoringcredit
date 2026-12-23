# Import du fichier de prédiction : progression visible + aperçu du contenu

## Demande

1. Importer séparément le fichier de chaque agent à prédire (un fichier =
   un agent, pas un fichier groupant plusieurs agents).
2. Pendant l'import, afficher quelque chose qui montre que l'importation est
   en cours (indicateur visuel).
3. Une fois l'import terminé, pouvoir voir le contenu du fichier importé.

## Ce qui a changé (Paramètres → Modèle IA → 🔮 Prédiction pour un Agent)

- **Import en arrière-plan** : l'import (lecture + écriture en base) tourne
  maintenant dans un thread séparé (`CsvPredictionImportWorker`, même
  principe que l'entraînement du modèle), pendant qu'une **fenêtre de
  progression** ("Importation du fichier en cours…", barre indéterminée qui
  tourne en continu) reste affichée. L'interface ne se fige plus et
  l'utilisateur voit clairement que quelque chose se passe.
- **Aperçu du contenu importé** : dès que l'import se termine, une fenêtre
  s'ouvre avec :
  - un résumé (nombre de lignes importées / traitées, agents non trouvés
    éventuels, erreurs) ;
  - un **tableau** listant toutes les lignes et colonnes du fichier tel
    qu'il a été lu (username, operateur, type_mouvement, montant,
    date_mouvement, reference, notes, numero_client_fictif) — l'utilisateur
    peut vérifier exactement ce qui a été importé.
- Le flux reste : importer (étape 1) → l'agent apparaît dans la liste
  déroulante → prédire pour cet agent (étape 2), inchangé sinon.

Nouvelle fonction publique `csv_stock_import.lire_apercu_fichier()` : lit
un fichier CSV/Excel (mêmes formats qu'avant) et retourne son contenu brut,
sans rien importer ni valider — utilisée uniquement pour l'affichage.

## Datasets régénérés (un fichier séparé par agent, conforme à la demande)

Le précédent exemple regroupait 3 agents dans un seul fichier ; il est
remplacé par **trois fichiers séparés**, un par agent, à importer un par un
via l'étape 1 :

- `dataset_prediction_agent_demo_1.csv` (Orange Money, Garoua)
- `dataset_prediction_agent_demo_2.csv` (MTN Mobile Money, Ngaoundéré)
- `dataset_prediction_agent_demo_3.csv` (Orange Money, Douala)
- `comptes_a_creer_3agents_prediction.csv` : les 3 comptes correspondants
  à créer avant import.

(Le dataset d'entraînement `dataset_entrainement_20agents_12semaines.csv` +
`comptes_a_creer_20agents.csv` restent inchangés — l'entraînement se fait
toujours sur un seul gros fichier, seule la prédiction individuelle se fait
maintenant fichier par fichier.)

## Tests effectués

- Compilation de main.py, ui_stock.py, csv_stock_import.py sans erreur.
- Entraînement sur les 20 agents (240 échantillons, modèle actif).
- Import séparé des 3 fichiers, un par un (24/24 lignes chacun, 0 erreur à
  chaque fois) : à chaque import, vérification que la fenêtre d'aperçu
  contient bien un tableau de 24 lignes × 8 colonnes avec les bonnes
  données, et que la liste déroulante passe de 20 → 21 → 22 → 23 agents.
- Prédiction déclenchée pour l'agent le plus récemment importé : résultat
  cohérent (`source: "hybride (règles + ML)"`), vérifié par un appel direct
  à `predict_epuisement()`.
