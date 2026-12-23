# Espace Agent → Paramètres → Modèle IA : clarification de l'import "demande non servie"

## Contexte

Dans Paramètres ⚙️ → onglet "🤖 Modèle IA" de l'espace Agent, le bloc
"📥 Importer un historique réel des agents commerciaux" permettait déjà
d'importer deux types de fichiers réels (ventes / demandes non servies)
pour entraîner le modèle de prévision d'approvisionnement, mais :

- le rôle du fichier "demandes non servies" (pourquoi c'est différent des
  ventes, à quoi ça sert) n'était pas expliqué dans l'interface ;
- un seul bouton "Télécharger le modèle CSV" existait, et il ne générait
  que le modèle du fichier **ventes** — impossible de télécharger un modèle
  vide pré-rempli avec les bonnes colonnes pour le fichier **demandes non
  servies**.

## Ce qui a changé

- Ajout de deux paragraphes explicatifs dans le bloc d'import :
  - **Ventes / mouvements de stock** : l'historique réel des transactions
    (ventes, réapprovisionnements, ajustements).
  - **Demandes non servies** : le journal de ce qu'un agent *aurait vendu*
    s'il avait eu assez de stock (demandes servies / partiellement servies
    / non servies faute de stock). Signal-clé pour que le modèle distingue
    un agent qui vend peu par manque de demande d'un agent qui vend peu
    parce qu'il est en rupture, afin de ne pas sous-financer indéfiniment
    un agent très demandé.
- Nouvelle fonction `csv_stock_import.generer_template_demande_non_servie_csv()`
  qui génère un CSV vide avec les bons en-têtes (username, operateur, zone,
  date, numero_client_fictif, montant_demande, montant_servi,
  montant_non_servi, statut) et une ligne d'exemple.
- Deux boutons de téléchargement de modèle, désormais bien distingués :
  - "📄 Télécharger le modèle CSV (ventes)"
  - "📄 Télécharger le modèle CSV (demandes non servies)" (nouveau)

## Tests effectués

- Génération des deux modèles CSV en local, vérification des en-têtes.
- Réimport du modèle "demandes non servies" généré : erreur attendue sur
  l'exemple ("jean.agent" est fictif), puis import réussi de bout en bout
  après remplacement par un vrai nom d'utilisateur agent existant
  (1/1 ligne importée, 0 erreur).
- Rendu de l'onglet Paramètres en mode offscreen : les 4 boutons
  (import ventes, import demandes non servies, modèle ventes, modèle
  demandes non servies) sont bien présents avec des libellés distincts.
- Compilation de main.py et csv_stock_import.py sans erreur.
