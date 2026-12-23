# Sélecteur de langue (Français/Anglais) — Modules Agent & Commerçant

## Contexte

L'application disposait déjà d'un système de traduction complet
(`TRANSLATIONS`, `t()`, `retranslate_ui()` sur la quasi-totalité des pages)
et d'un sélecteur de langue fonctionnel dans l'onglet **Paramètres ⚙️** de
l'espace Admin/Agent (`SettingsPage`). Ce changement de langue s'y
propageait déjà correctement à toutes les pages de l'espace Agent
(Tableau de bord, Agents Commerciaux, Stock, Messages).

En revanche, l'espace **Commerçant** (`CommercantWindow`) n'avait *aucun*
moyen, dans son propre menu, de changer la langue — alors que le mécanisme
de rafraîchissement des textes (`_refresh_language`, `retranslate_ui`)
existait déjà pour toutes ses pages (Transactions, Score, Financement,
Messages, Rapport) puisqu'il hérite de `ClientUserWindow`.

## Ce qui a changé

- Nouvelle fonction centrale `apply_language_globally(lang)` : point
  d'entrée unique qui change la langue courante puis parcourt toutes les
  fenêtres ouvertes de l'application pour rafraîchir leurs textes. Utilisée
  aussi bien par l'onglet Paramètres que par les nouveaux sélecteurs.
- Nouveau sélecteur compact **🇫🇷 FR / 🇬🇧 EN** ajouté directement dans la
  barre latérale de l'espace **Commerçant** (`CommercantWindow`, via
  `ClientUserWindow`), qui n'avait jusque-là aucun moyen de changer de
  langue.
- Espace **Agent** : *pas* de nouveau sélecteur dans la barre latérale
  (redondant), puisque l'option existait déjà dans l'onglet
  Paramètres ⚙️ → Langue (juste à côté du choix de Thème) et fonctionnait
  déjà correctement. Elle est laissée telle quelle.
- Quand un commerçant choisit une langue dans sa propre barre latérale,
  **toute son interface** bascule immédiatement dans cette langue (menu,
  titres, tableaux, boutons, etc.).
- Le changement reste cohérent avec l'existant : basculer la langue depuis
  l'onglet Paramètres (espace Agent/Admin) continue de fonctionner, et si
  les deux espaces sont ouverts en même temps dans le même processus, un
  changement de langue déclenché dans l'un se répercute aussi sur l'autre.
- Correction annexe : le titre de la fenêtre Commerçant ("Espace
  Commerçant" / "Merchant Space") n'était fixé qu'à l'ouverture et ne se
  mettait pas à jour lors d'un changement de langue ; il est maintenant
  rafraîchi lui aussi.

## Tests effectués

- Lancement de l'application en mode offscreen (PyQt5), création d'un
  compte agent et d'un compte commerçant de test.
- Espace Agent : vérification que le clic sur FR/EN dans la barre latérale
  change bien les libellés du menu (Tableau de bord/Dashboard, Paramètres/
  Settings, etc.), et que les boutons restent cochés correctement.
- Espace Commerçant : vérification que le clic sur FR/EN change bien les
  libellés du menu (Mes Transactions/My Transactions, Financement Stock/
  Stock Financing, etc.) et le titre de la fenêtre.
- Test de propagation croisée : avec une fenêtre Agent et une fenêtre
  Commerçant ouvertes en même temps dans le même processus, un changement
  de langue déclenché depuis l'une se répercute bien sur l'autre (menus et
  état des boutons FR/EN synchronisés).
- Vérification que l'onglet Paramètres (⚙️) continue de fonctionner à
  l'identique et reste synchronisé avec le nouveau sélecteur de barre
  latérale.
- Compilation du fichier (`py_compile`) sans erreur.
