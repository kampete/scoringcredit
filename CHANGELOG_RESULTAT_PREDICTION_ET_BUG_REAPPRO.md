# Résultat de prédiction reformulé + correction de deux bugs

## Demande initiale

Reformuler le résultat de "🔮 2. Prédire pour cet agent" pour afficher, par
agent : le montant d'approvisionnement reçu, le montant vendu au cours de
la semaine, et le montant d'approvisionnement estimé à recevoir la semaine
prochaine pour écouler sans rupture ni surplus.

## Bug n°1 (trouvé en testant) : "montant reçu" à 0 FCFA

À la création du cycle de stock d'un agent, le système journalise
automatiquement un mouvement technique "reapprovisionnement de 0 FCFA"
(horodaté à l'instant précis de l'import/création — donc toujours "le plus
récent" chronologiquement). Ce mouvement fantôme prenait la place du vrai
dernier réapprovisionnement. Corrigé en filtrant `montant > 0` partout où
les mouvements `reapprovisionnement` sont sélectionnés dans
`demand_forecast.py`.

## Bug n°2 (signalé par l'utilisateur) : "vendu" pouvait dépasser "reçu"

Un agent ne peut pas vendre plus que ce qu'il a reçu — un montant vendu
supérieur au montant reçu est une incohérence. Cause : "montant reçu"
utilisait le dernier réapprovisionnement réel, mais "montant vendu"
utilisait une **moyenne glissante sur 7 jours calendaires**, qui pouvait
chevaucher deux cycles de réapprovisionnement différents et donc sommer des
ventes ne correspondant pas au même envoi de stock.

Corrigé avec une nouvelle fonction, `demand_forecast.cycle_reappro_en_cours()`,
qui calcule "reçu vs vendu" sur **le même cycle** : depuis la date du
dernier réapprovisionnement réel jusqu'à maintenant — garantissant que
`vendu ≤ reçu` chaque fois que les données sont cohérentes.

## Effet de bord découvert en retestant : dataset d'entraînement corrigé

En vérifiant le résultat sur les 10 agents réels, le fichier
`dataset_entrainement_10agents_reels_etendu.csv` (livré précédemment)
s'est révélé mal orienté dans le temps : la semaine réelle (03/08/2026)
était placée en **premier**, suivie de 21 semaines simulées qui
s'étendaient jusqu'en **décembre 2026** — donc dans le futur par rapport à
aujourd'hui (19/09/2026). Une semaine simulée de mi-septembre finissait
ainsi par masquer, dans les calculs "en direct", les vraies données
importées ensuite via les fichiers individuels de prédiction.

**Régénéré dans le bon sens** : les 21 semaines simulées couvrent
maintenant le passé (09/03/2026 → 27/07/2026), et la semaine réelle
(03/08/2026) reste la **dernière** du dataset — comme dans la réalité.
Plus aucun chevauchement possible avec les fichiers de prédiction
individuels (qui, eux, sont décalés vers la fenêtre récente).

## Tests effectués

- Compilation de demand_forecast.py et main.py sans erreur.
- Import du dataset d'entraînement régénéré : 220/220 lignes, 0 erreur ;
  entraînement réussi (220 échantillons, MAE ≈ 19 676 FCFA).
- Prédiction pour les 10 agents réels, un par un (import individuel puis
  prédiction) : dans les 10 cas, **montant vendu ≤ montant reçu**, et les
  valeurs affichées correspondent exactement aux vraies données de terrain
  (ex. agentA: reçu 681 900 FCFA, vendu 468 357 FCFA — identique au calcul
  fait directement à partir des fichiers source).

