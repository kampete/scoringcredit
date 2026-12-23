\# CreditScore AI



Application de scoring de crédit et de gestion de stock pour agents et commerçants.

Projet personnel.



\## Fonctionnalités

\- Scoring de crédit par apprentissage automatique

\- Prévision de la demande et redistribution des stocks

\- Application de bureau et API REST (FastAPI)

\- Authentification et chiffrement des données sensibles

\- 47 tests automatisés



\## Installation (Windows)

&#x20;   python -m venv .venv

&#x20;   .venv\\Scripts\\activate

&#x20;   pip install -r requirements.txt -r api/requirements-api.txt



\## Utilisation

&#x20;   python main.py

&#x20;   uvicorn api.main:app



\## Tests

&#x20;   pip install pytest httpx

&#x20;   python -m pytest tests



Les données réelles ne sont pas incluses dans ce dépôt.

