# =============================================================================
# CréditScore AI Cameroun - Gestion du Stock de Crédit des Agents (MVP)
# =============================================================================
"""
Module additionnel à database.py : ne modifie aucune table existante, ajoute
trois nouvelles tables pour suivre le stock de crédit électronique (float)
des agents commerciaux revendeurs Orange/MTN.

MVP : le stock est déclaré manuellement par l'agent ou importé en CSV
(cf. csv_stock_import.py). Aucune dépendance à une API opérateur pour
l'instant — c'est justement ce que ce MVP doit permettre de valider avant
de négocier l'intégration technique avec Orange/MTN.

À appeler une fois au démarrage de l'application, juste après
database.init_database() :

    import database as db
    import stock_database as sdb
    db.init_database()
    sdb.init_stock_tables()
"""
import logging
import sqlite3
from datetime import datetime, timedelta

from database import get_connection, log_audit

logger = logging.getLogger(__name__)


# ─── Initialisation des tables ───────────────────────────────────────────────

def _ajouter_colonne_si_absente(conn, table: str, colonne: str, definition: str):
    """Migration additive idempotente : ajoute une colonne si elle n'existe pas
    déjà, sans jamais toucher aux données existantes."""
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {colonne} {definition}")
        conn.commit()
        logger.info(f"Migration : colonne '{colonne}' ajoutée à '{table}'.")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def init_stock_tables():
    conn = get_connection()
    try:
        c = conn.cursor()

        # Un agent (users.role='agent') peut gérer un stock par opérateur.
        # Chaque agent revendeur de crédit a un numéro commercial (celui
        # qu'il communique à ses clients / à l'opérateur) et est rattaché à
        # UN SEUL opérateur par ligne : c'est ce champ 'operateur' qui scinde
        # naturellement les agents en deux groupes distincts, Orange et MTN.
        c.execute("""
            CREATE TABLE IF NOT EXISTS agents_stock (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                operateur TEXT NOT NULL,
                numero_commercial TEXT,
                ville TEXT,
                quartier TEXT,
                stock_actuel REAL NOT NULL DEFAULT 0,
                stock_initial_cycle REAL NOT NULL DEFAULT 0,
                date_debut_cycle TEXT NOT NULL,
                date_prochain_reappro TEXT NOT NULL,
                seuil_alerte_pct REAL DEFAULT 0.20,
                is_active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, operateur),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)
        # Migration additive pour les bases déjà créées avant cette version.
        _ajouter_colonne_si_absente(conn, "agents_stock", "numero_commercial", "TEXT")
        # Objectif de vente hebdomadaire de l'agent. Si non défini, l'espace
        # agent utilise par défaut le montant initial d'approvisionnement du
        # cycle en cours (objectif = écouler tout ce qui a été reçu).
        _ajouter_colonne_si_absente(conn, "agents_stock", "objectif_hebdomadaire", "REAL")
        # Département de rattachement de l'agent (l'un des 58 départements
        # du Cameroun). Permet à un fournisseur d'agents commerciaux, lui
        # même rattaché à un département, de ne voir/contacter que les
        # agents de son département.
        _ajouter_colonne_si_absente(conn, "agents_stock", "departement", "TEXT")
        # Région (l'une des 10 régions du Cameroun) et arrondissement,
        # complètent le découpage administratif de l'agent aux côtés de
        # 'departement' ci-dessus : région → département → arrondissement.
        _ajouter_colonne_si_absente(conn, "agents_stock", "region", "TEXT")
        _ajouter_colonne_si_absente(conn, "agents_stock", "arrondissement", "TEXT")

        # Historique de chaque mouvement de stock (source de vérité pour la
        # prévision de demande : c'est la série temporelle par agent, à la
        # granularité du jour, agrégeable ensuite par semaine ou par mois).
        # Pour les mouvements de type 'vente', numero_client_fictif identifie
        # le client (généré, cf. agents_commerciaux.py) à qui l'agent a
        # revendu ce crédit — remplace la notion de "client" du module de
        # scoring de prêts individuels par la clientèle réelle de l'agent.
        c.execute("""
            CREATE TABLE IF NOT EXISTS stock_mouvements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_stock_id INTEGER NOT NULL,
                type_mouvement TEXT NOT NULL,
                montant REAL NOT NULL,
                stock_apres REAL NOT NULL,
                numero_client_fictif TEXT,
                source TEXT DEFAULT 'manuel',
                reference TEXT,
                notes TEXT,
                date_mouvement TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(agent_stock_id) REFERENCES agents_stock(id)
            )
        """)
        _ajouter_colonne_si_absente(conn, "stock_mouvements", "numero_client_fictif", "TEXT")
        # type_mouvement attendu : 'vente', 'reapprovisionnement',
        #   'transfert_entrant', 'transfert_sortant', 'ajustement'

        # Propositions et exécutions de redistribution entre agents.
        c.execute("""
            CREATE TABLE IF NOT EXISTS redistributions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_source_id INTEGER NOT NULL,
                agent_destination_id INTEGER NOT NULL,
                montant_propose REAL NOT NULL,
                montant_valide REAL,
                score_priorite REAL,
                motif TEXT,
                statut TEXT DEFAULT 'proposee',
                proposee_le TEXT DEFAULT CURRENT_TIMESTAMP,
                validee_par INTEGER,
                executee_le TEXT,
                FOREIGN KEY(agent_source_id) REFERENCES agents_stock(id),
                FOREIGN KEY(agent_destination_id) REFERENCES agents_stock(id),
                FOREIGN KEY(validee_par) REFERENCES users(id)
            )
        """)
        # statut attendu : 'proposee', 'acceptee', 'refusee', 'executee'

        # Demande NON servie ou partiellement servie : quand un client se
        # présente chez l'agent mais que le stock est insuffisant pour le
        # servir intégralement (ou pas du tout). C'est une donnée capitale
        # pour le financement : stock_mouvements (les ventes) est une donnée
        # "censurée" par le stock disponible — un agent en rupture vend
        # moins que sa vraie demande, pas parce que ses clients ont
        # disparu. Sans cette table, un modèle entraîné uniquement sur les
        # ventes sous-estime structurellement les agents les plus en
        # tension (cf. financement_agents.py).
        c.execute("""
            CREATE TABLE IF NOT EXISTS demandes_non_servies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_stock_id INTEGER NOT NULL,
                numero_client_fictif TEXT,
                montant_demande REAL NOT NULL,
                montant_servi REAL NOT NULL DEFAULT 0,
                montant_non_servi REAL NOT NULL DEFAULT 0,
                statut TEXT DEFAULT 'Non',
                date_demande TEXT NOT NULL,
                source TEXT DEFAULT 'manuel',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(agent_stock_id) REFERENCES agents_stock(id)
            )
        """)
        # statut attendu : 'Servie', 'Partielle', 'Non'

        c.execute("CREATE INDEX IF NOT EXISTS idx_mvt_agent_date ON stock_mouvements(agent_stock_id, date_mouvement)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_redist_statut ON redistributions(statut)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_dns_agent_date ON demandes_non_servies(agent_stock_id, date_demande)")

        conn.commit()
        logger.info("Tables de gestion du stock agents initialisées "
                     "(agents_stock, stock_mouvements, redistributions, demandes_non_servies).")
    finally:
        conn.close()


# ─── CRUD agents_stock ────────────────────────────────────────────────────────

def creer_ou_maj_agent_stock(user_id: int, operateur: str, ville: str, quartier: str,
                              stock_initial: float, cycle_jours: int = 7,
                              seuil_alerte_pct: float = 0.20,
                              numero_commercial: str = None,
                              departement: str = None,
                              region: str = None,
                              arrondissement: str = None) -> int:
    """Crée le suivi de stock d'un agent pour un opérateur, ou démarre un
    nouveau cycle si l'agent existe déjà (nouveau réapprovisionnement).
    numero_commercial : numéro que l'agent communique à ses clients pour la
    revente de crédit (n'écrase pas une valeur déjà enregistrée si non fourni).
    departement : département de rattachement de l'agent (l'un des 58
    départements du Cameroun), n'écrase pas non plus une valeur déjà
    enregistrée si non fourni.
    region : région de rattachement (l'une des 10 régions du Cameroun),
    même logique de non-écrasement.
    arrondissement : arrondissement de rattachement (subdivision du
    département), même logique de non-écrasement."""
    now = datetime.now()
    date_prochain = (now + timedelta(days=cycle_jours)).isoformat()
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id, numero_commercial, departement, region, arrondissement "
                   "FROM agents_stock WHERE user_id=? AND operateur=?",
                   (user_id, operateur))
        row = c.fetchone()
        if row:
            agent_stock_id = row["id"]
            numero_final = numero_commercial or row["numero_commercial"]
            departement_final = departement or row["departement"]
            region_final = region or row["region"]
            arrondissement_final = arrondissement or row["arrondissement"]
            c.execute("""
                UPDATE agents_stock
                SET stock_actuel=?, stock_initial_cycle=?, date_debut_cycle=?,
                    date_prochain_reappro=?, ville=?, quartier=?, seuil_alerte_pct=?,
                    numero_commercial=?, departement=?, region=?, arrondissement=?, is_active=1
                WHERE id=?
            """, (stock_initial, stock_initial, now.isoformat(), date_prochain,
                  ville, quartier, seuil_alerte_pct, numero_final, departement_final,
                  region_final, arrondissement_final, agent_stock_id))
        else:
            c.execute("""
                INSERT INTO agents_stock
                (user_id, operateur, numero_commercial, ville, quartier, stock_actuel, stock_initial_cycle,
                 date_debut_cycle, date_prochain_reappro, seuil_alerte_pct, departement, region, arrondissement)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (user_id, operateur, numero_commercial, ville, quartier, stock_initial, stock_initial,
                  now.isoformat(), date_prochain, seuil_alerte_pct, departement, region, arrondissement))
            agent_stock_id = c.lastrowid
        conn.commit()
    finally:
        conn.close()

    enregistrer_mouvement(agent_stock_id, "reapprovisionnement", stock_initial,
                           stock_initial, source="manuel", date_mouvement=now.isoformat())
    return agent_stock_id


def definir_numero_commercial(agent_stock_id: int, numero_commercial: str):
    conn = get_connection()
    try:
        conn.execute("UPDATE agents_stock SET numero_commercial=? WHERE id=?",
                     (numero_commercial, agent_stock_id))
        conn.commit()
    finally:
        conn.close()


def get_agent_stock(agent_stock_id: int) -> dict | None:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM agents_stock WHERE id=?", (agent_stock_id,))
        row = c.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_agent_stock_by_user_id(user_id: int) -> dict | None:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM agents_stock WHERE user_id=?", (user_id,))
        row = c.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_tous_agent_stock_par_user(user_id: int) -> list:
    """Toutes les lignes de stock d'un agent (une par opérateur revendu —
    généralement une seule, mais un agent peut revendre plusieurs réseaux)."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM agents_stock WHERE user_id=? AND is_active=1 ORDER BY operateur", (user_id,))
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


def get_tous_agents_stock(actifs_seulement: bool = True) -> list:
    conn = get_connection()
    try:
        c = conn.cursor()
        q = """
            SELECT a.*, u.full_name, u.username
            FROM agents_stock a JOIN users u ON u.id = a.user_id
        """
        if actifs_seulement:
            q += " WHERE a.is_active=1"
        c.execute(q)
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


# ─── Mouvements de stock ──────────────────────────────────────────────────────

def enregistrer_mouvement(agent_stock_id: int, type_mouvement: str, montant: float,
                           stock_apres: float, source: str = "manuel",
                           reference: str = None, notes: str = None,
                           date_mouvement: str = None, numero_client_fictif: str = None) -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO stock_mouvements
            (agent_stock_id, type_mouvement, montant, stock_apres, numero_client_fictif,
             source, reference, notes, date_mouvement)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (agent_stock_id, type_mouvement, montant, stock_apres, numero_client_fictif,
              source, reference, notes, date_mouvement or datetime.now().isoformat()))
        conn.commit()
        return c.lastrowid
    finally:
        conn.close()


def enregistrer_vente(agent_stock_id: int, montant: float, date_vente: str = None,
                       source: str = "manuel", reference: str = None,
                       numero_client_fictif: str = None) -> dict:
    """Décrémente le stock d'un agent suite à une vente et journalise le mouvement.
    numero_client_fictif : numéro du client (généré côté agents_commerciaux.py)
    à qui l'agent a vendu ce crédit — optionnel pour rester compatible avec les
    imports CSV agrégés qui n'ont pas ce niveau de détail.
    Retourne l'état du stock après vente, avec une alerte si le seuil est franchi."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT stock_actuel, seuil_alerte_pct, stock_initial_cycle FROM agents_stock WHERE id=?",
                   (agent_stock_id,))
        row = c.fetchone()
        if not row:
            raise ValueError(f"agent_stock_id {agent_stock_id} introuvable")
        nouveau_stock = max(0.0, row["stock_actuel"] - montant)
        c.execute("UPDATE agents_stock SET stock_actuel=? WHERE id=?", (nouveau_stock, agent_stock_id))
        conn.commit()
    finally:
        conn.close()

    enregistrer_mouvement(agent_stock_id, "vente", montant, nouveau_stock,
                           source=source, reference=reference, date_mouvement=date_vente,
                           numero_client_fictif=numero_client_fictif)

    seuil_absolu = row["stock_initial_cycle"] * row["seuil_alerte_pct"]
    return {
        "agent_stock_id": agent_stock_id,
        "stock_apres": nouveau_stock,
        "numero_client_fictif": numero_client_fictif,
        "alerte_seuil_franchi": nouveau_stock <= seuil_absolu,
    }


def get_mouvements_agent(agent_stock_id: int, depuis_jours: int = None, avant_date=None) -> list:
    """`avant_date`, si fourni, restreint aux mouvements dont la date est
    inférieure ou égale à cette date (et `depuis_jours` est alors calculé par
    rapport à `avant_date`, pas à maintenant). Permet d'extraire les features
    "telles qu'elles étaient à la date T" pour l'entraînement historique du
    modèle de prévision, sans fuite de données futures (voir
    demand_forecast.extract_forecast_features)."""
    conn = get_connection()
    try:
        c = conn.cursor()
        reference = avant_date or datetime.now()
        clauses = ["agent_stock_id=?"]
        params = [agent_stock_id]
        if depuis_jours:
            seuil = (reference - timedelta(days=depuis_jours)).isoformat()
            clauses.append("date_mouvement>=?")
            params.append(seuil)
        if avant_date:
            clauses.append("date_mouvement<=?")
            params.append(avant_date.isoformat())
        c.execute(f"""
            SELECT * FROM stock_mouvements
            WHERE {' AND '.join(clauses)}
            ORDER BY date_mouvement ASC
        """, params)
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


def total_ventes_semaine_courante(agent_stock_id: int) -> float:
    """Somme des ventes de l'agent depuis le lundi 00:00 de la semaine en
    cours (semaine calendaire, indépendante de la date de début du cycle de
    stock) — c'est ce montant que l'espace agent affiche comme "vendu cette
    semaine"."""
    debut_semaine = datetime.now() - timedelta(days=datetime.now().weekday())
    debut_semaine = debut_semaine.replace(hour=0, minute=0, second=0, microsecond=0)
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT COALESCE(SUM(montant), 0) FROM stock_mouvements
            WHERE agent_stock_id=? AND type_mouvement='vente' AND date_mouvement>=?
        """, (agent_stock_id, debut_semaine.isoformat()))
        return c.fetchone()[0] or 0.0
    finally:
        conn.close()


def dernier_reapprovisionnement(agent_stock_id: int) -> dict | None:
    """Dernier mouvement de type 'reapprovisionnement' de l'agent (montant
    reçu + date), utilisé pour lui rappeler quand et combien il a reçu."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT * FROM stock_mouvements
            WHERE agent_stock_id=? AND type_mouvement='reapprovisionnement'
            ORDER BY date_mouvement DESC LIMIT 1
        """, (agent_stock_id,))
        row = c.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def total_approvisionnement_recu(agent_stock_id: int) -> float:
    """Somme, sur toute l'histoire de l'agent, des montants reçus lors de
    chaque réapprovisionnement (mouvements de type 'reapprovisionnement') —
    c'est le montant total d'approvisionnement reçu par cet agent."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            SELECT COALESCE(SUM(montant), 0) FROM stock_mouvements
            WHERE agent_stock_id=? AND type_mouvement='reapprovisionnement'
        """, (agent_stock_id,))
        return c.fetchone()[0] or 0.0
    finally:
        conn.close()


def definir_objectif_hebdomadaire(agent_stock_id: int, objectif: float):
    conn = get_connection()
    try:
        conn.execute("UPDATE agents_stock SET objectif_hebdomadaire=? WHERE id=?",
                     (objectif, agent_stock_id))
        conn.commit()
    finally:
        conn.close()


# ─── Redistributions ──────────────────────────────────────────────────────────

def creer_redistribution(agent_source_id: int, agent_destination_id: int,
                          montant_propose: float, score_priorite: float,
                          motif: str = None) -> int:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO redistributions
            (agent_source_id, agent_destination_id, montant_propose, score_priorite, motif)
            VALUES (?,?,?,?,?)
        """, (agent_source_id, agent_destination_id, montant_propose, score_priorite, motif))
        conn.commit()
        return c.lastrowid
    finally:
        conn.close()


def get_redistributions(statut: str = None) -> list:
    conn = get_connection()
    try:
        c = conn.cursor()
        if statut:
            c.execute("SELECT * FROM redistributions WHERE statut=? ORDER BY score_priorite DESC", (statut,))
        else:
            c.execute("SELECT * FROM redistributions ORDER BY proposee_le DESC")
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


def valider_et_executer_redistribution(redistribution_id: int, admin_id: int,
                                        montant_valide: float = None) -> dict:
    """Valide une redistribution proposée et déplace réellement le stock entre
    les deux agents (transfert_sortant côté source, transfert_entrant côté
    destination). Idempotent : une redistribution déjà 'executee' n'est pas rejouée."""
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM redistributions WHERE id=?", (redistribution_id,))
        r = c.fetchone()
        if not r:
            raise ValueError("Redistribution introuvable")
        if r["statut"] == "executee":
            return {"deja_executee": True}

        montant = montant_valide if montant_valide is not None else r["montant_propose"]

        c.execute("SELECT stock_actuel FROM agents_stock WHERE id=?", (r["agent_source_id"],))
        stock_source = c.fetchone()["stock_actuel"]
        if montant > stock_source:
            montant = stock_source  # on ne transfère jamais plus que ce qui est disponible

        c.execute("SELECT stock_actuel FROM agents_stock WHERE id=?", (r["agent_destination_id"],))
        stock_dest = c.fetchone()["stock_actuel"]

        nouveau_stock_source = stock_source - montant
        nouveau_stock_dest = stock_dest + montant

        c.execute("UPDATE agents_stock SET stock_actuel=? WHERE id=?",
                   (nouveau_stock_source, r["agent_source_id"]))
        c.execute("UPDATE agents_stock SET stock_actuel=? WHERE id=?",
                   (nouveau_stock_dest, r["agent_destination_id"]))
        c.execute("""
            UPDATE redistributions SET statut='executee', montant_valide=?,
                   validee_par=?, executee_le=? WHERE id=?
        """, (montant, admin_id, datetime.now().isoformat(), redistribution_id))
        conn.commit()
    finally:
        conn.close()

    ref = f"REDIST-{redistribution_id}"
    enregistrer_mouvement(r["agent_source_id"], "transfert_sortant", montant, nouveau_stock_source,
                           source="redistribution", reference=ref)
    enregistrer_mouvement(r["agent_destination_id"], "transfert_entrant", montant, nouveau_stock_dest,
                           source="redistribution", reference=ref)
    log_audit(admin_id, "REDISTRIBUTION_EXECUTEE", "redistributions", redistribution_id,
              f"{montant} FCFA transférés de l'agent {r['agent_source_id']} vers {r['agent_destination_id']}")

    return {"deja_executee": False, "montant_transfere": montant}


# ─── Demande non servie (demande réelle vs demande satisfaite) ──────────────

def enregistrer_demande_non_servie(agent_stock_id: int, montant_demande: float,
                                    montant_servi: float, date_demande: str = None,
                                    numero_client_fictif: str = None,
                                    statut: str = None, source: str = "manuel") -> int:
    """Journalise une demande client (servie, partielle ou non servie faute de
    stock). N'affecte PAS agents_stock.stock_actuel : le mouvement de stock
    réel (vente) correspondant à montant_servi doit être enregistré à part
    via enregistrer_vente() si ce n'est pas déjà fait — cette table sert
    uniquement à mesurer l'écart entre demande et offre pour le financement."""
    montant_non_servi = max(0.0, montant_demande - montant_servi)
    if not statut:
        if montant_servi <= 0:
            statut = "Non"
        elif montant_non_servi <= 0:
            statut = "Servie"
        else:
            statut = "Partielle"
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("""
            INSERT INTO demandes_non_servies
            (agent_stock_id, numero_client_fictif, montant_demande, montant_servi,
             montant_non_servi, statut, date_demande, source)
            VALUES (?,?,?,?,?,?,?,?)
        """, (agent_stock_id, numero_client_fictif, montant_demande, montant_servi,
              montant_non_servi, statut, date_demande or datetime.now().isoformat(), source))
        conn.commit()
        return c.lastrowid
    finally:
        conn.close()


def get_demandes_agent(agent_stock_id: int, depuis_jours: int = None) -> list:
    conn = get_connection()
    try:
        c = conn.cursor()
        if depuis_jours:
            seuil = (datetime.now() - timedelta(days=depuis_jours)).isoformat()
            c.execute("""
                SELECT * FROM demandes_non_servies
                WHERE agent_stock_id=? AND date_demande>=? ORDER BY date_demande ASC
            """, (agent_stock_id, seuil))
        else:
            c.execute("""
                SELECT * FROM demandes_non_servies WHERE agent_stock_id=? ORDER BY date_demande ASC
            """, (agent_stock_id,))
        return [dict(r) for r in c.fetchall()]
    finally:
        conn.close()


def get_taux_satisfaction_agent(agent_stock_id: int, depuis_jours: int = 30) -> dict:
    """Taux de satisfaction de la demande d'un agent sur la fenêtre donnée :
    part de la demande réellement servie. taux=1.0 si aucune demande
    enregistrée dans cette table (pas de signal de tension observé)."""
    demandes = get_demandes_agent(agent_stock_id, depuis_jours=depuis_jours)
    total_demande = sum(d["montant_demande"] for d in demandes)
    total_servi = sum(d["montant_servi"] for d in demandes)
    total_non_servi = sum(d["montant_non_servi"] for d in demandes)
    taux = (total_servi / total_demande) if total_demande > 0 else 1.0
    return {
        "agent_stock_id": agent_stock_id,
        "nb_demandes": len(demandes),
        "total_demande": total_demande,
        "total_servi": total_servi,
        "total_non_servi": total_non_servi,
        "taux_satisfaction": round(taux, 3),
    }
