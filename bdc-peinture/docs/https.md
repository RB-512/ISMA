# Passer le site en HTTPS

## Pourquoi

Sans HTTPS, tout ce qui circule entre le navigateur et le serveur passe **en
clair** : le mot de passe tapé sur l'écran de connexion, et le cookie de
session qui prouve ensuite qui vous êtes. N'importe qui partageant le réseau
(un wifi de chantier, une box mal protégée, un opérateur) peut le lire et
prendre la main sur le compte.

HTTPS chiffre cette conversation. Le certificat est gratuit, délivré par
Let's Encrypt, et se renouvelle tout seul.

## Le principe, en deux phrases

Un certificat ne peut être délivré que pour un **nom de domaine**, jamais pour
une adresse IP nue. Let's Encrypt vérifie que le serveur est bien celui du
domaine en déposant un fichier sur le site et en allant le relire — c'est pour
cela que le site doit rester accessible en HTTP pendant l'opération.

## Le nom de domaine

Deux possibilités :

- **Un vrai domaine** (`isma.mon-entreprise.fr`) : créer chez l'hébergeur du
  domaine un enregistrement `A` pointant vers l'adresse IP du serveur.
- **Une adresse technique gratuite** : `51-83-197-18.sslip.io`. Le service
  public sslip.io renvoie automatiquement vers l'IP contenue dans le nom. Rien
  à acheter, rien à configurer. L'adresse est moins jolie, mais le HTTPS est
  tout aussi valable, et on pourra brancher un vrai domaine plus tard sans
  rien refaire.

## La mise en place

Une seule commande, à lancer sur le serveur :

```bash
ssh root@51.83.197.18
cd /opt/bdc-peinture/bdc-peinture
git pull
bash scripts/activer_https.sh
```

Le script demande le nom de domaine, puis :

1. vérifie que le domaine pointe bien vers ce serveur (sinon il s'arrête : une
   demande de certificat refusée compte dans les quotas de Let's Encrypt) ;
2. demande le certificat ;
3. bascule nginx en HTTPS et Django sur `config.settings.prod` (redirection
   forcée vers HTTPS, cookies marqués « sécurisés », HSTS) ;
4. vérifie que le site répond bien en HTTPS et que l'adresse en `http://`
   redirige.

## Ce qui a été prévu pour que rien ne casse

Le site ne peut pas tomber à cause d'un déploiement mal ordonné : au démarrage
du conteneur, `nginx/choisir-conf.sh` regarde si le certificat existe.

- Pas de certificat → le site est servi en HTTP, et la vérification
  Let's Encrypt reste ouverte.
- Certificat présent → le site passe en HTTPS, et tout `http://` est redirigé.

C'est aussi ce qui permet de déployer du code normalement avant même d'avoir
demandé le certificat.

## Le renouvellement

Un certificat Let's Encrypt vaut 90 jours. Le conteneur `certbot` tente un
renouvellement toutes les 12 heures ; il n'agit qu'à partir de 30 jours avant
l'échéance. nginx recharge sa configuration toutes les 6 heures, sinon il
continuerait de présenter l'ancien certificat après un renouvellement.

Rien à faire, donc, mais pour vérifier un jour :

```bash
docker compose -f docker-compose.prod.yml run --rm --entrypoint certbot certbot certificates
```

## En cas de souci

| Symptôme | Cause la plus fréquente |
| --- | --- |
| Le script s'arrête à l'étape 2 | Le domaine ne pointe pas (encore) vers le serveur. Un changement DNS peut mettre quelques heures. |
| « too many failed authorizations » | Trop de tentatives refusées sur ce domaine. Let's Encrypt impose une pause ; attendre une heure. |
| Le navigateur affiche une erreur de certificat | L'adresse utilisée n'est pas celle du certificat (par exemple l'IP au lieu du domaine). |
| Le site répond en HTTP mais pas en HTTPS | Le port 443 est fermé. Le script ouvre celui du serveur (ufw), mais pas un pare-feu réseau activé chez l'hébergeur (OVH : rubrique « Firewall Network »). |
| Boucle de redirection | `DJANGO_SETTINGS_MODULE` est sur `config.settings.prod` alors que nginx sert encore en HTTP. Remettre `config.settings.prod_nossl` dans `.env`. |

## Revenir en arrière

```bash
cd /opt/bdc-peinture/bdc-peinture
sed -i 's|^DJANGO_SETTINGS_MODULE=.*|DJANGO_SETTINGS_MODULE=config.settings.prod_nossl|' .env
sed -i 's|^DOMAIN=.*|DOMAIN=|' .env
docker compose -f docker-compose.prod.yml up -d
```

Le site repart en HTTP ; le certificat est conservé pour plus tard.
