# CréditScore AI Cameroun — Module Stock Agents & Redistribution (MVP)

Ce dossier contient votre projet **intégré et directement exécutable** :
tous les fichiers existants ont été conservés (scoring crédit, sécurité,
UI PyQt5) et le nouveau module de gestion du stock agents a été **branché
dans `main.py`**, pas livré à côté.

## Lancer l'application

```bash
pip install -r requirements.txt
python main.py
```

Un nouvel onglet **"📦 Stock & Redistribution"** apparaît dans la barre de
navigation, entre "Scoring IA" et "Partenaires".

## Ce qui a été ajouté

| Fichier | Rôle |
|---|---|
| `stock_database.py` | 3 nouvelles tables SQLite (`agents_stock`, `stock_mouvements`, `redistributions`) — n'affecte aucune table existante |
| `csv_stock_import.py` | Import/export CSV du stock — le cœur du MVP sans API opérateur |
| `demand_forecast.py` | Prévision du risque de rupture — règles explicables dès le jour 1, complétées par du ML dès que vous avez assez de données réelles |
| `redistribution_engine.py` | Matching automatique entre agents en surplus et agents en déficit, dans la même zone/opérateur |
| `ui_stock.py` | L'onglet PyQt5 : tableau de la situation du stock, import/export CSV, génération et validation des redistributions |
| `train_forecast_model.py` | Script CLI à lancer périodiquement une fois assez de données réelles accumulées |

## Ce qui a été modifié dans vos fichiers existants

- **`config.py`** : 4 lignes ajoutées en fin de fichier (paramètres du module stock)
- **`main.py`** : imports des nouveaux modules, un onglet ajouté à la sidebar, la page branchée au `QStackedWidget`, et `sdb.init_stock_tables()` appelé au démarrage — `database.py`, `ml_engine.py`, `ml_model.py` et le reste **n'ont pas été touchés**

## Ce qui a été testé

- Compilation de tous les fichiers (`py_compile`)
- Import réel de `main.py` avec PyQt5 (mode offscreen)
- Cycle complet en conditions réelles : création de 2 agents → démarrage de
  cycles de stock → ventes simulées (un agent en sur-régime, l'autre au
  ralenti) → détection automatique du risque de rupture chez le premier →
  détection du surplus chez le second → proposition de redistribution →
  validation → transfert réel du stock vérifié en base

## Prochaine étape logique

Utilisez l'app en conditions réelles (saisie manuelle ou import CSV) pour
accumuler de l'historique. Une fois `STOCK_ML_MIN_SAMPLES` points de
données réelles atteints (200 par défaut, réglable dans `config.py`),
lancez `python train_forecast_model.py` : le système bascule
automatiquement sur la prévision hybride (règles + ML) sans rien changer
au code.

Les données accumulées via `csv_stock_import.exporter_situation_stock_csv()`
constituent aussi votre meilleur argument chiffré pour ouvrir les
discussions d'intégration API avec Orange et MTN.

---

## Mise à jour : Agents Commerciaux Orange / MTN & Clients Fictifs

Cette section documente l'évolution demandée : remplacer la logique
"clients demandeurs de prêt" par la vraie clientèle du projet — des agents
commerciaux revendeurs de crédit, scindés par opérateur, dont on trace les
ventes jusqu'au client final (numéro fictif, en attendant l'API opérateur).

### Nouveau fichier

| Fichier | Rôle |
|---|---|
| `agents_commerciaux.py` | Génère/réutilise des numéros de clients fictifs plausibles (bons préfixes MTN/Orange), enregistre les ventes agent→client, agrège le rythme de vente par **jour / semaine / mois** par agent, répartit les agents en deux groupes (Orange / MTN), et génère un jeu de données de démonstration complet |

### Ce qui a changé dans les fichiers existants (migrations additives, aucune donnée existante affectée)

- **`stock_database.py`** :
  - `agents_stock` gagne une colonne `numero_commercial` (le numéro que l'agent communique à ses clients)
  - `stock_mouvements` gagne une colonne `numero_client_fictif` (rempli pour chaque vente)
  - `creer_ou_maj_agent_stock()`, `enregistrer_mouvement()`, `enregistrer_vente()` acceptent ces nouveaux paramètres (optionnels, rétrocompatibles)
- **`csv_stock_import.py`** : colonne `numero_client_fictif` optionnelle en fin de CSV — si absente, un numéro est généré automatiquement pour chaque ligne `vente`
- **`ui_stock.py`** :
  - champ **N° commercial** dans le formulaire de création/renouvellement de cycle
  - nouveau bouton **🧾 Enregistrer une vente** (choix de l'agent, montant, numéro client optionnel — sinon généré/réutilisé automatiquement)
  - colonne **N° commercial** dans le tableau de situation du stock
  - nouveau bouton **👥 Clients** par agent : ouvre le détail des clients fictifs servis (nb d'achats, total, dernière vente) + synthèse **aujourd'hui / 7 derniers jours / 31 derniers jours**

### Comment ça répond à votre demande

1. **Approvisionnement selon le besoin réel, jour/semaine/mois** : déjà couvert par `demand_forecast.py` (moyennes 7j/14j/30j) — et maintenant visible aussi côté fournisseur via `agents_commerciaux.ventes_par_periode()` / `resume_ventes_agent()`, sur les vraies ventes horodatées.
2. **Deux groupes distincts, Orange et MTN** : natif via la colonne `agents_stock.operateur` — `agents_commerciaux.get_agents_par_operateur()` retourne directement les deux listes séparées.
3. **Numéro commercial de l'agent + numéros fictifs de ses clients** : chaque vente (`enregistrer_vente_agent`) génère ou réutilise un numéro client plausible ; `get_clients_fictifs_agent()` donne, pour un agent, la liste de tous les clients qu'il a "servis".

### Testé de bout en bout

- Génération de 6 agents de démonstration (3 Orange / 3 MTN), historique de 30 jours, ventes avec clients fictifs
- Rendu réel de l'onglet PyQt5 (mode offscreen) avec ces données
- Scénario différenciateur : un agent qui vend vite (risque de rupture détecté à 100%) et un agent lent (surplus) → proposition de redistribution générée automatiquement → validée → stock réellement transféré en base
- Import CSV avec génération automatique du numéro client fictif

### Import/export CSV — nouveau format

```
username;operateur;type_mouvement;montant;date_mouvement;reference;notes;numero_client_fictif
jean.agent;MTN Mobile Money;vente;15000;2026-08-09;;;
```
(dernière colonne vide = numéro généré automatiquement)

### ⚠️ Ce qui reste à votre décision : l'ancien système "Clients"

Votre projet contenait à l'origine un module de **scoring de crédit pour
clients individuels demandeurs de prêt** (tables `clients`, `credit_scores`,
`demandes_credit`, `transactions` liées à un client, rapports signés,
messagerie client, consentement RGPD, demandes de suppression de compte —
essentiellement `database.py` lignes ~74-1370, `ml_engine.py`, `ml_model.py`,
et plusieurs onglets/formulaires dans `main.py`).

Je n'ai **rien supprimé** de ce système : il continue de fonctionner tel
quel, mais **il n'est plus utile à la logique métier que vous décrivez**
(votre "client" est maintenant le client final d'un agent commercial, pas
un demandeur de microcrédit). Je n'ai pas voulu le retirer à l'aveugle car
c'est une bascule lourde (des milliers de lignes dans `main.py`) qui mérite
votre confirmation explicite sur ce qu'il faut garder — par exemple :

- Gardez-vous le système d'authentification/rôles/audit (`users`, `log_audit`,
  `security_utils.py`) ? → **oui, indispensable**, ne pas toucher.
- Le scoring de fiabilité par ML (`ml_engine.py`/`ml_model.py`) pourrait être
  **réorienté** vers un score de fiabilité de l'agent commercial (idée déjà
  évoquée dans votre document) plutôt que supprimé.
- Les tables/onglets `clients`, `credit_scores`, `demandes_credit`, rapports
  signés, messagerie, consentement RGPD : candidats à la suppression complète
  si vous confirmez qu'ils ne servent plus à rien dans la nouvelle version.

Dites-moi ce que vous voulez garder/retirer et je fais cette passe de
nettoyage dans une prochaine itération, pour éviter de casser une partie
de l'application par erreur.

