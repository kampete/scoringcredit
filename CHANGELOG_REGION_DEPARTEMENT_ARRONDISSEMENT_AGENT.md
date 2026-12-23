# Ajout : sélection Région → Département → Arrondissement (fiche agent)

## Contexte
La fiche d'inscription **Agent commercial** (`main.py`, `RegisterWindow._build_agent_page`)
proposait déjà un choix de **département** (58 départements), mais sans lien
avec une région, et sans niveau **arrondissement**.

## Ce qui a changé

1. **`config.py`**
   - `REGIONS_CAMEROUN` : liste des 10 régions du Cameroun.
   - `ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT` : dictionnaire département →
     liste d'arrondissements (meilleur effort, cf. note ci-dessous).

2. **`stock_database.py`**
   - Deux nouvelles colonnes additives sur `agents_stock` : `region` et
     `arrondissement` (migration idempotente, n'écrase aucune donnée
     existante).
   - `creer_ou_maj_agent_stock(...)` accepte désormais `region=` et
     `arrondissement=` (même logique de non-écrasement que `departement=`
     déjà en place).

3. **`main.py` — fiche d'inscription Agent commercial**
   - Trois sélecteurs en cascade, dans cet ordre : **Région** → **Département**
     → **Arrondissement**.
   - Tant qu'aucune région n'est choisie, le département est vide/désactivé
     ("— Choisir d'abord une région —").
   - Une fois la région choisie, le département ne propose **que** les
     départements de cette région (fini le "Diamaré" alors que l'agent a
     choisi "Adamaoua" : le choix est maintenant cohérent).
   - Une fois le département choisi, l'arrondissement ne propose **que**
     les arrondissements de ce département.
   - Le champ Arrondissement reste **éditable** : si l'arrondissement exact
     de l'agent n'apparaît pas dans la liste, il peut être saisi librement
     plutôt que de forcer un choix incorrect.
   - À la création du compte, `region` et `arrondissement` sont transmis à
     `sdb.creer_ou_maj_agent_stock(...)` et persistés comme `departement`
     l'était déjà.

## ⚠️ Limite connue : liste des arrondissements
Le Cameroun compte officiellement **360 arrondissements**. La liste fournie
dans `ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT` a été compilée à titre
indicatif (meilleur effort, à partir de sources publiques générales) et
couvre actuellement **326 arrondissements sur 360**, répartis sur les 58
départements (aucun département n'est laissé sans propositions). Elle n'a
pas de valeur officielle garantie à 100% et mériterait une vérification /
mise à jour par une source administrative de référence (ex. Ministère de
l'Administration Territoriale) avant un usage en production à grande
échelle. C'est pourquoi le champ Arrondissement a été laissé éditable :
cela ne bloque jamais l'inscription d'un agent si son arrondissement exact
manque ou diffère légèrement de la liste.

## Portée de la modification (mise à jour)
La cascade a été étendue aux autres écrans qui exposaient un sélecteur de
département à plat :

- **Inscription Fournisseur** (`main.py`, `RegisterWindow._build_partenaire_page`)
  — un sélecteur **Région** a été ajouté juste avant **Département** ; une
  fois la région choisie, seuls ses départements apparaissent. Seul le
  département reste persisté (c'est le niveau utilisé pour rattacher les
  agents à leur fournisseur), la région n'est qu'une aide de sélection.
- **Ajout d'un fournisseur par l'admin** (`main.py`, `PartenaireFormDialog`)
  — même principe : **Région** → **Département**.
- **Nouveau cycle de stock d'un agent, côté admin** (`ui_stock.py`,
  `NouveauCycleDialog`) — cascade complète **Région → Département →
  Arrondissement**, identique à la fiche d'inscription agent, avec le même
  champ Arrondissement éditable. `region` et `arrondissement` sont
  désormais transmis à `sdb.creer_ou_maj_agent_stock(...)`.

Ces trois écrans réutilisent `REGIONS_CAMEROUN` et
`ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT` définis dans `config.py`, donc
toute correction/complément apporté à ces listes s'applique partout à la
fois.
