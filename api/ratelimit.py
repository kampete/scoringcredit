"""
Limiteur de débit minimal, en mémoire, par adresse IP.

Protège les deux endpoints publics qui coûtent du CPU (analyse d'image) et de
l'espace disque (inscription avec 4 photos) contre un usage abusif.

Limites assumées :
  - Compteur PAR PROCESSUS : avec plusieurs workers uvicorn, chaque worker
    compte séparément. Pour une vraie production, doubler par un `limit_req`
    nginx (étape HTTPS/CORS) ou un compteur partagé (Redis).
  - Derrière un reverse proxy, lancer uvicorn avec `--proxy-headers
    --forwarded-allow-ips=<ip du proxy>`, sinon TOUS les utilisateurs
    apparaissent avec l'IP du proxy et se bloquent mutuellement.
  - Les réseaux mobiles partagent souvent une même IP publique entre de
    nombreux abonnés : les plafonds ci-dessous sont volontairement larges.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


class LimiteurDebit:
    def __init__(self, max_appels: int, fenetre_secondes: int):
        self.max_appels = max_appels
        self.fenetre = fenetre_secondes
        self._appels = defaultdict(deque)
        self._verrou = threading.Lock()

    def reinitialiser(self):
        with self._verrou:
            self._appels.clear()

    def __call__(self, request: Request):
        cle = request.client.host if request.client else "inconnu"
        maintenant = time.monotonic()
        with self._verrou:
            file = self._appels[cle]
            while file and maintenant - file[0] > self.fenetre:
                file.popleft()
            if len(file) >= self.max_appels:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Trop de requêtes. Réessayez dans quelques minutes.",
                    headers={"Retry-After": str(self.fenetre)},
                )
            file.append(maintenant)
            if len(self._appels) > 10_000:   # évite la croissance illimitée du dictionnaire
                for k in [k for k, v in self._appels.items() if not v or maintenant - v[-1] > self.fenetre]:
                    del self._appels[k]


# Inscription complète (4 photos) : 30 par heure et par IP.
limite_inscription = LimiteurDebit(max_appels=30, fenetre_secondes=3600)
# Pré-vérification d'une photo : 60 par 10 minutes et par IP.
limite_verification = LimiteurDebit(max_appels=60, fenetre_secondes=600)
