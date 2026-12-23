"""
Réglages réseau/sécurité de l'API, lus dans l'environnement.

Principe : en DÉVELOPPEMENT tout reste permissif pour ne pas gêner le travail ;
en PRODUCTION (CREDITSCORE_ENV=prod) la configuration est validée au démarrage
et l'application REFUSE de démarrer si elle est dangereuse ou incomplète
(même logique que pour les clés de chiffrement dans config.py).

Variables (voir deploy/api.env.example) :
  CREDITSCORE_ALLOWED_HOSTS  noms de domaine acceptés dans l'en-tête Host, séparés par
                             des virgules (ex. "api.monentreprise.cm"). OBLIGATOIRE en prod.
  CREDITSCORE_CORS_ORIGINS   origines web autorisées à appeler l'API depuis un navigateur
                             (ex. "https://admin.monentreprise.cm"). Vide = aucune.
                             Les applications mobiles natives ne sont PAS concernées par CORS.
  CREDITSCORE_EXPOSE_DOCS    "1" pour garder /docs, /redoc et /openapi.json (faux en prod).
  CREDITSCORE_REQUIRE_HTTPS  "1"/"0" pour forcer/désactiver le refus des requêtes reçues en
                             http (vrai en prod). Se base sur l'en-tête X-Forwarded-Proto
                             posé par le reverse proxy.
"""
import os
import re
from dataclasses import dataclass, field
from typing import Mapping

from config import IS_PROD as _IS_PROD_DEFAUT
from database import ConfigurationError

_RE_HOTE = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:\d{1,5})?$", re.IGNORECASE)


@dataclass
class Parametres:
    prod: bool
    hotes_autorises: list = field(default_factory=lambda: ["*"])
    origines_cors: list = field(default_factory=lambda: ["*"])
    exposer_docs: bool = True
    exiger_https: bool = False


def _liste(valeur) -> list:
    return [v.strip() for v in (valeur or "").split(",") if v.strip()]


def _booleen(valeur, defaut: bool) -> bool:
    if valeur is None or valeur == "":
        return defaut
    return valeur.strip().lower() in ("1", "true", "oui", "yes", "on")


def charger_parametres(env: Mapping = None, prod: bool = None) -> Parametres:
    env = os.environ if env is None else env
    prod = _IS_PROD_DEFAUT if prod is None else prod

    hotes = _liste(env.get("CREDITSCORE_ALLOWED_HOSTS"))
    origines = [o.rstrip("/") for o in _liste(env.get("CREDITSCORE_CORS_ORIGINS"))]

    if not prod:
        return Parametres(
            prod=False,
            hotes_autorises=hotes or ["*"],
            origines_cors=origines or ["*"],
            exposer_docs=_booleen(env.get("CREDITSCORE_EXPOSE_DOCS"), True),
            exiger_https=_booleen(env.get("CREDITSCORE_REQUIRE_HTTPS"), False),
        )

    # ── Production : validation stricte ──
    if not hotes:
        raise ConfigurationError(
            "CREDITSCORE_ALLOWED_HOSTS doit être défini en production "
            "(ex. api.monentreprise.cm). Sans cela, l'API accepterait n'importe quel nom d'hôte.")
    for h in hotes:
        if h == "*" or not _RE_HOTE.match(h):
            raise ConfigurationError(f"CREDITSCORE_ALLOWED_HOSTS : valeur refusée en production : {h!r}")
    for o in origines:
        if o == "*":
            raise ConfigurationError(
                "CREDITSCORE_CORS_ORIGINS ne peut pas contenir '*' en production : "
                "listez explicitement les origines web autorisées (ou laissez vide).")
        if not re.match(r"^https://[a-z0-9.-]+(:\d{1,5})?$", o, re.IGNORECASE):
            raise ConfigurationError(
                f"CREDITSCORE_CORS_ORIGINS : {o!r} refusée en production "
                f"(attendu : https://domaine, sans chemin).")
    return Parametres(
        prod=True,
        hotes_autorises=hotes,
        origines_cors=origines,
        exposer_docs=_booleen(env.get("CREDITSCORE_EXPOSE_DOCS"), False),
        exiger_https=_booleen(env.get("CREDITSCORE_REQUIRE_HTTPS"), True),
    )
