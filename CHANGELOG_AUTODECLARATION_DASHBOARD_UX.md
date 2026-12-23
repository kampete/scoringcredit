# Auto-déclaration agent, cohérence reçu/vendu/restant, objectif dashboard, spinner import, nettoyage boutons

## 1. L'agent peut désormais déclarer lui-même son approvisionnement

Jusqu'ici, un agent fraîchement inscrit ne pouvait rien faire tant qu'un
administrateur n'avait pas démarré son cycle de stock manuellement (message
"Votre administrateur doit démarrer votre premier cycle").

Nouveau bouton **"📥 Déclarer mon approvisionnement"** dans son espace
Stock (`AgentStockPage`) : l'agent renseigne opérateur, ville, quartier et
montant reçu, et son cycle de stock démarre immédiatement
(`stock_database.creer_ou_maj_agent_stock`). Utilisable aussi bien pour le
tout premier cycle après inscription que pour déclarer un nouveau
réapprovisionnement plus tard.

Ces déclarations passent par le même journal (`stock_mouvements`) que les
imports CSV de prédiction — donc automatiquement cohérentes avec eux, sans
double saisie à faire concorder manuellement.

## 2. Cohérence vendu + stock restant = montant initial

Déjà garantie structurellement par `stock_database.enregistrer_vente()`
(qui décrémente `stock_actuel` du montant vendu à chaque vente) — vérifiée
explicitement par un test dédié : après une déclaration d'approvisionnement
de 150 000 FCFA puis une vente de 40 000 FCFA, `stock_actuel` (110 000) +
`vendu_semaine` (40 000) = 150 000, exact.

## 3. Tableau de bord : objectif hebdomadaire cumulé, désormais utile

La carte existait déjà mais affichait toujours 0 FCFA, car elle lisait un
champ (`objectif_hebdomadaire`) que rien ne renseignait jamais. Elle
utilise maintenant, à défaut d'objectif fixé manuellement, la
recommandation en direct du modèle (`financement_agents.
recommander_financement_agent()` → `montant_recommande_financement`) pour
chaque agent, et en fait la somme. Sous-titre mis à jour ("estimé par le
modèle") pour que la nature de ce chiffre soit claire.

## 4. Spinner pendant l'import du fichier d'entraînement

Le bouton "📥 Importer CSV/Excel (ventes)" (entraînement) tournait
auparavant en bloquant l'UI sans indication visuelle. Il utilise maintenant
le même mécanisme que l'import de prédiction (`CsvPredictionImportWorker`,
en arrière-plan) avec une fenêtre "Importation du fichier d'entraînement en
cours, veuillez patienter…" à barre indéterminée animée.

## 5. Retrait des boutons de modèle CSV "ventes"

Retirés (jugés sans utilité par l'utilisateur) : "📄 Télécharger le modèle
CSV (ventes, détaillé)" et "📄 Télécharger le modèle CSV (ventes,
hebdomadaire)", ainsi que les méthodes associées devenues mortes. Le
bouton de modèle pour les "demandes non servies" est conservé (non visé
par la remarque).

## Tests effectués

- Compilation de main.py et ui_stock.py sans erreur.
- Nouvel agent sans aucun cycle de stock → déclaration de 150 000 FCFA via
  `ApprovisionnementDialog` simulé → cycle créé correctement
  (`stock_initial_cycle` = `stock_actuel` = 150 000).
- Vente de 40 000 FCFA enregistrée ensuite → `stock_actuel` (110 000) +
  `vendu_semaine` (40 000) = 150 000 (cohérence vérifiée explicitement).
- Entraînement réel sur les 10 agents (220 échantillons) puis import de 3
  fichiers de prédiction individuels : carte "Objectif hebdomadaire
  cumulé" du tableau de bord passe de 0 à 2 305 732 FCFA (valeur réelle
  issue du modèle).
- Vérifié que les boutons de modèle ventes détaillé/hebdomadaire ont
  disparu de `SettingsPage`, et que celui des demandes non servies est
  toujours présent.
- Vérifié la présence des nouveaux handlers d'import en arrière-plan pour
  le fichier d'entraînement.
