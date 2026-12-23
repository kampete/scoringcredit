# Scission "Importer + prédire" en deux étapes séparées

## Demande

Scinder le bloc "🔮 Prédiction pour un Agent" en deux actions distinctes :
1. importer le fichier de prédiction,
2. faire la prédiction pour l'agent choisi,
au lieu d'un seul bouton qui faisait les deux à la fois et affichait la
prédiction de tous les agents du fichier automatiquement.

## Ce qui a changé (Paramètres → Modèle IA → 🔮 Prédiction pour un Agent)

- **Avant** : un seul bouton "🔮 Importer le fichier de l'agent et prédire"
  qui importait le fichier ET affichait immédiatement la prédiction de
  chaque agent trouvé dedans, sans possibilité de choisir.
- **Maintenant**, deux étapes bien séparées :
  1. **"📥 1. Importer le fichier de prédiction"** — importe le fichier
     (CSV/Excel, mêmes colonnes qu'avant) sans calculer aucune prédiction.
     Les agents identifiés dans ce fichier sont automatiquement placés en
     tête d'une nouvelle liste déroulante.
  2. **Liste déroulante "Agent :"** — tous les agents du système
     (nouvellement importés en premier), rafraîchissable à tout moment via
     le bouton 🔄 sans avoir à réimporter un fichier.
  3. **"🔮 2. Prédire pour cet agent"** — calcule et affiche la prédiction
     uniquement pour l'agent actuellement sélectionné dans la liste.

Avantages concrets de cette séparation :
- on peut importer un fichier une seule fois puis relancer la prédiction
  plusieurs fois (pas besoin de réimporter à chaque fois) ;
- on peut prédire pour n'importe quel agent déjà présent en base, sans
  avoir de fichier à importer du tout ;
- avec un fichier contenant plusieurs agents, on choisit explicitement
  lequel prédire au lieu de recevoir un pavé de résultats pour tous d'un
  coup.

## Datasets régénérés (conformes au nouveau flux)

Le format CSV n'a pas changé (toujours `username;operateur;type_mouvement;
montant;date_mouvement;reference;notes;numero_client_fictif`), donc les
datasets restent compatibles tels quels. Ils ont été régénérés pour
illustrer clairement le nouveau flux en deux temps :

- `dataset_entrainement_20agents_12semaines.csv` + `comptes_a_creer_20agents.csv`
  (inchangés) : dataset d'entraînement, 20 agents × 12 semaines.
- `dataset_fichier_prediction_3agents.csv` (nouveau, remplace l'ancien
  fichier à un seul agent) : **3 agents** (`agent_demo_1` Orange Money,
  `agent_demo_2` MTN Mobile Money, `agent_demo_3` Orange Money), hors
  entraînement, 12 semaines se terminant proche d'aujourd'hui — pour bien
  démontrer l'intérêt de la liste déroulante : un seul import, puis choix
  de l'agent à prédire.
- `comptes_a_creer_3agents_prediction.csv` (nouveau) : les 3 comptes à
  créer avant d'importer le fichier ci-dessus.

## Tests effectués

- Compilation de main.py sans erreur.
- Entraînement sur les 20 agents (240 échantillons, seuil par défaut
  200 dépassé, modèle actif).
- Import du fichier à 3 agents (72/72 lignes, 0 erreur) : la liste
  déroulante passe de 20 à 23 agents, avec les 3 nouveaux en tête, dans
  l'ordre d'apparition du fichier.
- Sélection et prédiction indépendante pour chacun des 3 agents
  (`source: "hybride (règles + ML)"` à chaque fois, confirmant l'usage du
  modèle entraîné) : ventes prévues médianes respectivement 62 951 / 94 900
  / 93 657 FCFA.
- Vérification croisée : chaque prédiction obtenue via le bouton correspond
  exactement à un appel direct de `forecast.predict_epuisement()`.
