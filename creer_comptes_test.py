"""Crée les comptes de TEST nécessaires pour essayer l'app mobile avec chacun
des rôles (à lancer UNE fois, depuis le dossier qui contient database.py) :

    set CREDITSCORE_ENV=dev
    python creer_comptes_test.py

Comptes créés (mot de passe identique pour tous : Test1234) :
    agent_test         -> agent (Orange, Maroua, département Diamaré, stock 500 000 FCFA)
    fourn_agents_test  -> fournisseur d'agents (réseau Orange, département Diamaré)
    fourn_comm_test    -> fournisseur de commerçants (institution de financement)

Le compte commerçant (commercant_test) se crée via /docs, voir le guide.
Le script est rejouable : un compte déjà existant est simplement ignoré.
Ne JAMAIS utiliser ces mots de passe en production.
"""
import sqlite3

import database
import stock_database

MOT_DE_PASSE = "Test1234"


def _admin_id():
    conn = database.get_connection()
    try:
        row = conn.execute(
            "SELECT id FROM users WHERE role IN ('admin','super_admin') ORDER BY id LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    return row["id"] if row else None


def _existe(username: str) -> bool:
    conn = database.get_connection()
    try:
        return conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone() is not None
    finally:
        conn.close()


def _user_id(username: str):
    conn = database.get_connection()
    try:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    finally:
        conn.close()
    return row["id"] if row else None


def _a_un_stock(user_id: int) -> bool:
    conn = database.get_connection()
    try:
        return conn.execute("SELECT 1 FROM agents_stock WHERE user_id=?", (user_id,)).fetchone() is not None
    finally:
        conn.close()


def main():
    database.init_database()
    stock_database.init_stock_tables()   # crée agents_stock & co (absent de init_database)
    admin_id = _admin_id()

    # ── Agent ────────────────────────────────────────────────────────────
    # Deux étapes indépendantes, chacune rejouable : (1) le compte, (2) son
    # suivi de stock — un compte créé sans stock (script interrompu) est
    # ainsi complété au lieu d'être ignoré.
    if _existe("agent_test"):
        print("= agent_test existe déjà.")
        user_id = _user_id("agent_test")
    else:
        res = database.register_agent(
            "agent_test", MOT_DE_PASSE, "Agent Test", operateur="Orange",
            ville="Maroua", quartier="Domayo", numero_commercial="690000001",
            autorisation_acces_messages=True,
        )
        if not res.get("success"):
            print("✗ agent_test :", res.get("error"))
            user_id = None
        else:
            user_id = res["user_id"]
            print("✓ compte agent_test créé.")
    if user_id is not None and not _a_un_stock(user_id):
        stock_database.creer_ou_maj_agent_stock(
            user_id, "Orange", "Maroua", "Domayo", 500000.0,
            numero_commercial="690000001", departement="Diamaré", region="Extrême-Nord",
        )
        print("✓ stock de agent_test initialisé (Orange, Maroua, département Diamaré, 500 000 FCFA).")

    # ── Fournisseur d'agents ─────────────────────────────────────────────
    if _existe("fourn_agents_test"):
        print("= fourn_agents_test existe déjà, ignoré.")
    else:
        database.add_partenaire({
            "username": "fourn_agents_test", "password": MOT_DE_PASSE,
            "nom_institution": "Fournisseur Agents Test", "type_institution": "distributeur",
            "type_fournisseur": "agents", "operateur_fournis": "Orange",
            "departement": "Diamaré",
        }, admin_id)
        print("✓ fourn_agents_test créé (réseau Orange, département Diamaré).")

    # ── Fournisseur de commerçants ───────────────────────────────────────
    if _existe("fourn_comm_test"):
        print("= fourn_comm_test existe déjà, ignoré.")
    else:
        database.add_partenaire({
            "username": "fourn_comm_test", "password": MOT_DE_PASSE,
            "nom_institution": "Microfinance Test", "type_institution": "banque",
            "type_fournisseur": "commercants",
        }, admin_id)
        print("✓ fourn_comm_test créé (institution de financement de commerçants).")

    print("\nTerminé. Mot de passe de tous ces comptes :", MOT_DE_PASSE)


if __name__ == "__main__":
    try:
        main()
    except sqlite3.Error as e:
        print("Erreur base de données :", e)
        raise
