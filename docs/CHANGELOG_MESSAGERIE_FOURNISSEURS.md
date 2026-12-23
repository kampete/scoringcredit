# Changelog — Messagerie agents/fournisseurs/admin + deux profils de fournisseur

## 1. Espace Agent commercial : "Partenaires" → "Messages"

Dans l'interface partagée admin/agent (`MainWindow`), l'onglet **Partenaires**
(gestion des institutions finançant les commerçants) n'avait pas sa place
côté agent commercial : il est **retiré uniquement pour le rôle `agent`** et
remplacé par un nouvel onglet **💬 Messages**.

- Les rôles admin/analyste/super_admin conservent l'onglet Partenaires (ils
  en ont besoin pour gérer les institutions), et gagnent eux aussi un onglet
  Messages pour pouvoir répondre aux agents et fournisseurs.
- Nouvelle table `messagerie` (`database.py`) + fonctions
  `envoyer_message_agent`, `get_conversation_messagerie`,
  `marquer_conversation_lue`, `count_messages_non_lus`.
- Nouveau widget réutilisable `MessagerieWidget` (`main.py`) : liste de
  contacts à gauche, fil de conversation + zone de saisie à droite.
- Contacts proposés à un **agent** : ses fournisseurs de type "agents
  commerciaux" (filtrés sur son opérateur Orange/MTN quand c'est précisé) +
  "Administrateur du système" (message reçu par n'importe quel admin).
- Contacts proposés à un **fournisseur d'agents commerciaux** : les agents
  (filtrés sur le réseau qu'il fournit) + l'administrateur.
- Contacts proposés à l'**administrateur** : tous les agents et tous les
  fournisseurs d'agents commerciaux ; ouvrir le fil d'un agent affiche aussi
  bien les messages qui lui sont adressés directement que ceux qu'il a
  envoyés au rôle admin en général.

## 2. Fournisseur : deux profils au lieu d'un

L'inscription "Fournisseur / Partenaire" ne couvrait qu'un seul profil
(institution finançant des commerçants). Elle propose maintenant un choix
explicite :

- **Fournisseur d'agents commerciaux** — fournit le crédit électronique
  (Mobile Money) que les agents commerciaux revendent à leurs clients.
  Un sélecteur "Réseau fourni" (Orange / MTN / Les deux) apparaît pour ce
  profil. Après connexion, ce fournisseur arrive sur une nouvelle interface
  dédiée, `FournisseurAgentsWindow` :
  - Onglet **💰 Financement** : reprend le moteur déjà existant
    (`financement_agents.py`) pour donner, agent par agent, le montant
    recommandé pour le prochain cycle de réapprovisionnement (filtré sur son
    réseau si précisé).
  - Onglet **💬 Messages** : conversation avec les agents et l'administrateur.
- **Fournisseur de commerçants** (comportement historique, inchangé) —
  institution (banque, IMF, coopérative) qui finance des commerçants
  (vendeurs d'articles autres que le crédit Mobile Money — vêtements,
  etc. — ce ne sont pas des agents commerciaux) souhaitant étendre leurs
  ventes. Continue d'utiliser `PartenaireWindow` tel quel.

### Base de données

- `partenaires` : nouvelles colonnes `type_fournisseur`
  (`'agents'` | `'commercants'`, défaut `'commercants'` pour compatibilité
  avec les comptes déjà existants) et `operateur_fournis` (réseau fourni,
  uniquement pour le type `'agents'`).
- `register_partenaire()` accepte ces deux nouveaux paramètres.
- Le routage de connexion (`_on_login_success`) redirige un compte
  `role='partenaire'` vers `FournisseurAgentsWindow` si
  `type_fournisseur='agents'`, sinon vers `PartenaireWindow` (comportement
  antérieur, y compris pour tous les comptes fournisseurs déjà créés avant
  cette mise à jour).

### Tests effectués

- Compilation de tous les fichiers modifiés.
- Inscription d'un fournisseur "agents" (Orange) et d'un fournisseur
  "commerçants" via la base et via le formulaire UI.
- Vérification que le routage de connexion instancie la bonne fenêtre selon
  le type de fournisseur.
- Échanges de messages agent → fournisseur, fournisseur → agent,
  agent → administrateur, administrateur → agent, avec vérification des
  compteurs de non-lus et de la visibilité correcte des messages adressés
  au rôle admin dans le fil ouvert par un administrateur.
- Vérification que l'agent (Orange) ne voit dans ses contacts que les
  fournisseurs approvisionnant son réseau (un fournisseur MTN-only
  n'apparaît pas).
- Vérification que l'onglet Partenaires reste fonctionnel côté admin et
  disparaît bien côté agent, et que `PartenaireWindow` (fournisseur
  commerçants) n'est pas affecté par ces changements.
