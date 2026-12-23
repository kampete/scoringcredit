# Import CSV/Excel & simulation des transactions marchandes ("Mes Transactions")

## Demande
Dans l'onglet **Mes Transactions** du commerçant, ajouter un bouton pour importer
un fichier CSV/Excel contenant l'historique de ses paiements marchands et retraits
marchands. À défaut de fichier, permettre de simuler des paiements/retraits fictifs,
afin de calculer un score à joindre au dossier de financement soumis aux fournisseurs.

## Livré

### 1. Nouveau type de transaction
- `config.py` : ajout de `"Retrait marchand"` dans `TRANSACTION_TYPES` (à côté de
  `"Paiement marchand"` qui existait déjà).

### 2. Nouveau module `csv_transactions_import.py`
- `importer_transactions_client(chemin, client_id)` — importe un CSV (`;` ou `,`)
  ou Excel (.xlsx/.xlsm/.xls). En-têtes attendus :
  `date;type;montant;operateur;reference;description` (seuls `date`, `type`,
  `montant` sont obligatoires). Le `type` accepte "Paiement marchand"/"Retrait
  marchand" avec tolérance de casse/accents/variantes ("paiement", "retrait",
  "vente", "encaissement", "décaissement"...). Ne bloque pas sur la première
  erreur : rapport détaillé `{lignes_traitees, lignes_importees, erreurs}`.
- `generer_template_csv(chemin)` — génère un modèle CSV à remplir.
- `simuler_transactions_marchand(client_id, nb_paiements, nb_retraits, jours, ...)`
  — génère des paiements/retraits marchands fictifs mais réalistes (paiements
  plus nombreux/plus petits, retraits plus rares/plus gros) répartis sur la
  période choisie.

### 3. Interface (`main.py` — `ClientTransactionsPage`)
Onglet "Mes Transactions" enrichi de 4 boutons :
- **📂 Importer CSV/Excel** → sélection de fichier, import, rapport de succès/erreurs.
- **📄 Télécharger le modèle** → génère et enregistre le CSV vierge à remplir.
- **🎲 Simuler mes transactions** → boîte de dialogue (nb paiements, nb retraits,
  période en jours) puis génération.
- **🧠 Calculer mon score** → relance directement le calcul du score (réutilise
  `ScoreWorker`, déjà utilisé par l'onglet "Mon Score") sans avoir à changer d'onglet.

Traductions FR/EN ajoutées pour tous les nouveaux textes.

### 4. Correction du moteur de scoring (`ml_engine.py`)
Deux ajustements nécessaires pour que le score reflète réellement l'activité
marchande importée/simulée, plutôt que de rester artificiellement bas :

- `"Retrait marchand"` est maintenant compté comme un retrait (au même titre
  que `"Retrait"`) dans `total_retraits`/`nb_retraits`/`ratio_depot_retrait` —
  sinon ce nouveau type restait invisible du scoring.
- **Pour un compte commerçant uniquement** (détecté via la table `commercants`,
  donc sans risque de faux positif sur un profil "client" classique dont la
  profession serait par hasard "Commerçant(e)"), `"Paiement marchand"` est
  compté comme une entrée d'argent (au même titre qu'un `"Dépôt"`) dans
  `total_depots`/`ratio_depot_retrait` — puisque pour un commerçant, un
  paiement marchand est un encaissement reçu d'un client, pas une dépense.
  Le composant "Activité marchande" (fréquence) n'est pas modifié.

Testé de bout en bout (hors PyQt, logique pure) : avant correction, un
commerçant avec 452 531 FCFA de paiements marchands reçus et 235 319 FCFA de
retraits sur 60 jours obtenait un score de 360/1000 ("Faible") — après
correction, 451/1000, ratio dépôt/retrait et volume financier calculés
correctement (1.92 et 452 531 FCFA reconnus). Vérifié qu'un profil "client"
classique (non lié à la table `commercants`) garde le comportement original
inchangé, y compris dans le cas limite où sa profession démo vaut par hasard
"Commerçant(e)".

## Tests effectués
- Compilation de tous les fichiers `.py` du projet.
- Import CSV valide (modèle généré) → 2/2 lignes importées.
- Import CSV avec erreurs (type invalide, montant négatif, variante minuscule
  acceptée) → rapport d'erreurs correct, lignes valides importées quand même.
- Simulation de transactions → transactions ajoutées, visibles dans le tableau,
  compteur mis à jour.
- Calcul du score de bout en bout avec l'historique importé + simulé.
- Ouverture réelle de `CommercantWindow` (PyQt5, mode offscreen) avec le nouvel
  onglet "Mes Transactions" fonctionnel (boutons, dialogue de simulation).
