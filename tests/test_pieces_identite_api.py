"""
Tests de bout en bout de la gestion des pièces d'identité (API + stockage).

Lancer depuis le dossier creditscore_ai/ :
    pip install pytest httpx
    CREDITSCORE_ENV=dev python -m pytest tests/ -v

Chaque test utilise une base SQLite et un dossier de pièces temporaires :
il ne touche jamais aux vraies données.
"""
import base64
import io
import os
import struct
import sys
import zlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("CREDITSCORE_ENV", "dev")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import database  # noqa: E402
import pieces_identite  # noqa: E402
from api import ratelimit  # noqa: E402
from api.main import app  # noqa: E402

MOT_DE_PASSE = "Motdepasse#2026"


# ─── Fabrique d'images ───────────────────────────────────────────────────────

def _bruit(w=1200, h=800, seed=1):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


def _jpeg(arr_bgr, exif=None) -> bytes:
    img = Image.fromarray(arr_bgr[:, :, ::-1])
    tampon = io.BytesIO()
    if exif is not None:
        img.save(tampon, format="JPEG", quality=90, exif=exif)
    else:
        img.save(tampon, format="JPEG", quality=90)
    return tampon.getvalue()


def photo_nette(seed=1, exif=None):
    return _jpeg(_bruit(seed=seed), exif=exif)


def photo_floue():
    return _jpeg(cv2.GaussianBlur(_bruit(), (0, 0), 25))


def photo_sombre():
    return _jpeg((_bruit() * 0.03).astype(np.uint8))


def photo_petite():
    return _jpeg(_bruit(300, 200))


def png_bombe(w=30000, h=30000) -> bytes:
    """PNG minimal dont l'en-tête annonce des dimensions énormes (quelques octets sur le fil)."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IEND", b""))


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(pieces_identite, "DOCS_ID_DIR", tmp_path / "docs")
    monkeypatch.setattr(database, "_DEV_INITIAL_PASSWORDS_FILE", tmp_path / ".dev_initial_passwords")
    ratelimit.limite_inscription.reinitialiser()
    ratelimit.limite_verification.reinitialiser()
    with TestClient(app) as client:
        yield client, tmp_path


def fichiers_stockes(tmp_path):
    d = tmp_path / "docs"
    return sorted(d.glob("*")) if d.exists() else []


def inscrire(client, username="marchand1", telephone="670000001", photos=None, graine=0, **champs):
    data = {"username": username, "password": MOT_DE_PASSE, "full_name": "Awa Mahamat",
            "nom_commerce": "Boutique Awa", "ville": "Maroua", "telephone": telephone,
            "temoin1_nom": "Ibrahim Saliou", "region": "Extrême-Nord"}
    data.update(champs)
    photos = photos or {}
    files = {}
    for i, cle in enumerate(["cni_recto", "cni_verso", "temoin1_cni_recto", "temoin1_cni_verso"]):
        files[cle] = (f"{cle}.jpg", photos.get(cle) or photo_nette(seed=graine * 10 + i + 1), "image/jpeg")
    return client.post("/auth/register/commercant", data=data, files=files)


def connexion(client, username, mot_de_passe=MOT_DE_PASSE) -> dict:
    r = client.post("/auth/login", json={"username": username, "password": mot_de_passe})
    assert r.status_code == 200, r.text
    token = r.json().get("token") or r.json().get("session_token")
    assert token, f"clé de token inattendue : {list(r.json())}"
    return {"Authorization": f"Bearer {token}"}


def creer_admin(username="admin_test"):
    conn = database.get_connection()
    conn.execute("INSERT INTO users (username, password_hash, full_name, role) VALUES (?,?,?,'admin')",
                 (username, database.hash_password(MOT_DE_PASSE), "Admin Test"))
    conn.commit()
    conn.close()


def ligne_commercant(user_id_ou_username):
    conn = database.get_connection()
    row = conn.execute(
        "SELECT co.* FROM commercants co JOIN users u ON u.id = co.user_id WHERE u.username=?",
        (user_id_ou_username,)).fetchone()
    conn.close()
    return dict(row)


# ─── Inscription ─────────────────────────────────────────────────────────────

def test_inscription_stocke_des_fichiers_chiffres_et_des_references(env):
    client, tmp = env
    r = inscrire(client)
    assert r.status_code == 201, r.text
    assert set(r.json()["pieces_identite"]) == set(pieces_identite.PIECES_TELEVERSABLES)

    ligne = ligne_commercant("marchand1")
    for cle in pieces_identite.PIECES_TELEVERSABLES:
        assert pieces_identite.est_reference_chiffree(ligne[cle]), ligne[cle][:40]

    fichiers = fichiers_stockes(tmp)
    assert len(fichiers) == 4 and all(f.suffix == ".enc" for f in fichiers)
    for f in fichiers:
        brut = f.read_bytes()
        assert brut.startswith(b"gAAAA"), "ce n'est pas un jeton Fernet"
        chiffre = base64.urlsafe_b64decode(brut)   # octets réels (le texte base64 pourrait contenir "JFIF" par hasard)
        assert chiffre[:2] != b"\xff\xd8", "un fichier stocké est un JPEG en clair"
        assert b"JFIF" not in chiffre and b"Exif" not in chiffre
        with pytest.raises(Exception):
            Image.open(io.BytesIO(brut)).verify()


def test_exif_supprime_et_orientation_appliquee(env):
    client, tmp = env
    exif = Image.Exif()
    exif[0x010F] = "MarqueTelephoneTest"   # Make
    exif[0x0112] = 6                       # Orientation : rotation 90°
    r = inscrire(client, photos={"cni_recto": photo_nette(exif=exif)})
    assert r.status_code == 201, r.text

    h = connexion(client, "marchand1")
    octets = client.get("/commercant/pieces-identite/cni_recto", headers=h).content
    img = Image.open(io.BytesIO(octets))
    assert not dict(img.getexif()), "les métadonnées EXIF doivent avoir disparu"
    assert b"MarqueTelephoneTest" not in octets
    assert img.size == (800, 1200), "l'orientation EXIF doit être appliquée avant nettoyage"


def test_contenu_parasite_ajoute_a_un_jpeg_est_elimine(env):
    client, tmp = env
    piege = photo_nette() + b"<?php system($_GET['c']); ?>"
    r = inscrire(client, photos={"cni_verso": piege})
    assert r.status_code == 201, r.text
    h = connexion(client, "marchand1")
    octets = client.get("/commercant/pieces-identite/cni_verso", headers=h).content
    assert b"<?php" not in octets


def test_refus_tout_ou_rien_et_liste_des_photos_a_reprendre(env):
    client, tmp = env
    r = inscrire(client, photos={"cni_recto": photo_floue(),
                                 "temoin1_cni_verso": b"%PDF-1.4 ceci n'est pas une image"})
    assert r.status_code == 422
    pieces = r.json()["detail"]["pieces"]
    assert set(pieces) == {"cni_recto", "temoin1_cni_verso"}
    assert pieces["cni_recto"]["code"] == "qualite"
    assert any("floue" in m for m in pieces["cni_recto"]["messages"])
    assert pieces["temoin1_cni_verso"]["code"] == "format"
    # Rien n'a été enregistré : ni fichier, ni compte
    assert fichiers_stockes(tmp) == []
    conn = database.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM users WHERE username='marchand1'").fetchone()[0] == 0
    conn.close()


@pytest.mark.parametrize("fabrique,mot_cle", [
    (photo_sombre, "sombre"),
    (photo_petite, "Résolution"),
])
def test_autres_defauts_de_qualite_bloquants(env, fabrique, mot_cle):
    client, _ = env
    r = inscrire(client, photos={"cni_verso": fabrique()})
    assert r.status_code == 422
    msgs = r.json()["detail"]["pieces"]["cni_verso"]["messages"]
    assert any(mot_cle in m for m in msgs), msgs


def test_pseudo_deja_pris_ne_laisse_aucune_photo_orpheline(env):
    client, tmp = env
    assert inscrire(client).status_code == 201
    assert len(fichiers_stockes(tmp)) == 4
    r = inscrire(client, telephone="670000002")      # même username
    assert r.status_code == 422
    assert "déjà pris" in r.json()["detail"]
    assert len(fichiers_stockes(tmp)) == 4, "les 4 photos du 2e essai doivent avoir été effacées"


def test_bombe_de_decompression_et_fichier_trop_gros_refuses(env, monkeypatch):
    client, tmp = env
    r = inscrire(client, photos={"cni_recto": png_bombe()})
    assert r.status_code == 422
    assert r.json()["detail"]["pieces"]["cni_recto"]["code"] == "taille"

    monkeypatch.setattr(pieces_identite, "TAILLE_MAX_OCTETS", 10_000)
    r = inscrire(client, username="marchand2", telephone="670000009")
    assert r.status_code == 422
    assert all(p["code"] == "taille" for p in r.json()["detail"]["pieces"].values())
    assert fichiers_stockes(tmp) == []


def test_plafond_de_taille_de_requete(env):
    client, _ = env
    r = client.post("/auth/pieces-identite/verifier", content=b"x",
                    headers={"content-length": str(10 ** 9), "content-type": "text/plain"})
    assert r.status_code == 413


# ─── Lecture / contrôle d'accès ──────────────────────────────────────────────

def test_moi_ne_divulgue_aucune_reference_de_fichier(env):
    client, _ = env
    inscrire(client)
    h = connexion(client, "marchand1")
    r = client.get("/commercant/moi", headers=h)
    assert r.status_code == 200
    commercant = r.json()["commercant"]
    for col in pieces_identite.COLONNES:
        assert col not in commercant
    assert all(commercant["pieces_identite"].values())
    assert "doc:" not in r.text
    statut = client.get("/commercant/pieces-identite", headers=h).json()
    assert statut == {cle: True for cle in pieces_identite.PIECES_TELEVERSABLES}


def test_acces_proprietaire_admin_et_refus_des_autres(env):
    client, _ = env
    inscrire(client, "marchandA", "670000011")
    inscrire(client, "marchandB", "670000012", graine=5)
    creer_admin()
    hA, hB = connexion(client, "marchandA"), connexion(client, "marchandB")
    hAdmin = connexion(client, "admin_test")

    # non authentifié
    assert client.get("/commercant/pieces-identite/cni_recto").status_code == 401

    # chaque commerçant ne voit QUE ses pièces (l'id vient du token, pas de l'URL)
    a = client.get("/commercant/pieces-identite/cni_recto", headers=hA)
    b = client.get("/commercant/pieces-identite/cni_recto", headers=hB)
    assert a.status_code == b.status_code == 200
    assert a.headers["content-type"] == "image/jpeg"
    assert a.headers["cache-control"] == "no-store"
    assert a.headers["x-content-type-options"] == "nosniff"
    assert a.content != b.content
    Image.open(io.BytesIO(a.content)).verify()

    # un commerçant n'a pas accès aux routes admin
    id_A = ligne_commercant("marchandA")["id"]
    assert client.get(f"/admin/commercants/{id_A}/pieces-identite/cni_recto", headers=hB).status_code == 403

    # l'admin voit les mêmes octets que le titulaire
    adm = client.get(f"/admin/commercants/{id_A}/pieces-identite/cni_recto", headers=hAdmin)
    assert adm.status_code == 200 and adm.content == a.content

    # nom de pièce inconnu / commerçant inconnu
    assert client.get("/commercant/pieces-identite/passeport", headers=hA).status_code == 422
    assert client.get("/admin/commercants/99999/pieces-identite/cni_recto", headers=hAdmin).status_code == 404

    # l'admin voit la liste, sans références de fichiers
    liste = client.get("/admin/commercants", headers=hAdmin)
    assert liste.status_code == 200 and len(liste.json()) == 2
    assert "doc:" not in liste.text

    # traçabilité : 2 consultations du titulaire A/B + 1 par l'admin
    conn = database.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='PIECE_IDENTITE_CONSULTEE'").fetchone()[0]
    conn.close()
    assert n == 3


def test_fichier_altere_sur_disque_est_detecte(env):
    client, tmp = env
    inscrire(client)
    h = connexion(client, "marchand1")
    ref = ligne_commercant("marchand1")["cni_recto"]
    chemin = tmp / "docs" / f"{ref[4:]}.enc"
    brut = bytearray(chemin.read_bytes())
    brut[len(brut) // 2] ^= 0xFF
    chemin.write_bytes(bytes(brut))
    assert client.get("/commercant/pieces-identite/cni_recto", headers=h).status_code == 404


# ─── Remplacement / vérification / suppression ───────────────────────────────

def test_remplacement_efface_l_ancien_fichier_et_refuse_une_mauvaise_photo(env):
    client, tmp = env
    inscrire(client)
    h = connexion(client, "marchand1")
    ancienne = ligne_commercant("marchand1")["cni_recto"]
    avant = client.get("/commercant/pieces-identite/cni_recto", headers=h).content

    # mauvaise photo : refusée, l'ancienne pièce reste en place
    r = client.put("/commercant/pieces-identite/cni_recto", headers=h,
                   files={"fichier": ("x.jpg", photo_floue(), "image/jpeg")})
    assert r.status_code == 422
    assert ligne_commercant("marchand1")["cni_recto"] == ancienne
    assert len(fichiers_stockes(tmp)) == 4

    # bonne photo : remplacement, toujours 4 fichiers, l'ancien a disparu
    r = client.put("/commercant/pieces-identite/cni_recto", headers=h,
                   files={"fichier": ("x.jpg", photo_nette(seed=99), "image/jpeg")})
    assert r.status_code == 200, r.text
    nouvelle = ligne_commercant("marchand1")["cni_recto"]
    assert nouvelle != ancienne
    assert len(fichiers_stockes(tmp)) == 4
    assert not (tmp / "docs" / f"{ancienne[4:]}.enc").exists()
    assert client.get("/commercant/pieces-identite/cni_recto", headers=h).content != avant


def test_verification_ne_stocke_rien(env):
    client, tmp = env
    ok = client.post("/auth/pieces-identite/verifier", data={"piece": "verso"},
                     files={"fichier": ("a.jpg", photo_nette(), "image/jpeg")})
    assert ok.status_code == 200 and ok.json()["valide"] is True

    flou = client.post("/auth/pieces-identite/verifier", files={"fichier": ("a.jpg", photo_floue(), "image/jpeg")})
    assert flou.status_code == 200 and flou.json()["valide"] is False
    assert any("floue" in m for m in flou.json()["messages"])

    pdf = client.post("/auth/pieces-identite/verifier", files={"fichier": ("a.jpg", b"%PDF-1.4", "image/jpeg")})
    assert pdf.status_code == 200 and pdf.json()["valide"] is False
    assert fichiers_stockes(tmp) == []


def test_limitation_de_debit(env, monkeypatch):
    client, _ = env
    monkeypatch.setattr(ratelimit.limite_verification, "max_appels", 2)
    envoyer = lambda: client.post("/auth/pieces-identite/verifier",
                                  files={"fichier": ("a.jpg", photo_petite(), "image/jpeg")})
    assert envoyer().status_code == 200
    assert envoyer().status_code == 200
    r = envoyer()
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_suppression_du_client_efface_ses_pieces_d_identite(env):
    client, tmp = env
    inscrire(client)
    assert len(fichiers_stockes(tmp)) == 4
    client_id = database.get_client_by_user_id(ligne_commercant("marchand1")["user_id"])["id"]
    database.delete_client(client_id)
    assert fichiers_stockes(tmp) == []


# ─── Migration des anciens formats ───────────────────────────────────────────

def test_migration_des_anciens_formats(env):
    client, tmp = env
    import migrate_pieces_identite as mig

    docs = tmp / "docs"
    docs.mkdir(exist_ok=True)
    ancien_fichier = docs / "commercant_recto_abc.jpg"          # format desktop (chemin en clair)
    ancien_fichier.write_bytes(photo_nette(seed=5))
    b64 = base64.b64encode(photo_nette(seed=6)).decode()         # format 1re version de l'API

    res = database.register_commercant(
        username="ancien1", password=MOT_DE_PASSE, full_name="Vieux Compte", nom_commerce="Ancienne Boutique",
        ville="Garoua", telephone="670000077",
        cni_recto=str(ancien_fichier),
        cni_verso="/chemin/absolu/d'une/autre/machine/introuvable.jpg",
        temoin1_nom="Témoin", temoin1_cni_recto=b64, temoin1_cni_verso=f"data:image/jpeg;base64,{b64}")
    assert res["success"], res

    simulation = mig.migrer(dry_run=True)
    assert simulation["migrees"] == 3 and ancien_fichier.exists()

    rapport = mig.migrer()
    assert rapport["migrees"] == 3
    assert rapport["originaux_supprimes"] == 1 and not ancien_fichier.exists()
    assert len(rapport["introuvables"]) == 1

    ligne = ligne_commercant("ancien1")
    assert pieces_identite.est_reference_chiffree(ligne["cni_recto"])
    assert pieces_identite.est_reference_chiffree(ligne["temoin1_cni_recto"])
    assert pieces_identite.est_reference_chiffree(ligne["temoin1_cni_verso"])
    assert ligne["cni_verso"].startswith("/chemin/absolu")           # laissée telle quelle, signalée
    assert all(f.suffix == ".enc" for f in fichiers_stockes(tmp))

    # lisible via l'API après migration
    h = connexion(client, "ancien1")
    assert client.get("/commercant/pieces-identite/cni_recto", headers=h).status_code == 200

    # idempotent
    rapport2 = mig.migrer()
    assert rapport2["migrees"] == 0 and rapport2["deja_chiffrees"] == 3


def test_lecture_d_un_ancien_fichier_desktop_sans_migration_et_anti_path_traversal(env):
    client, tmp = env
    docs = tmp / "docs"
    docs.mkdir(exist_ok=True)
    ancien = docs / "temoin1_recto_x.jpg"
    ancien.write_bytes(photo_nette(seed=7))
    secret = tmp / "secret.jpg"
    secret.write_bytes(photo_nette(seed=8))

    octets, media = pieces_identite.lire(str(ancien))
    assert media == "image/jpeg" and octets == ancien.read_bytes()
    # un chemin pointant hors du dossier des pièces n'est jamais servi
    with pytest.raises(pieces_identite.PieceIntrouvable):
        pieces_identite.lire(str(secret))
    with pytest.raises(pieces_identite.PieceIntrouvable):
        pieces_identite.lire(str(docs / ".." / "secret.jpg"))
    assert pieces_identite.supprimer(str(secret)) is False and secret.exists()
