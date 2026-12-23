# Choix du fournisseur — espace Commerçant

## Demande traitée

L'application doit présenter au commerçant une partie **choix de
fournisseur** avant l'envoi de sa demande de financement.

## Où : Espace Commerçant → onglet "Financement"

Dans le formulaire "📝 Nouvelle Demande de Financement", un nouveau champ
**"Fournisseur à solliciter"** (liste déroulante) apparaît en premier,
au-dessus du montant. Il liste les institutions financières inscrites en
tant que fournisseur de profil **"commerçants"** (banques, IMF,
coopératives — via `database.get_fournisseurs_commercants()`), actives.

- Le commerçant doit choisir un fournisseur avant d'envoyer sa demande ;
  sinon un message d'erreur dédié s'affiche et rien n'est envoyé.
- S'il n'y a aucun fournisseur "commerçants" inscrit dans l'application,
  la liste affiche "Aucun fournisseur disponible pour le moment" et se
  désactive (pas de blocage silencieux, l'information est explicite).
- La liste se recharge à chaque fois que la page est rafraîchie /
  réaffichée, pour prendre en compte les nouveaux fournisseurs inscrits
  entre-temps.

## Effet du choix : la demande est adressée à CE fournisseur

- `demandes_credit.partenaire_id` est renseigné avec le fournisseur choisi
  à l'envoi (`create_demande_financement(..., partenaire_id=...)`).
- Côté fournisseur (`PartenaireFinancementPage`, onglet "Demandes
  Financement"), `database.get_demandes_financement()` filtre désormais
  par `partenaire_id` : chaque fournisseur ne voit que les demandes qui
  lui ont été explicitement adressées (plus, pour ne rien casser, les
  éventuelles anciennes demandes créées avant cette fonctionnalité et donc
  sans fournisseur choisi).
- L'historique du commerçant (`ClientFinancementPage`) affiche désormais
  une colonne **"Fournisseur"** indiquant à qui chaque demande a été
  envoyée.

## Fichiers modifiés

- `database.py` :
  - nouvelle fonction `get_fournisseurs_commercants()` (liste des
    fournisseurs actifs de type `commercants`)
  - `get_demandes_financement()` : nouveau paramètre `partenaire_id`
    (filtre les demandes adressées à ce fournisseur, ou non assignées)
  - `get_demandes_credit_by_client()` et `get_demandes_financement()` :
    jointure ajoutée sur `partenaires` pour exposer `fournisseur_choisi`
    (nom de l'institution)
- `main.py` :
  - `ClientFinancementPage` : combo "Fournisseur à solliciter", méthode
    `_charger_fournisseurs()`, contrôle obligatoire dans `_envoyer()`,
    colonne "Fournisseur" dans le tableau d'historique
  - `PartenaireFinancementPage.refresh()` : filtre désormais par
    `self.partenaire["id"]`
  - traductions FR/EN ajoutées (`financement_fournisseur_lbl`,
    `financement_fournisseur_placeholder`, `financement_fournisseur_aucun`,
    `financement_fournisseur_required_error`, colonnes d'historique mises
    à jour)

Aucune migration de schéma nécessaire : la colonne `partenaire_id` sur
`demandes_credit` existait déjà (prévue mais non exploitée côté UI
jusqu'ici).

## Tests effectués

- Compilation (`ast.parse`) de `main.py` et `database.py`.
- Scénario de bout en bout (offscreen) : deux fournisseurs "commerçants"
  créés, un commerçant inscrit, sélection d'un fournisseur dans le combo,
  envoi de la demande → vérifié que seul le fournisseur choisi la voit
  dans son espace, que l'autre fournisseur ne la voit pas, que l'historique
  du commerçant affiche le bon nom de fournisseur, et que l'envoi sans
  fournisseur sélectionné est bien bloqué.
- Cas sans aucun fournisseur inscrit : combo désactivé avec message
  explicite, vérifié.
