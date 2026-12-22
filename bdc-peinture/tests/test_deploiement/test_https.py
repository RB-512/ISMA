"""
Configuration HTTPS du serveur de production.

Sans certificat, tout circule en clair : mots de passe de connexion et cookies
de session compris. Ces tests vérifient la configuration livrée au serveur,
que l'on ne peut pas exécuter ici (ni nginx ni Docker dans l'environnement de
test). Ils ne remplacent pas la vérification sur le serveur, mais ils
attrapent les fautes les plus coûteuses : un chemin erroné, une règle de
sécurité oubliée dans l'une des deux configurations, un aiguillage inversé.
"""

import os
import shutil
import subprocess
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[2]
NGINX = RACINE / "nginx"


def _lire(nom):
    return (NGINX / nom).read_text(encoding="utf-8")


# ─── Règles communes aux deux configurations ─────────────────────────────────


class TestReglesCommunes:
    def test_les_dossiers_sensibles_sont_refuses(self):
        """Les PDF de bons contiennent des données de locataires."""
        conf = _lire("commun.conf")

        for bloc in ("location /media/bdc/", "location /media/tmp/"):
            debut = conf.index(bloc)
            assert "return 404;" in conf[debut : debut + 120]

    def test_les_refus_precedent_la_regle_generale(self):
        conf = _lire("commun.conf")

        assert conf.index("location /media/bdc/") < conf.index("location /media/ {")

    def test_les_deux_configurations_incluent_les_regles_communes(self):
        """Sans cet include, la configuration HTTPS servirait les PDF en clair."""
        for nom in ("http.conf", "https.conf.template"):
            assert "include /etc/nginx/isma/commun.conf;" in _lire(nom)

    def test_le_protocole_est_transmis_a_django(self):
        """Sans cet en-tête, Django se croit en HTTP et boucle sur ses redirections."""
        assert "proxy_set_header X-Forwarded-Proto $scheme;" in _lire("commun.conf")


# ─── Configuration HTTPS ─────────────────────────────────────────────────────


class TestConfigurationHttps:
    def test_le_port_80_renvoie_vers_https(self):
        conf = _lire("https.conf.template")

        assert "return 301 https://${DOMAIN}$request_uri;" in conf

    def test_la_verification_letsencrypt_reste_ouverte(self):
        """Nécessaire aux renouvellements : sans elle, le certificat expire."""
        for nom in ("http.conf", "https.conf.template"):
            assert "location /.well-known/acme-challenge/" in _lire(nom)

    def test_les_certificats_sont_cherches_au_bon_endroit(self):
        conf = _lire("https.conf.template")

        assert "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" in conf
        assert "/etc/letsencrypt/live/${DOMAIN}/privkey.pem" in conf

    def test_seules_les_versions_sures_de_tls_sont_acceptees(self):
        assert "ssl_protocols TLSv1.2 TLSv1.3;" in _lire("https.conf.template")


# ─── Aiguillage au démarrage du conteneur ────────────────────────────────────


class TestAiguillage:
    """Le script est exécuté pour de vrai, sur un faux arbre de fichiers."""

    def _executer(self, tmp_path, domaine, avec_certificat):
        sources = tmp_path / "isma"
        shutil.copytree(NGINX, sources)
        letsencrypt = tmp_path / "letsencrypt"
        if avec_certificat:
            dossier = letsencrypt / "live" / domaine
            dossier.mkdir(parents=True)
            (dossier / "fullchain.pem").write_text("faux certificat")
        cible = tmp_path / "default.conf"

        resultat = subprocess.run(
            ["sh", str(NGINX / "choisir-conf.sh")],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "DOMAIN": domaine,
                "ISMA_SOURCES": str(sources),
                "ISMA_CIBLE": str(cible),
                "ISMA_LETSENCRYPT": str(letsencrypt),
            },
            check=True,
        )
        return cible.read_text(encoding="utf-8"), resultat.stdout

    def test_sans_certificat_le_site_reste_servi_en_http(self, tmp_path):
        """Un déploiement ne doit jamais faire tomber le site."""
        conf, journal = self._executer(tmp_path, "exemple.test", avec_certificat=False)

        assert "listen 80;" in conf
        assert "ssl_certificate" not in conf
        assert "HTTP seul" in journal

    def test_sans_domaine_le_site_reste_servi_en_http(self, tmp_path):
        conf, journal = self._executer(tmp_path, "", avec_certificat=False)

        assert "ssl_certificate" not in conf
        assert "DOMAIN non renseigné" in journal

    def test_avec_certificat_le_site_passe_en_https(self, tmp_path):
        conf, journal = self._executer(tmp_path, "exemple.test", avec_certificat=True)

        assert "listen 443 ssl;" in conf
        assert "/etc/letsencrypt/live/exemple.test/fullchain.pem" in conf
        assert "HTTPS" in journal

    def test_le_domaine_est_entierement_remplace(self, tmp_path):
        """Un ${DOMAIN} oublié empêcherait nginx de démarrer."""
        conf, _ = self._executer(tmp_path, "exemple.test", avec_certificat=True)

        assert "${DOMAIN}" not in conf


# ─── Composition Docker ──────────────────────────────────────────────────────


class TestCompose:
    def _compose(self):
        return yaml.safe_load((RACINE / "docker-compose.prod.yml").read_text(encoding="utf-8"))

    def test_le_port_https_est_ouvert(self):
        assert "443:443" in self._compose()["services"]["nginx"]["ports"]

    def test_nginx_voit_les_certificats_en_lecture_seule(self):
        volumes = self._compose()["services"]["nginx"]["volumes"]

        assert "letsencrypt_data:/etc/letsencrypt:ro" in volumes

    def test_le_renouvellement_est_automatique(self):
        certbot = self._compose()["services"]["certbot"]

        assert "certbot renew" in certbot["entrypoint"]
        assert certbot["restart"] == "unless-stopped"

    def test_le_reglage_django_est_modifiable_sans_toucher_au_fichier(self):
        """activer_https.sh bascule sur config.settings.prod via .env."""
        web = self._compose()["services"]["web"]

        assert web["environment"]["DJANGO_SETTINGS_MODULE"].startswith("${DJANGO_SETTINGS_MODULE")

    def test_nginx_recharge_sa_configuration_periodiquement(self):
        """Sans cela, l'ancien certificat resterait présenté après renouvellement."""
        assert "nginx -s reload" in self._compose()["services"]["nginx"]["command"]


# ─── Réglages Django ─────────────────────────────────────────────────────────


class TestReglagesDjango:
    def _prod(self):
        return (RACINE / "config" / "settings" / "prod.py").read_text(encoding="utf-8")

    def test_le_site_force_https(self):
        assert "SECURE_SSL_REDIRECT = True" in self._prod()

    def test_les_cookies_ne_circulent_qu_en_https(self):
        conf = self._prod()

        assert "SESSION_COOKIE_SECURE = True" in conf
        assert "CSRF_COOKIE_SECURE = True" in conf

    def test_les_origines_de_formulaire_sont_configurables(self):
        """Sans cette liste, Django refuse les envois de formulaire en HTTPS."""
        assert 'config("CSRF_TRUSTED_ORIGINS"' in self._prod()
