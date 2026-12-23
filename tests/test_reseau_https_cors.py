"""
Tests de l'étape 2 : validation de la configuration de production, CORS,
hôtes autorisés, refus du HTTP clair, en-têtes de sécurité, /docs masqué.

    CREDITSCORE_ENV=dev python -m pytest tests/test_reseau_https_cors.py -v
"""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("CREDITSCORE_ENV", "dev")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from api.main import creer_app  # noqa: E402
from api.settings import Parametres, charger_parametres  # noqa: E402
from database import ConfigurationError  # noqa: E402

PROD_OK = {"CREDITSCORE_ALLOWED_HOSTS": "api.test", "CREDITSCORE_CORS_ORIGINS": "https://admin.test"}


# ─── Validation de la configuration ──────────────────────────────────────────

def test_dev_reste_permissif():
    p = charger_parametres({}, prod=False)
    assert p.hotes_autorises == ["*"] and p.origines_cors == ["*"]
    assert p.exposer_docs and not p.exiger_https


def test_prod_valide_est_acceptee_et_durcie_par_defaut():
    p = charger_parametres(PROD_OK, prod=True)
    assert p.hotes_autorises == ["api.test"]
    assert p.origines_cors == ["https://admin.test"]
    assert not p.exposer_docs and p.exiger_https


def test_prod_origines_cors_vides_ou_avec_slash_final():
    assert charger_parametres({"CREDITSCORE_ALLOWED_HOSTS": "api.test"}, prod=True).origines_cors == []
    p = charger_parametres({**PROD_OK, "CREDITSCORE_CORS_ORIGINS": "https://a.test/, https://b.test"}, prod=True)
    assert p.origines_cors == ["https://a.test", "https://b.test"]


@pytest.mark.parametrize("env,extrait", [
    ({}, "ALLOWED_HOSTS doit être défini"),
    ({"CREDITSCORE_ALLOWED_HOSTS": "*"}, "valeur refusée"),
    ({"CREDITSCORE_ALLOWED_HOSTS": "https://api.test"}, "valeur refusée"),
    ({"CREDITSCORE_ALLOWED_HOSTS": "api.test", "CREDITSCORE_CORS_ORIGINS": "*"}, "'*'"),
    ({"CREDITSCORE_ALLOWED_HOSTS": "api.test", "CREDITSCORE_CORS_ORIGINS": "http://admin.test"}, "refusée en production"),
    ({"CREDITSCORE_ALLOWED_HOSTS": "api.test", "CREDITSCORE_CORS_ORIGINS": "https://admin.test/chemin"}, "refusée en production"),
])
def test_prod_configuration_dangereuse_refusee(env, extrait):
    with pytest.raises(ConfigurationError, match=extrait):
        charger_parametres(env, prod=True)


# ─── Comportement de l'application ───────────────────────────────────────────

def client_prod(**surcharges):
    params = Parametres(prod=True, hotes_autorises=["api.test"], origines_cors=["https://admin.test"],
                        exposer_docs=False, exiger_https=True)
    for k, v in surcharges.items():
        setattr(params, k, v)
    return TestClient(creer_app(params), base_url="https://api.test")


def test_hote_inattendu_refuse():
    c = client_prod()
    assert c.get("/health").status_code == 200
    assert c.get("/health", headers={"Host": "pirate.example"}).status_code == 400


def test_cors_origine_autorisee():
    c = client_prod()
    pre = c.options("/auth/login", headers={
        "Origin": "https://admin.test",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type"})
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == "https://admin.test"
    assert "access-control-allow-credentials" not in pre.headers
    assert set(pre.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST", "PUT", "DELETE", "OPTIONS"}
    assert "PATCH" not in pre.headers["access-control-allow-methods"]

    reel = c.get("/health", headers={"Origin": "https://admin.test"})
    assert reel.headers["access-control-allow-origin"] == "https://admin.test"


def test_cors_origine_inconnue_ou_absente_n_est_jamais_autorisee():
    c = client_prod()
    pre = c.options("/auth/login", headers={"Origin": "https://pirate.example",
                                            "Access-Control-Request-Method": "POST"})
    assert pre.status_code == 400
    assert "access-control-allow-origin" not in pre.headers
    assert "access-control-allow-origin" not in c.get("/health", headers={"Origin": "https://pirate.example"}).headers

    # aucune origine déclarée : aucun en-tête CORS du tout
    c2 = client_prod(origines_cors=[])
    r = c2.get("/health", headers={"Origin": "https://admin.test"})
    assert r.status_code == 200 and "access-control-allow-origin" not in r.headers


def test_http_clair_refuse_en_prod_mais_appel_local_accepte():
    c = client_prod()
    r = c.get("/health", headers={"X-Forwarded-Proto": "http"})
    assert r.status_code == 403 and "HTTPS" in r.json()["detail"]
    assert r.headers["x-content-type-options"] == "nosniff", "les refus portent aussi les en-têtes de sécurité"
    assert c.get("/health", headers={"X-Forwarded-Proto": "https"}).status_code == 200
    assert c.get("/health").status_code == 200          # sonde locale sans en-tête
    # en dev (exiger_https faux) rien n'est refusé
    dev = client_prod(exiger_https=False)
    assert dev.get("/health", headers={"X-Forwarded-Proto": "http"}).status_code == 200


def test_en_tetes_de_securite_et_docs_masquees_en_prod():
    c = client_prod()
    r = c.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    for chemin in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(chemin).status_code == 404, chemin


def test_docs_disponibles_en_dev_sans_csp_bloquante():
    c = TestClient(creer_app(charger_parametres({}, prod=False)))
    assert c.get("/openapi.json").status_code == 200
    assert c.get("/docs").status_code == 200
    assert "content-security-policy" not in c.get("/docs").headers


def test_plafond_de_taille_porte_les_en_tetes_de_securite_et_cors():
    c = client_prod()
    r = c.post("/auth/pieces-identite/verifier", content=b"x",
               headers={"content-length": str(10 ** 9), "content-type": "text/plain",
                        "Origin": "https://admin.test"})
    assert r.status_code == 413
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["access-control-allow-origin"] == "https://admin.test"
