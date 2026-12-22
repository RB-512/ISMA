#!/bin/sh
# Choisit la configuration nginx au démarrage du conteneur.
#
# Exécuté par l'image nginx (répertoire /docker-entrypoint.d/) avant le serveur.
# Tant que le certificat n'existe pas, on sert en HTTP : le site reste debout et
# Let's Encrypt peut faire sa vérification. Dès que le certificat est là, on
# bascule en HTTPS. Un déploiement ne peut donc jamais casser le site, quel que
# soit l'ordre des opérations.
#
# Les trois chemins ci-dessous ont une valeur par défaut (celle du conteneur) et
# peuvent être surchargés : c'est ce qui permet de tester ce script hors Docker,
# voir tests/test_deploiement/test_nginx_https.py
set -e

ISMA_SOURCES="${ISMA_SOURCES:-/etc/nginx/isma}"
ISMA_CIBLE="${ISMA_CIBLE:-/etc/nginx/conf.d/default.conf}"
ISMA_LETSENCRYPT="${ISMA_LETSENCRYPT:-/etc/letsencrypt}"

CERT="${ISMA_LETSENCRYPT}/live/${DOMAIN}/fullchain.pem"

if [ -n "${DOMAIN}" ] && [ -f "$CERT" ]; then
    # Le template ne contient qu'une seule variable, ${DOMAIN}, remplacée ici.
    sed "s|\${DOMAIN}|${DOMAIN}|g" "${ISMA_SOURCES}/https.conf.template" > "$ISMA_CIBLE"
    echo "[isma] certificat trouvé : site servi en HTTPS pour ${DOMAIN}"
else
    cp "${ISMA_SOURCES}/http.conf" "$ISMA_CIBLE"
    if [ -z "${DOMAIN}" ]; then
        echo "[isma] DOMAIN non renseigné : site servi en HTTP seul"
    else
        echo "[isma] certificat absent pour ${DOMAIN} : site servi en HTTP seul"
    fi
fi
