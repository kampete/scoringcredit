"""
Tests : plus aucun compte administrateur avec un mot de passe connu.

    CREDITSCORE_ENV=dev python -m pytest tests/test_comptes_par_defaut.py -v
"""
import os
import stat
import sys
from pathlib import Path

import pytest

os.environ.setdefault("CREDITSCORE_ENV", "dev")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database  # noqa: E402
import reset_admin_password as reset  # noqa: E402

ANCIENS = {"NDAPPA": "AncienMotDePasse1!", "aisatou": "AncienMotDePasse2!", "superbe": "AncienMotDePasse3!"}


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(database, "_DEV_INITIAL_PASSWORDS_FILE", tmp_path / ".dev_initial_passwords")
    for nom in ANCIENS:
        monkeypatch.delenv(f"CREDITSCORE_INITIAL_PASSWORD_{nom.upper()}", raising=False)
    return tmp_path


def nb_users():
    conn = database.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    conn.close()
    return n


def test_dev_mots_de_passe_aleatoires_et_anciens_refuses(base):
    database.init_database()
    fichier = base / ".dev_initial_passwords"
    assert fichier.exists() and (os.name == "nt" or stat.S_IMODE(fichier.stat().st_mode) == 0o600)
    generes = dict(l.split(":", 1) for l in fichier.read_text().splitlines())
    assert set(generes) == set(ANCIENS)
    for nom, ancien in ANCIENS.items():
        assert database.authenticate_user(nom, ancien) is None, f"{nom} accepte encore l'ancien mot de passe"
        assert database.authenticate_user(nom, generes[nom])["username"] == nom
        assert len(generes[nom]) >= 12
    # relancer ne change rien
    database.init_database()
    assert dict(l.split(":", 1) for l in fichier.read_text().splitlines()) == generes


def test_mot_de_passe_initial_via_variable_d_environnement(base, monkeypatch):
    monkeypatch.setenv("CREDITSCORE_INITIAL_PASSWORD_NDAPPA", "Un-Vrai-Secret-2026")
    database.init_database()
    assert database.authenticate_user("NDAPPA", "Un-Vrai-Secret-2026")["role"] == "super_admin"


@pytest.mark.parametrize("valeur", ["court", ANCIENS["NDAPPA"], ANCIENS["superbe"], "NDAPPA-est-mon-mdp!"])
def test_variable_d_environnement_trop_faible_refusee(base, monkeypatch, valeur):
    monkeypatch.setenv("CREDITSCORE_INITIAL_PASSWORD_NDAPPA", valeur)
    with pytest.raises(database.ConfigurationError):
        database.init_database()


def test_prod_sans_variable_refuse_de_demarrer_et_ne_cree_rien(base, monkeypatch):
    monkeypatch.setattr(database, "IS_PROD", True)
    with pytest.raises(database.ConfigurationError, match="CREDITSCORE_INITIAL_PASSWORD_NDAPPA"):
        database.init_database()
    assert nb_users() == 0
    assert not (base / ".dev_initial_passwords").exists(), "aucun mot de passe dev en prod"


def test_prod_avec_variables_cree_les_comptes(base, monkeypatch):
    monkeypatch.setattr(database, "IS_PROD", True)
    for i, nom in enumerate(ANCIENS):
        monkeypatch.setenv(f"CREDITSCORE_INITIAL_PASSWORD_{nom.upper()}", f"Cle-Robuste-{i}-2026!")
    database.init_database()
    assert database.authenticate_user("aisatou", "Cle-Robuste-1-2026!")["role"] == "admin"


def _base_heritee_avec_anciens_mots_de_passe():
    """Simule une base créée par les versions précédentes."""
    database.init_database()
    conn = database.get_connection()
    for nom, ancien in ANCIENS.items():
        conn.execute("UPDATE users SET password_hash=? WHERE username=?", (database.hash_password(ancien), nom))
    conn.commit()
    conn.close()


def test_base_heritee_detectee_en_dev_et_bloquante_en_prod(base, monkeypatch):
    _base_heritee_avec_anciens_mots_de_passe()
    assert sorted(database.verifier_mots_de_passe_par_defaut()) == sorted(ANCIENS)
    assert reset.main(["--check"]) == 1

    monkeypatch.setattr(database, "IS_PROD", True)
    with pytest.raises(database.ConfigurationError, match="démarrage refusé"):
        database.init_database()


def test_reset_corrige_la_base_heritee(base, monkeypatch):
    _base_heritee_avec_anciens_mots_de_passe()
    # un intrus a une session ouverte et le compte est verrouillé
    tok = database.authenticate_user("NDAPPA", ANCIENS["NDAPPA"])["token"]
    conn = database.get_connection()
    conn.execute("UPDATE users SET failed_attempts=3, locked_until='2999-01-01T00:00:00' WHERE username='NDAPPA'")
    conn.commit()
    conn.close()

    monkeypatch.setenv("NOUVEAU_MDP", "Nouveau-Secret-2026!")
    for nom in ANCIENS:
        assert reset.main([nom, "--password-env", "NOUVEAU_MDP"]) == 0
    assert reset.main(["--check"]) == 0

    assert database.authenticate_user("NDAPPA", ANCIENS["NDAPPA"]) is None
    assert database.authenticate_user("NDAPPA", "Nouveau-Secret-2026!")["username"] == "NDAPPA"
    conn = database.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM sessions WHERE token=?", (tok,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='ADMIN_PASSWORD_RESET'").fetchone()[0] == 3
    conn.close()

    # la base corrigée démarre normalement en production
    monkeypatch.setattr(database, "IS_PROD", True)
    database.init_database()


@pytest.mark.parametrize("mdp", ["court", ANCIENS["NDAPPA"], "xx-ndappa-yy-zz-12345"])
def test_reset_refuse_un_mot_de_passe_faible(base, monkeypatch, mdp):
    database.init_database()
    monkeypatch.setenv("NOUVEAU_MDP", mdp)
    assert reset.main(["NDAPPA", "--password-env", "NOUVEAU_MDP"]) == 2
    assert reset.main(["inconnu", "--password-env", "NOUVEAU_MDP"]) == 2
