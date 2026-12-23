# Mise en production de l'API CréditScore AI (HTTPS + CORS)

```
Internet ──HTTPS:443──▶ nginx ──HTTP──▶ uvicorn (127.0.0.1:8000, invisible de l'extérieur)
   (mobile, desktop,     • certificat Let's Encrypt, TLS 1.2/1.3
    navigateur)          • HSTS, redirection 80 → 443
                         • limite de corps 30 Mo, limitation de débit par IP
```

L'API elle-même refuse de démarrer en production si la configuration est
dangereuse (domaine non déclaré, CORS `*`, clés absentes, comptes admin sans mot
de passe...). Toute la configuration passe par un fichier d'environnement.

## 0. Ce qu'il vous faut
- Un **nom de domaine** pour l'API (ex. `api.votreentreprise.cm`) dont l'enregistrement DNS `A` pointe vers l'IP du serveur.
- Un serveur Linux (Ubuntu/Debian) avec les ports **80 et 443 ouverts** et le port **8000 fermé** (`ufw allow 80,443/tcp`).

## 1. Installer l'application
```bash
sudo useradd --system --create-home --home-dir /opt/creditscore creditscore
# copier creditscore_ai/ dans /opt/creditscore/creditscore_ai (unzip du livrable)
sudo -u creditscore python3 -m venv /opt/creditscore/venv
sudo -u creditscore /opt/creditscore/venv/bin/pip install -r /opt/creditscore/creditscore_ai/api/requirements-api.txt
```

## 2. Configurer les secrets
```bash
sudo mkdir -p /etc/creditscore
sudo cp deploy/api.env.example /etc/creditscore/api.env
sudo chmod 600 /etc/creditscore/api.env && sudo chown root:root /etc/creditscore/api.env
sudo nano /etc/creditscore/api.env      # remplir chaque valeur (voir les commentaires du fichier)
```
**Base déjà existante (héritée du desktop/des versions précédentes) ?** Avant de démarrer :
```bash
cd /opt/creditscore/creditscore_ai
sudo -u creditscore /opt/creditscore/venv/bin/python reset_admin_password.py --check
sudo -u creditscore /opt/creditscore/venv/bin/python reset_admin_password.py NDAPPA     # idem aisatou, superbe
sudo -u creditscore /opt/creditscore/venv/bin/python migrate_pieces_identite.py --dry-run
```
Le démarrage est refusé tant qu'un compte garde un ancien mot de passe par défaut.

## 3. Lancer le service
```bash
sudo cp deploy/systemd/creditscore-api.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now creditscore-api
journalctl -u creditscore-api -n 30        # doit finir par "Application startup complete"
curl -H "Host: api.votreentreprise.cm" http://127.0.0.1:8000/health    # {"status":"ok"}
```
(Le `-H "Host: ..."` est nécessaire : l'API n'accepte que les noms de domaine déclarés dans `CREDITSCORE_ALLOWED_HOSTS`.)

## 4. HTTPS avec Let's Encrypt
```bash
sudo apt install nginx certbot
sudo mkdir -p /var/www/certbot
sudo cp deploy/nginx/creditscore-api.conf /etc/nginx/conf.d/creditscore-api.conf
sudo sed -i 's/api\.example\.cm/api.votreentreprise.cm/g' /etc/nginx/conf.d/creditscore-api.conf
```
Le certificat n'existe pas encore, donc nginx refuserait la partie 443. Procédure en deux temps :
1. Mettre **en commentaire tout le bloc `server { listen 443 ... }`** du fichier, puis `sudo nginx -t && sudo systemctl reload nginx`.
2. `sudo certbot certonly --webroot -w /var/www/certbot -d api.votreentreprise.cm --deploy-hook "systemctl reload nginx"`
3. Retirer les commentaires, `sudo nginx -t && sudo systemctl reload nginx`.

Le renouvellement est automatique (`systemctl list-timers | grep certbot` ; test : `sudo certbot renew --dry-run`).

## 5. Vérifier
```bash
curl -sI  http://api.votreentreprise.cm/health          # 301 vers https
curl -sI  https://api.votreentreprise.cm/health         # 200 + strict-transport-security, x-content-type-options...
curl -so /dev/null -w "%{http_code}\n" https://api.votreentreprise.cm/docs   # 404 (masqué en prod)
curl -s -H 'Content-Type: application/json' -d '{"username":"NDAPPA","password":"AncienMotDePasse1!"}' https://api.votreentreprise.cm/auth/login   # doit être refusé
```
Puis testez l'adresse sur https://www.ssllabs.com/ssltest/ (visez A ou A+).

## À savoir sur CORS
CORS est une règle **des navigateurs** : les applications mobiles natives et le
client desktop **n'y sont pas soumis** et n'ont rien à déclarer. Ne remplissez
`CREDITSCORE_CORS_ORIGINS` que si un **site web** (ex. un tableau de bord
administrateur) doit appeler l'API, avec son adresse exacte
(`https://admin.votreentreprise.cm`). Laissé vide, aucun site tiers ne peut
utiliser l'API depuis un navigateur — c'est le réglage le plus sûr.

## Ce qui a été vérifié — et ce qui ne l'a pas été
Vérifié en test sur nginx 1.24 avec un certificat auto-signé : redirection
80→443, en-têtes de sécurité et HSTS, `/docs` masqué, CORS (origine autorisée /
refusée), hôte usurpé refusé, corps de 40 Mo refusé par nginx (y compris en
transfert « chunked »), impossibilité pour un client de falsifier
`X-Forwarded-For/Proto`, limitation de débit (429), inscription avec 4 photos et
lecture d'une pièce à travers le proxy, refus de démarrage en prod sans
configuration.

**Non vérifié** (impossible sans votre serveur) : l'émission réelle du certificat
Let's Encrypt, l'unité systemd, les performances sur votre matériel. Faites le
`--dry-run` de certbot et la section 5 ci-dessus après déploiement.

## Pour aller plus loin
- **1 seul processus** (`--workers 1`) : SQLite et la limitation de débit interne sont conçus pour cela. Au-delà (charge élevée), il faudra migrer vers PostgreSQL — c'est un chantier distinct.
- **Sauvegardes** : `data/creditscore.db` **et** `data/pieces_identite/` **et** la clé `CREDITSCORE_DB_ENCRYPTION_KEY` (stockée à part). `backup_database()` ne couvre que la base.
- Le verrouillage de compte (3 essais / 15 min) permet à un tiers de bloquer un compte connu (ex. `NDAPPA`) en multipliant les mauvais essais ; la limitation nginx réduit le risque, un contrôle supplémentaire (alerte, fail2ban) est à envisager.
