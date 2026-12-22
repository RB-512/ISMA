#!/bin/bash
# Active HTTPS sur le serveur de production.
#
# À lancer UNE SEULE FOIS, en SSH sur le VPS :
#     cd /opt/bdc-peinture/bdc-peinture && bash scripts/activer_https.sh
#
# Le script demande le nom de domaine, obtient le certificat Let's Encrypt,
# puis bascule nginx et Django en HTTPS. Il peut être relancé sans risque.
# Explications pas à pas : docs/https.md

set -euo pipefail

APP_DIR="/opt/bdc-peinture/bdc-peinture"
cd "$APP_DIR"

COMPOSE="docker compose -f docker-compose.prod.yml"

if [ ! -f .env ]; then
    echo "ERREUR : fichier .env introuvable dans $APP_DIR" >&2
    exit 1
fi

# Remplace (ou ajoute) une ligne CLE=valeur dans .env, sans toucher au reste.
maj_env() {
    local cle="$1" valeur="$2"
    if grep -q "^${cle}=" .env; then
        sed -i "s|^${cle}=.*|${cle}=${valeur}|" .env
    else
        printf '%s=%s\n' "$cle" "$valeur" >> .env
    fi
}

echo "=== 1. Nom de domaine ==="
DOMAINE="${1:-}"
if [ -z "$DOMAINE" ]; then
    DOMAINE=$(grep '^DOMAIN=' .env 2>/dev/null | cut -d= -f2- || true)
fi
if [ -z "$DOMAINE" ]; then
    read -r -p "Nom de domaine du site (ex : 51-83-197-18.sslip.io) : " DOMAINE
fi
echo "Domaine retenu : $DOMAINE"

echo "=== 2. Vérification que le domaine pointe bien vers ce serveur ==="
IP_SERVEUR=$(curl -fsS --max-time 10 https://api.ipify.org || true)
IP_DOMAINE=$(getent hosts "$DOMAINE" | awk '{print $1}' | head -1 || true)
echo "  IP de ce serveur : ${IP_SERVEUR:-inconnue}"
echo "  IP du domaine    : ${IP_DOMAINE:-aucune}"
if [ -z "$IP_DOMAINE" ]; then
    echo "ERREUR : le domaine ne résout vers aucune adresse. Vérifiez l'enregistrement DNS." >&2
    exit 1
fi
if [ -n "$IP_SERVEUR" ] && [ "$IP_DOMAINE" != "$IP_SERVEUR" ]; then
    echo "ERREUR : le domaine pointe vers $IP_DOMAINE, pas vers ce serveur ($IP_SERVEUR)." >&2
    echo "Let's Encrypt refuserait le certificat. Corrigez le DNS puis relancez." >&2
    exit 1
fi
echo "  → le domaine pointe bien ici."

echo "=== 3. Adresse e-mail pour Let's Encrypt ==="
echo "    (sert uniquement à vous prévenir si un renouvellement échoue)"
COURRIEL=$(grep '^LETSENCRYPT_EMAIL=' .env 2>/dev/null | cut -d= -f2- || true)
if [ -z "$COURRIEL" ]; then
    read -r -p "Votre e-mail (laisser vide pour ne pas en donner) : " COURRIEL
fi
if [ -n "$COURRIEL" ]; then
    OPTION_MAIL=(--email "$COURRIEL" --no-eff-email)
    maj_env LETSENCRYPT_EMAIL "$COURRIEL"
else
    OPTION_MAIL=(--register-unsafely-without-email)
fi

echo "=== 4. Port 443 ==="
# Sans cette ouverture, le site resterait injoignable en HTTPS une fois basculé.
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
    if ufw status | grep -q "443"; then
        echo "  le pare-feu autorise déjà le port 443"
    else
        echo "  ouverture du port 443 dans le pare-feu (ufw)"
        ufw allow 443/tcp
    fi
else
    echo "  pas de pare-feu ufw actif : rien à ouvrir"
fi

echo "=== 5. Site en HTTP, le temps de la vérification ==="
# Sans certificat, nginx sert en HTTP et laisse passer la vérification
# Let's Encrypt (/.well-known/acme-challenge/). On s'assure qu'il tourne.
maj_env DOMAIN "$DOMAINE"
$COMPOSE up -d nginx web db
sleep 5

echo "=== 6. Demande du certificat ==="
$COMPOSE run --rm --entrypoint certbot certbot certonly \
    --webroot \
    --webroot-path=/var/www/certbot \
    --agree-tos \
    --non-interactive \
    "${OPTION_MAIL[@]}" \
    -d "$DOMAINE"

echo "=== 7. Bascule du site en HTTPS ==="
maj_env DJANGO_SETTINGS_MODULE config.settings.prod
maj_env ALLOWED_HOSTS "$DOMAINE"
maj_env CSRF_TRUSTED_ORIGINS "https://$DOMAINE"
$COMPOSE up -d

echo "=== 8. Vérification ==="
sleep 8
echo -n "  HTTPS      : "
curl -fsS -o /dev/null -w '%{http_code}\n' "https://$DOMAINE/accounts/login/"
echo -n "  Redirection depuis HTTP : "
curl -fsS -o /dev/null -w '%{http_code} vers %{redirect_url}\n' "http://$DOMAINE/accounts/login/"

echo ""
echo "=== Terminé ==="
echo "Le site est accessible sur : https://$DOMAINE"
echo "Le certificat se renouvellera tout seul (conteneur certbot)."
