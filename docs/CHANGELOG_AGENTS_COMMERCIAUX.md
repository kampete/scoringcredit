# Changelog — Remplacement du module "Clients" par les Agents Commerciaux

## Contexte

L'application gérait à l'origine un scoring crédit **individuel** (comptes
clients, demandes de crédit, rapports PDF signés). Le projet a pivoté vers
son vrai objectif métier : aider un fournisseur (Orange / MTN) à
réapprovisionner ses **agents commerciaux revendeurs de crédit électronique**
en fonction de leurs besoins réels (rythme de vente jour / semaine / mois),
au lieu d'un scoring de particuliers.

Ce module client n'avait donc plus sa place. Il a été retiré et remplacé par
la logique agents commerciaux, déjà en partie construite dans
`agents_commerciaux.py` et `ui_stock.py`.

## Ce qui a été supprimé de `main.py` (≈ 2 065 lignes, -43 %)

- **Interface Client** complète : écran de connexion, page score, page
  transactions, page messagerie, boîte de réception, page rapport
  (`ClientUserWindow` et ses 5 pages).
- **Portail NDAPPA** à double mode (`NdappaPortalWindow`, `_SubLoginDialog`) —
  n'avait de sens que pour basculer vers le mode "utilisateur/client".
- **Module admin de scoring individuel** : `ClientFormDialog`,
  `ClientDetailWidget` (+ génération de rapport PDF de scoring individuel),
  `ClientsPage`, `ScoringPage`.
- **Messagerie client** : `MessagesAdminPage`, `SignatureDialog` (signature
  numérique des rapports de scoring individuel).
- Onglets de la sidebar admin "Clients", "Scoring", "Messages".

Rien n'a été supprimé côté `database.py` (tables `clients`,
`credit_scores`, `demandes_credit`, `messages`…) : elles restent en base
pour ne rien casser, mais ne sont plus utilisées par l'interface.

## Ce qui a été ajouté

- **`AgentsCommerciauxPage`** (nouvel onglet sidebar "🧑‍💼 Agents
  Commerciaux") : deux sous-onglets **Orange** / **MTN**, un tableau par
  agent (nom, numéro commercial, ville, vendu aujourd'hui / 7 j / 31 j,
  nombre de clients distincts), et le détail des **numéros de clients
  fictifs** servis par l'agent sélectionné (nombre d'achats, montant total,
  première/dernière vente). S'appuie entièrement sur les fonctions déjà
  existantes de `agents_commerciaux.py` (`get_agents_par_operateur`,
  `resume_ventes_agent`, `get_clients_fictifs_agent`).

## Routage de connexion simplifié

- `admin`, `super_admin`, `agent`, `analyste` → interface complète
  (`MainWindow`, avec le nouvel onglet Agents Commerciaux).
- `partenaire` → espace partenaire (`PartenaireWindow`, inchangé).
- Les rôles `client_user` / `admin_user` n'ont plus d'interface associée.

## Rappel : ce que fait déjà `agents_commerciaux.py` (non modifié)

- Sépare nativement les agents en deux groupes **Orange** / **MTN**
  (colonne `agents_stock.operateur`).
- Chaque agent a un **numéro commercial** (`numero_commercial`).
- Chaque vente enregistrée génère ou réutilise un **numéro de client
  fictif** plausible (bon préfixe opérateur camerounais) — voir
  `enregistrer_vente_agent()` et `generer_numero_client_fictif()`.
- Agrégation des ventes par **jour / semaine / mois** —
  `ventes_par_periode()`, `resume_ventes_agent()` — c'est la donnée qui
  sert à décider du réapprovisionnement (onglet "Stock &
  Redistribution").

## Financement des agents (vue fournisseur) — combinaison de modèles IA

Nouveau module `financement_agents.py`, exposé dans l'onglet **💰
Financement (vue fournisseur)** de Stock & Redistribution. Objectif :
donner au fournisseur (Orange/MTN) le montant exact à fournir à chaque
agent au prochain cycle, sans surplus ni déficit.

Combine deux signaux :
1. **Prévision hybride règles + ML** (`demand_forecast.py`, déjà
   existant) — médiane et scénario prudent (P90) du volume de vente
   attendu, à partir de l'historique réel de l'agent.
2. **Taux de satisfaction de la demande** (nouveau) — calculé à partir de
   la table `demandes_non_servies`, qui journalise les demandes clients
   servies/partiellement servies/non servies faute de stock. Corrige la
   prévision à la hausse pour les agents dont l'historique de ventes est
   « censuré » par des ruptures fréquentes (ils vendent moins que leur
   vraie demande, pas parce que leurs clients ont disparu).

Nouveaux fichiers/éléments :
- `stock_database.py` : table `demandes_non_servies` +
  `enregistrer_demande_non_servie()`, `get_demandes_agent()`,
  `get_taux_satisfaction_agent()`.
- `csv_stock_import.py` : `importer_csv_demande_non_servie()` — format
  `username;operateur;zone;date;numero_client_fictif;montant_demande;
  montant_servi;montant_non_servi;statut`.
- `financement_agents.py` : `recommander_financement_agent()`,
  `recommandations_financement_tous_agents()`,
  `synthese_besoin_financement()`.
- `importer_donnees_reelles.py` : script d'orchestration pour charger un
  lot de données terrain (`agents_a_creer.csv`, ventes par agent,
  `demande_non_servie.csv`) et entraîner le modèle de prévision en une
  commande — `python importer_donnees_reelles.py /chemin/vers/dossier_csv`.
- `ui_stock.py` : onglet « 💰 Financement (vue fournisseur) » — tableau
  agent par agent (statut déficit/équilibre/surplus), synthèse globale,
  détail du calcul par agent (clic droit), export CSV pour le fournisseur.

Entraîné et validé sur le jeu de données réel fourni (10 agents, ~14 500
ventes, 383 demandes non servies) : modèle ML de prévision entraîné avec
succès (MAE ≈ 265 FCFA), recommandations cohérentes (agents à stock=0 et
faible taux de satisfaction correctement identifiés en déficit critique).

## Tests effectués avant livraison

- Compilation syntaxique (`py_compile`) de `main.py`.
- Import réel de l'application avec PyQt5 en mode offscreen.
- Génération de données de démonstration (agents Orange/MTN, historique
  de ventes, clients fictifs).
- Ouverture de `MainWindow`, navigation dans tous les onglets (Dashboard,
  Agents Commerciaux, Stock & Redistribution, Partenaires, Paramètres).
- Vérification de l'affichage des tableaux Orange/MTN et du détail des
  clients fictifs par agent.
- Vérification du routage de connexion pour tous les rôles restants
  (admin, super_admin, agent, analyste).

## Pour démarrer

```bash
pip install -r requirements.txt
python main.py
```

Comptes par défaut créés à la première initialisation de la base :
`aisatou` (admin), `NDAPPA` (super_admin — route maintenant directement
vers l'interface complète).

## Import de données réelles + entraînement depuis l'onglet Agents Commerciaux

Ajout d'un troisième onglet **⚙️ Paramètres** dans `AgentsCommerciauxPage`
(`main.py`), pour ne plus dépendre du script en ligne de commande
`importer_donnees_reelles.py` quand un superviseur dispose d'un fichier
réel d'historique de transactions :

- **📥 Importer CSV / Excel (ventes)** — importe un fichier de mouvements
  de stock (ventes, réapprovisionnements, ajustements) au format CSV ou
  Excel (.xlsx/.xls), mêmes en-têtes que le CSV existant. Réutilise
  `csv_stock_import.importer_csv_stock()`.
- **📥 Importer CSV / Excel (demandes non servies)** — idem pour le
  journal de demande non servie (`importer_csv_demande_non_servie()`).
- **📄 Télécharger le modèle CSV** — génère le fichier vierge avec les
  bons en-têtes.
- **🚀 Entraîner le Modèle avec ces données** — relance
  `demand_forecast.train_forecast_model()` en tâche de fond (réutilise
  `ForecastTrainWorker` de `ui_stock.py`), avec statut du modèle actif
  affiché (échantillons, MAE, date d'entraînement).

`csv_stock_import.py` sait désormais lire directement les fichiers Excel
(.xlsx/.xlsm/.xls, première feuille) en plus du CSV — nouvelle fonction
interne `_lire_lignes_fichier()`, utilisée par `importer_csv_stock()` et
`importer_csv_demande_non_servie()`. Nécessite le paquet `openpyxl`
(ajouté à `requirements.txt`).
