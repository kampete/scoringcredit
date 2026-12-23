"""
Point d'entrée du serveur central CréditScore AI.

Lancement (depuis le dossier creditscore_ai/) :
    uvicorn api.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1

En production, l'API n'est JAMAIS exposée directement : nginx termine le HTTPS
et relaie vers 127.0.0.1:8000 (voir deploy/README_DEPLOIEMENT.md).

Ce serveur remplace le rôle que jouait auparavant chaque poste desktop isolé :
une seule base (pour l'instant SQLite, cf. note dans database.py/config.py),
un seul modèle de scoring, une seule messagerie, accessibles par tous les
clients (desktop admin, mobile agent/commerçant/fournisseur) via HTTP.
"""
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

import database
import stock_database
from api.routers import auth, messagerie, commercant, agent, partenaire_financement, fournisseur_agents, admin
from api.settings import Parametres, charger_parametres

# Plafond de taille d'une requête (4 photos de CNI + champs texte). Refuse dès
# l'en-tête Content-Length, avant de lire le corps. NB : un client malveillant
# peut envoyer sans Content-Length (transfert "chunked") ; la vraie protection
# est la limite du reverse proxy (nginx : client_max_body_size, déjà posée dans
# deploy/nginx/creditscore-api.conf).
MAX_REQUETE_OCTETS = int(float(os.environ.get("CREDITSCORE_MAX_REQUEST_MB", "30")) * 1024 * 1024)

METHODES_CORS = ["GET", "POST", "PUT", "DELETE", "OPTIONS"]
EN_TETES_CORS = ["Authorization", "Content-Type"]


def creer_app(params: Parametres = None) -> FastAPI:
    """Construit l'application. `params` est injectable pour les tests ; par
    défaut il est lu dans l'environnement (et validé strictement en prod)."""
    params = params or charger_parametres()

    app = FastAPI(
        title="CréditScore AI - API centrale",
        version="0.1.0",
        description="API centrale pour les clients desktop (admin) et mobile (agent, commerçant, fournisseur).",
        # En production, on ne publie pas la carte complète de l'API.
        docs_url="/docs" if params.exposer_docs else None,
        redoc_url="/redoc" if params.exposer_docs else None,
        openapi_url="/openapi.json" if params.exposer_docs else None,
    )
    app.state.params = params

    # ─── Middlewares ─────────────────────────────────────────────────────────
    # Starlette : le DERNIER ajouté est le plus EXTERNE. Ordre de traversée d'une
    # requête : hôte -> en-têtes de sécurité -> HTTPS -> CORS -> taille -> routes.

    @app.middleware("http")
    async def limiter_taille_requete(request: Request, call_next):
        taille = request.headers.get("content-length")
        if taille and taille.isdigit() and int(taille) > MAX_REQUETE_OCTETS:
            return JSONResponse(status_code=413, content={"detail": "Requête trop volumineuse."})
        return await call_next(request)

    # CORS : ne concerne QUE les navigateurs (une appli mobile native l'ignore).
    # Sans origine déclarée, on n'installe rien : les navigateurs bloquent alors
    # tout appel inter-origines. Pas de cookies (jeton dans l'en-tête
    # Authorization) donc allow_credentials reste faux.
    if params.origines_cors:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=params.origines_cors,
            allow_methods=METHODES_CORS,
            allow_headers=EN_TETES_CORS,
            expose_headers=["Retry-After"],
            allow_credentials=False,
            max_age=600,
        )

    if params.exiger_https:
        @app.middleware("http")
        async def exiger_https(request: Request, call_next):
            # Le reverse proxy pose X-Forwarded-Proto. On ne refuse que s'il dit
            # explicitement "http" : un appel local direct (supervision, sonde
            # /health sur 127.0.0.1) n'en porte pas et reste accepté. Le vrai
            # blocage du port 80 est fait par nginx (redirection) ; ceci est une
            # seconde barrière en cas de mauvaise configuration du proxy.
            if request.headers.get("x-forwarded-proto", "").lower() == "http":
                return JSONResponse(status_code=403, content={"detail": "HTTPS obligatoire."})
            return await call_next(request)

    @app.middleware("http")
    async def en_tetes_de_securite(request: Request, call_next):
        reponse = await call_next(request)
        reponse.headers.setdefault("X-Content-Type-Options", "nosniff")
        reponse.headers.setdefault("X-Frame-Options", "DENY")
        reponse.headers.setdefault("Referrer-Policy", "no-referrer")
        # Réponses d'API = données personnelles : jamais de cache navigateur/proxy.
        reponse.headers.setdefault("Cache-Control", "no-store")
        if not params.exposer_docs:
            # Une API JSON n'a aucune raison de charger quoi que ce soit ; la
            # page /docs (qui charge des scripts) est désactivée dans ce cas.
            reponse.headers.setdefault("Content-Security-Policy",
                                       "default-src 'none'; frame-ancestors 'none'")
        # HSTS est posé par nginx (voir deploy/nginx/creditscore-api.conf) : il
        # couvre aussi les erreurs générées par nginx lui-même.
        return reponse

    # Le plus externe : un Host inattendu est refusé avant tout traitement.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=params.hotes_autorises)

    # ─── Routes ──────────────────────────────────────────────────────────────
    @app.on_event("startup")
    def on_startup():
        database.init_database()
        stock_database.init_stock_tables()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(messagerie.router)
    app.include_router(commercant.router)
    app.include_router(agent.router)
    app.include_router(partenaire_financement.router)
    app.include_router(fournisseur_agents.router)
    app.include_router(admin.router)
    return app


app = creer_app()
