# =============================================================================
# CréditScore AI Cameroun - Import/Export CSV du Stock Agents (MVP)
# =============================================================================
"""
Tant que l'intégration API avec Orange/MTN n'est pas négociée, le stock de
chaque agent est déclaré manuellement : soit ligne par ligne dans l'appli,
soit par import CSV en masse (pratique pour un superviseur qui centralise
les déclarations de plusieurs agents en une fois, ex. en fin de journée).

Format CSV attendu (en-têtes obligatoires) :
    username;operateur;type_mouvement;montant;date_mouvement;reference;notes;numero_client_fictif

    - username        : identifiant de l'agent (doit exister dans `users`, role='agent')
    - operateur       : "MTN Mobile Money" ou "Orange Money"
    - type_mouvement  : vente | reapprovisionnement | ajustement
    - montant         : nombre positif, en FCFA
    - date_mouvement  : format ISO "YYYY-MM-DDTHH:MM:SS" ou "YYYY-MM-DD"
    - reference       : optionnel, ex. référence de la transaction opérateur
    - notes           : optionnel
    - numero_client_fictif : optionnel, uniquement pour type_mouvement=vente.
      Si absent, un numéro de client plausible est généré automatiquement
      (cf. agents_commerciaux.py) — c'est la donnée qui remplace, pour ce
      projet, la notion de "client" du module de scoring de prêts individuels.

Le séparateur ';' est utilisé plutôt que ',' car c'est celui produit par
Excel en paramétrage régional français/Cameroun.

En plus du CSV, les fichiers Excel réels du terrain (.xlsx / .xls) sont
acceptés directement — mêmes en-têtes de colonnes, sur la première feuille
du classeur (voir `_lire_lignes_fichier` ci-dessous).
"""
import csv
import io
import logging
from datetime import datetime, timedelta
from pathlib import Path

from database import get_connection
import stock_database as sdb
import agents_commerciaux as ac

logger = logging.getLogger(__name__)

COLONNES_ATTENDUES = ["username", "operateur", "type_mouvement", "montant",
                       "date_mouvement", "reference", "notes", "numero_client_fictif"]
TYPES_MOUVEMENT_VALIDES = {"vente", "reapprovisionnement", "ajustement"}

# Colonnes du fichier "demande non servie" (voir importer_csv_demande_non_servie
# ci-dessous pour le détail du rôle de cette donnée). username, operateur, date,
# montant_demande et montant_servi sont obligatoires ; zone, numero_client_fictif,
# montant_non_servi et statut sont facultatifs mais recommandés.
COLONNES_DEMANDE_NON_SERVIE = ["username", "operateur", "zone", "date",
                                "numero_client_fictif", "montant_demande",
                                "montant_servi", "montant_non_servi", "statut"]

EXTENSIONS_EXCEL = {".xlsx", ".xlsm", ".xls"}


def _lire_lignes_fichier(chemin) -> list[dict]:
    """Lit un fichier CSV (';' ou ',') ou Excel (.xlsx/.xlsm/.xls) et retourne
    une liste de dicts {en-tête: valeur}, tous les en-têtes et valeurs étant
    convertis en chaînes de caractères (comme le ferait csv.DictReader),
    afin que le reste du code d'import n'ait pas à distinguer les deux
    formats. La première ligne non vide est toujours traitée comme l'en-tête.
    """
    chemin = Path(chemin)
    suffixe = chemin.suffix.lower()

    if suffixe in EXTENSIONS_EXCEL:
        try:
            from openpyxl import load_workbook
        except ImportError as e:
            raise ValueError(
                "La lecture des fichiers Excel (.xlsx/.xls) nécessite le "
                "paquet 'openpyxl' (pip install openpyxl)."
            ) from e

        wb = load_workbook(filename=str(chemin), read_only=True, data_only=True)
        feuille = wb.worksheets[0]
        lignes_brutes = feuille.iter_rows(values_only=True)
        try:
            entetes = next(lignes_brutes)
        except StopIteration:
            wb.close()
            return []
        entetes = [str(h).strip() if h is not None else "" for h in entetes]

        resultats = []
        for ligne in lignes_brutes:
            if ligne is None or all(v is None or str(v).strip() == "" for v in ligne):
                continue
            d = {}
            for i, entete in enumerate(entetes):
                if not entete:
                    continue
                valeur = ligne[i] if i < len(ligne) else None
                if isinstance(valeur, datetime):
                    d[entete] = valeur.strftime("%Y-%m-%dT%H:%M:%S")
                elif isinstance(valeur, float) and valeur.is_integer():
                    d[entete] = str(int(valeur))
                elif valeur is None:
                    d[entete] = ""
                else:
                    d[entete] = str(valeur).strip()
            resultats.append(d)
        wb.close()
        return resultats

    # CSV : on détecte le séparateur (';' — Excel FR/CM — ou ',')
    with open(chemin, newline="", encoding="utf-8-sig") as f:
        premiere_ligne = f.readline()
        f.seek(0)
        delimiteur = ";" if premiere_ligne.count(";") >= premiere_ligne.count(",") else ","
        reader = csv.DictReader(f, delimiter=delimiteur)
        return [dict(ligne) for ligne in reader]


def generer_template_csv(chemin: Path) -> Path:
    """Génère un fichier CSV vide avec les bons en-têtes, à distribuer aux
    superviseurs/agents pour qu'ils le remplissent."""
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(COLONNES_ATTENDUES)
        writer.writerow(["jean.agent", "MTN Mobile Money", "vente", "15000",
                          datetime.now().strftime("%Y-%m-%d"), "", "exemple - à supprimer", ""])
    return chemin


def generer_template_demande_non_servie_csv(chemin: Path) -> Path:
    """Génère un fichier CSV vide avec les bons en-têtes pour le journal des
    demandes clients (servies / partiellement servies / non servies faute de
    stock), à distribuer aux superviseurs/agents pour qu'ils le remplissent.
    Voir importer_csv_demande_non_servie() pour le détail du rôle de cette
    donnée dans le modèle de prévision/financement."""
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(COLONNES_DEMANDE_NON_SERVIE)
        writer.writerow(["jean.agent", "MTN Mobile Money", "Zone Nord",
                          datetime.now().strftime("%Y-%m-%d"), "",
                          "20000", "15000", "5000", "partiellement_servie — exemple, à supprimer"])
    return chemin


def _get_user_id_par_username(username: str) -> int | None:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id FROM users WHERE username=? AND role='agent'", (username,))
        row = c.fetchone()
        return row["id"] if row else None
    finally:
        conn.close()


def _get_agent_stock_id(user_id: int, operateur: str) -> int | None:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id FROM agents_stock WHERE user_id=? AND operateur=?", (user_id, operateur))
        row = c.fetchone()
        return row["id"] if row else None
    finally:
        conn.close()


def _get_ou_creer_agent_stock_id(user_id: int, operateur: str) -> int:
    """Retourne l'id du cycle de stock actif pour (user_id, operateur), et le
    crée automatiquement avec des valeurs par défaut si l'agent n'a encore
    aucun cycle pour cet opérateur — au lieu de faire échouer l'import.

    Ce cas se produit typiquement quand le compte agent a été créé (via
    agents_a_creer.csv ou manuellement) mais que le cycle de stock initial
    n'a jamais été démarré pour cet opérateur avant l'import des mouvements.
    Le cycle créé ici a un stock_initial=0 : les mouvements de type
    'reapprovisionnement' du fichier importé viendront l'alimenter dans
    l'ordre chronologique, donc aucune vente n'est perdue ; seul le calcul
    du % de stock restant peut être temporairement faussé jusqu'au premier
    réapprovisionnement du fichier.
    """
    agent_stock_id = _get_agent_stock_id(user_id, operateur)
    if agent_stock_id:
        return agent_stock_id

    logger.warning(
        f"Aucun cycle de stock pour user_id={user_id} / '{operateur}' — "
        f"création automatique d'un cycle par défaut (stock_initial=0)."
    )
    return sdb.creer_ou_maj_agent_stock(
        user_id=user_id, operateur=operateur,
        ville="Non renseignée", quartier="",
        stock_initial=0, cycle_jours=7,
    )


def _parser_date(valeur: str) -> str:
    valeur = valeur.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(valeur, fmt).isoformat()
        except ValueError:
            continue
    raise ValueError(f"Date invalide : '{valeur}' (attendu YYYY-MM-DD ou YYYY-MM-DDTHH:MM:SS)")


def lire_apercu_fichier(chemin) -> list[dict]:
    """Version publique de `_lire_lignes_fichier`, destinée à un simple
    aperçu du contenu d'un fichier (toutes ses colonnes, telles quelles)
    sans rien importer ni valider — utilisée pour montrer à l'utilisateur
    ce qu'il vient d'importer."""
    return _lire_lignes_fichier(chemin)


def identifier_agents_fichier(chemin: Path) -> list[tuple[str, str]]:
    """Lit un fichier de mouvements (CSV ';'/',' ou Excel) SANS rien importer,
    et retourne la liste des paires (username, operateur) uniques présentes
    dedans, dans leur ordre d'apparition. Utile pour savoir, après import,
    pour quel(s) agent(s) une prédiction doit être recalculée — typiquement
    un seul agent quand le fichier est l'historique individuel de cet agent."""
    lignes = _lire_lignes_fichier(chemin)
    vus = set()
    resultat = []
    for ligne in lignes:
        username = (ligne.get("username") or "").strip()
        operateur = (ligne.get("operateur") or "").strip()
        if not username or not operateur:
            continue
        cle = (username, operateur)
        if cle not in vus:
            vus.add(cle)
            resultat.append(cle)
    return resultat


def importer_csv_stock(chemin: Path, importateur_user_id: int = None) -> dict:
    """
    Importe un fichier de mouvements de stock — CSV (';' ou ',') ou Excel
    (.xlsx/.xlsm/.xls, mêmes en-têtes, première feuille). Ne bloque pas sur
    la première erreur : traite toutes les lignes valides et retourne un
    rapport détaillé des lignes en erreur, pour correction/renvoi.

    Retour :
        {
            "lignes_traitees": int,
            "lignes_importees": int,
            "erreurs": [{"ligne": int, "erreur": str, "contenu": dict}, ...],
        }
    """
    erreurs = []
    importees = 0
    traitees = 0

    lignes = _lire_lignes_fichier(chemin)
    colonnes_presentes = set(lignes[0].keys()) if lignes else set()
    colonnes_manquantes = set(COLONNES_ATTENDUES[:5]) - colonnes_presentes
    if colonnes_manquantes:
        raise ValueError(f"Colonnes manquantes dans le fichier : {colonnes_manquantes}")

    for i, ligne in enumerate(lignes, start=2):  # ligne 1 = en-têtes
        traitees += 1
        try:
            username = (ligne.get("username") or "").strip()
            operateur = (ligne.get("operateur") or "").strip()
            type_mvt = (ligne.get("type_mouvement") or "").strip().lower()
            montant_str = (ligne.get("montant") or "").strip()

            if not username or not operateur or not type_mvt or not montant_str:
                raise ValueError("Champ obligatoire manquant")
            if type_mvt not in TYPES_MOUVEMENT_VALIDES:
                raise ValueError(f"type_mouvement invalide : '{type_mvt}'")

            montant = float(montant_str.replace(",", "."))
            if montant <= 0:
                raise ValueError("Le montant doit être positif")

            date_mvt = _parser_date(ligne.get("date_mouvement") or "")

            user_id = _get_user_id_par_username(username)
            if not user_id:
                raise ValueError(f"Agent inconnu : '{username}' (vérifier le username exact)")

            agent_stock_id = _get_ou_creer_agent_stock_id(user_id, operateur)

            if type_mvt == "vente":
                numero_client = (ligne.get("numero_client_fictif") or "").strip() or None
                ac.enregistrer_vente_agent(agent_stock_id, montant, date_vente=date_mvt,
                                            source="import_csv",
                                            numero_client_fictif=numero_client,
                                            reference=(ligne.get("reference") or None))
            else:
                stock_actuel = sdb.get_agent_stock(agent_stock_id)["stock_actuel"]
                nouveau_stock = stock_actuel + montant
                conn = get_connection()
                try:
                    conn.execute("UPDATE agents_stock SET stock_actuel=? WHERE id=?",
                                 (nouveau_stock, agent_stock_id))
                    conn.commit()
                finally:
                    conn.close()
                sdb.enregistrer_mouvement(agent_stock_id, type_mvt, montant, nouveau_stock,
                                           source="import_csv",
                                           reference=(ligne.get("reference") or None),
                                           notes=(ligne.get("notes") or None),
                                           date_mouvement=date_mvt)
            importees += 1
        except Exception as e:
            erreurs.append({"ligne": i, "erreur": str(e), "contenu": dict(ligne)})

    logger.info(f"Import stock : {importees}/{traitees} lignes importées, {len(erreurs)} erreur(s).")
    return {"lignes_traitees": traitees, "lignes_importees": importees, "erreurs": erreurs}


def importer_csv_hebdomadaire(chemin: Path, importateur_user_id: int = None) -> dict:
    """
    Importe un historique hebdomadaire "agrégé" — format plus simple à
    remplir à la main qu'importer_csv_stock : UNE ligne = UN agent pour
    UNE semaine, avec le montant d'approvisionnement reçu ET le montant
    total des ventes réalisées cette semaine-là dans deux colonnes
    séparées (au lieu de deux lignes de mouvement distinctes) :

        username;operateur;semaine_debut;montant_approvisionnement;
        montant_ventes_realisees;zone;notes

    - semaine_debut : date du lundi de la semaine (ou toute date de
      référence cohérente d'une semaine à l'autre), format AAAA-MM-JJ.
    - montant_approvisionnement, montant_ventes_realisees : nombres
      positifs ou nuls (0 accepté : ex. semaine sans réappro, ou agent
      n'ayant rien vendu). zone/notes facultatifs.

    Chaque ligne valide crée, en base, exactement les deux mouvements
    équivalents (reapprovisionnement au début de semaine, vente à la fin)
    qu'importer_csv_stock aurait créés à partir de deux lignes séparées —
    même table stock_mouvements, donc utilisable indifféremment pour
    l'entraînement (demand_forecast.train_forecast_model) ou la prédiction
    individuelle. Ne bloque pas sur la première erreur, même logique
    qu'importer_csv_stock.
    """
    erreurs = []
    importees = 0
    traitees = 0

    lignes = _lire_lignes_fichier(chemin)
    colonnes_requises = {"username", "operateur", "semaine_debut",
                          "montant_approvisionnement", "montant_ventes_realisees"}
    colonnes_presentes = set(lignes[0].keys()) if lignes else set()
    colonnes_manquantes = colonnes_requises - colonnes_presentes
    if colonnes_manquantes:
        raise ValueError(f"Colonnes manquantes dans le fichier : {colonnes_manquantes}")

    for i, ligne in enumerate(lignes, start=2):  # ligne 1 = en-têtes
        traitees += 1
        try:
            username = (ligne.get("username") or "").strip()
            operateur = (ligne.get("operateur") or "").strip()
            approv_str = (ligne.get("montant_approvisionnement") or "").strip()
            ventes_str = (ligne.get("montant_ventes_realisees") or "").strip()

            if not username or not operateur or approv_str == "" or ventes_str == "":
                raise ValueError("Champ obligatoire manquant")

            montant_approv = float(approv_str.replace(",", "."))
            montant_ventes = float(ventes_str.replace(",", "."))
            if montant_approv < 0 or montant_ventes < 0:
                raise ValueError("Les montants ne peuvent pas être négatifs")

            date_semaine = _parser_date(ligne.get("semaine_debut") or "")
            date_semaine_dt = datetime.fromisoformat(date_semaine)
            date_reappro = date_semaine
            date_vente = (date_semaine_dt + timedelta(days=6)).isoformat()

            user_id = _get_user_id_par_username(username)
            if not user_id:
                raise ValueError(f"Agent inconnu : '{username}' (vérifier le username exact)")
            agent_stock_id = _get_ou_creer_agent_stock_id(user_id, operateur)

            notes = (ligne.get("notes") or "").strip()
            zone = (ligne.get("zone") or "").strip()
            suffixe_notes = f" - {zone}" if zone else ""

            if montant_approv > 0:
                stock_actuel = sdb.get_agent_stock(agent_stock_id)["stock_actuel"]
                nouveau_stock = stock_actuel + montant_approv
                conn = get_connection()
                try:
                    conn.execute("UPDATE agents_stock SET stock_actuel=? WHERE id=?",
                                 (nouveau_stock, agent_stock_id))
                    conn.commit()
                finally:
                    conn.close()
                sdb.enregistrer_mouvement(agent_stock_id, "reapprovisionnement", montant_approv,
                                           nouveau_stock, source="import_csv_hebdo",
                                           reference=None,
                                           notes=(notes or f"Approvisionnement hebdo{suffixe_notes}"),
                                           date_mouvement=date_reappro)

            if montant_ventes > 0:
                ac.enregistrer_vente_agent(agent_stock_id, montant_ventes, date_vente=date_vente,
                                            source="import_csv_hebdo",
                                            numero_client_fictif=None,
                                            reference=(notes or f"Cumul ventes hebdo{suffixe_notes}"))

            importees += 1
        except Exception as e:
            erreurs.append({"ligne": i, "erreur": str(e), "contenu": dict(ligne)})

    logger.info(f"Import hebdomadaire : {importees}/{traitees} lignes importées, {len(erreurs)} erreur(s).")
    return {"lignes_traitees": traitees, "lignes_importees": importees, "erreurs": erreurs}


def generer_template_csv_hebdomadaire(chemin: Path) -> Path:
    """Génère un fichier CSV vide avec les bons en-têtes pour le format
    hebdomadaire agrégé (importer_csv_hebdomadaire), avec une ligne
    d'exemple sur 2 semaines pour montrer le principe."""
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["username", "operateur", "semaine_debut",
                          "montant_approvisionnement", "montant_ventes_realisees",
                          "zone", "notes"])
        aujourdhui = datetime.now()
        writer.writerow(["jean.agent", "MTN Mobile Money", aujourdhui.strftime("%Y-%m-%d"),
                          "150000", "138000", "Zone Nord", "exemple - à supprimer"])
        writer.writerow(["jean.agent", "MTN Mobile Money", (aujourdhui + timedelta(days=7)).strftime("%Y-%m-%d"),
                          "160000", "0", "Zone Nord", "exemple : rien vendu cette semaine - à supprimer"])
    return chemin


def importer_csv_stock_auto(chemin: Path, importateur_user_id: int = None) -> dict:
    """Détecte automatiquement, d'après les en-têtes du fichier, s'il s'agit
    du format détaillé (une ligne = un mouvement, colonne 'type_mouvement')
    ou du format hebdomadaire agrégé (une ligne = un agent + une semaine,
    colonnes 'montant_approvisionnement' + 'montant_ventes_realisees'), et
    appelle l'import correspondant. Point d'entrée unique à utiliser dans
    l'interface pour que l'utilisateur n'ait pas à choisir manuellement."""
    lignes = _lire_lignes_fichier(chemin)
    colonnes = set(lignes[0].keys()) if lignes else set()
    if {"montant_approvisionnement", "montant_ventes_realisees"} <= colonnes:
        return importer_csv_hebdomadaire(chemin, importateur_user_id=importateur_user_id)
    return importer_csv_stock(chemin, importateur_user_id=importateur_user_id)


def importer_csv_demande_non_servie(chemin: Path) -> dict:
    """
    Importe le journal des demandes clients servies / partiellement servies /
    non servies faute de stock (format producteur/terrain) :

        username;operateur;zone;date;numero_client_fictif;
        montant_demande;montant_servi;montant_non_servi;statut

    Cette donnée est distincte de stock_mouvements (qui ne trace que les
    ventes réellement effectuées) : elle seule permet de savoir combien un
    agent AURAIT vendu s'il avait eu assez de stock — le signal-clé du
    module de financement (financement_agents.py) pour ne pas reconduire
    indéfiniment le sous-financement d'un agent très demandé.
    Ne bloque pas sur la première erreur, même logique que importer_csv_stock.
    """
    erreurs = []
    importees = 0
    traitees = 0

    lignes = _lire_lignes_fichier(chemin)
    requis = {"username", "operateur", "date", "montant_demande", "montant_servi"}
    colonnes_presentes = set(lignes[0].keys()) if lignes else set()
    colonnes_manquantes = requis - colonnes_presentes
    if colonnes_manquantes:
        raise ValueError(f"Colonnes manquantes dans le fichier : {colonnes_manquantes}")

    for i, ligne in enumerate(lignes, start=2):
        traitees += 1
        try:
            username = (ligne.get("username") or "").strip()
            operateur = (ligne.get("operateur") or "").strip()
            if not username or not operateur:
                raise ValueError("Champ obligatoire manquant (username/operateur)")

            montant_demande = float((ligne.get("montant_demande") or "0").replace(",", "."))
            montant_servi = float((ligne.get("montant_servi") or "0").replace(",", "."))
            if montant_demande <= 0:
                raise ValueError("montant_demande doit être positif")
            montant_servi = max(0.0, min(montant_servi, montant_demande))

            date_demande = _parser_date(ligne.get("date") or "")

            user_id = _get_user_id_par_username(username)
            if not user_id:
                raise ValueError(f"Agent inconnu : '{username}'")
            agent_stock_id = _get_ou_creer_agent_stock_id(user_id, operateur)

            sdb.enregistrer_demande_non_servie(
                agent_stock_id, montant_demande, montant_servi,
                date_demande=date_demande,
                numero_client_fictif=(ligne.get("numero_client_fictif") or None),
                statut=(ligne.get("statut") or None),
                source="import_csv",
            )
            importees += 1
        except Exception as e:
            erreurs.append({"ligne": i, "erreur": str(e), "contenu": dict(ligne)})

    logger.info(f"Import demande non servie : {importees}/{traitees} lignes importées, "
                f"{len(erreurs)} erreur(s).")
    return {"lignes_traitees": traitees, "lignes_importees": importees, "erreurs": erreurs}


def exporter_situation_stock_csv(chemin: Path) -> Path:
    """Exporte un instantané de la situation de stock de tous les agents
    actifs — utile comme point de départ des discussions avec Orange/MTN
    (montrer, données à l'appui, l'ampleur du déséquilibre stock)."""
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["agent", "operateur", "ville", "quartier", "stock_actuel",
                          "stock_initial_cycle", "pct_restant", "date_prochain_reappro"])
        for a in agents:
            pct = round(100 * a["stock_actuel"] / a["stock_initial_cycle"], 1) if a["stock_initial_cycle"] else 0
            writer.writerow([a["full_name"], a["operateur"], a["ville"], a["quartier"],
                              a["stock_actuel"], a["stock_initial_cycle"], pct,
                              a["date_prochain_reappro"]])
    return chemin
