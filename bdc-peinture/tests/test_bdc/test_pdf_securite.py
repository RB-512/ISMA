"""
Service des PDF : ils ne doivent jamais être accessibles sans être connecté.

Les PDF des bons de commande contiennent le nom, le téléphone et l'adresse de
locataires. En production, nginx sert /media/ sans passer par Django : une URL
de type /media/bdc/2026/12/xxx.pdf serait lisible par n'importe qui.
"""

from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse

pytestmark = pytest.mark.django_db

PDF_MINIMAL = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

RACINE = Path(__file__).resolve().parents[2]


def _corps(reponse):
    return b"".join(reponse.streaming_content) if reponse.streaming else reponse.content


@pytest.fixture
def bdc_avec_pdf(bdc_a_traiter):
    bdc_a_traiter.pdf_original.save("bon_locataire.pdf", ContentFile(PDF_MINIMAL), save=True)
    return bdc_a_traiter


# ─── PDF d'un bon enregistré ─────────────────────────────────────────────────


class TestPdfBdc:
    def test_anonyme_renvoye_vers_la_connexion(self, client, bdc_avec_pdf):
        reponse = client.get(reverse("bdc:pdf", args=[bdc_avec_pdf.pk]))

        assert reponse.status_code == 302
        assert "/accounts/login/" in reponse["Location"]

    def test_connecte_recoit_le_pdf(self, client_secretaire, bdc_avec_pdf):
        reponse = client_secretaire.get(reverse("bdc:pdf", args=[bdc_avec_pdf.pk]))

        assert reponse.status_code == 200
        assert reponse["Content-Type"] == "application/pdf"
        assert reponse["Content-Disposition"].startswith("inline")
        assert _corps(reponse) == PDF_MINIMAL

    def test_le_chemin_reel_du_fichier_n_est_pas_expose(self, client_secretaire, bdc_avec_pdf):
        reponse = client_secretaire.get(reverse("bdc:pdf", args=[bdc_avec_pdf.pk]))

        assert "/media/" not in reponse["Content-Disposition"]
        assert reponse["X-Content-Type-Options"] == "nosniff"

    def test_affichable_dans_une_iframe_du_site(self, client_secretaire, bdc_avec_pdf):
        """L'écran de contrôle et l'écran de création affichent le PDF dans une iframe."""
        reponse = client_secretaire.get(reverse("bdc:pdf", args=[bdc_avec_pdf.pk]))

        assert reponse.get("X-Frame-Options", "SAMEORIGIN") != "DENY"

    def test_bon_sans_pdf(self, client_secretaire, bdc_a_faire):
        reponse = client_secretaire.get(reverse("bdc:pdf", args=[bdc_a_faire.pk]))

        assert reponse.status_code == 404

    def test_fichier_disparu_du_disque(self, client_secretaire, bdc_avec_pdf):
        default_storage.delete(bdc_avec_pdf.pdf_original.name)

        reponse = client_secretaire.get(reverse("bdc:pdf", args=[bdc_avec_pdf.pk]))

        assert reponse.status_code == 404

    def test_bon_inexistant(self, client_secretaire):
        assert client_secretaire.get(reverse("bdc:pdf", args=[999999])).status_code == 404


# ─── PDF en cours d'import ───────────────────────────────────────────────────


def _poser_pdf_en_session(client, chemin="tmp/essai.pdf", nom="bon_locataire.pdf"):
    default_storage.save(chemin, ContentFile(PDF_MINIMAL))
    session = client.session
    session["bdc_pdf_temp"] = chemin
    session["bdc_pdf_name"] = nom
    session.save()
    return chemin


class TestPdfImport:
    def test_anonyme_renvoye_vers_la_connexion(self, client):
        reponse = client.get(reverse("bdc:pdf_import"))

        assert reponse.status_code == 302
        assert "/accounts/login/" in reponse["Location"]

    def test_sert_le_pdf_de_sa_propre_session(self, client_secretaire):
        _poser_pdf_en_session(client_secretaire)

        reponse = client_secretaire.get(reverse("bdc:pdf_import"))

        assert reponse.status_code == 200
        assert reponse["Content-Type"] == "application/pdf"
        assert _corps(reponse) == PDF_MINIMAL

    def test_affichable_dans_une_iframe_du_site(self, client_secretaire):
        _poser_pdf_en_session(client_secretaire)

        reponse = client_secretaire.get(reverse("bdc:pdf_import"))

        assert reponse.get("X-Frame-Options", "SAMEORIGIN") != "DENY"

    def test_sans_import_en_cours(self, client_secretaire):
        assert client_secretaire.get(reverse("bdc:pdf_import")).status_code == 404

    def test_un_utilisateur_ne_voit_pas_le_brouillon_d_un_autre(self, client_secretaire, client_cdt):
        """Le chemin vient de la session, jamais de l'URL : rien à deviner."""
        _poser_pdf_en_session(client_secretaire)

        assert client_cdt.get(reverse("bdc:pdf_import")).status_code == 404

    def test_une_session_forgee_ne_sort_pas_du_dossier_tmp(self, client_secretaire, bdc_avec_pdf):
        session = client_secretaire.session
        session["bdc_pdf_temp"] = bdc_avec_pdf.pdf_original.name
        session.save()

        assert client_secretaire.get(reverse("bdc:pdf_import")).status_code == 404

    def test_une_session_forgee_ne_remonte_pas_l_arborescence(self, client_secretaire):
        session = client_secretaire.session
        session["bdc_pdf_temp"] = "tmp/../../etc/passwd"
        session.save()

        assert client_secretaire.get(reverse("bdc:pdf_import")).status_code == 404

    def test_fichier_temporaire_disparu(self, client_secretaire):
        chemin = _poser_pdf_en_session(client_secretaire)
        default_storage.delete(chemin)

        assert client_secretaire.get(reverse("bdc:pdf_import")).status_code == 404


# ─── Non-régression : plus aucune URL brute vers /media/ ─────────────────────


class TestAucuneUrlBrute:
    def test_aucun_gabarit_ne_sert_un_pdf_depuis_media(self):
        """Garde-fou : nginx sert /media/ sans authentification."""
        fautifs = [
            str(gabarit.relative_to(RACINE))
            for gabarit in (RACINE / "templates").rglob("*.html")
            if "pdf_original.url" in gabarit.read_text(encoding="utf-8")
        ]

        assert fautifs == []

    def test_nginx_refuse_les_dossiers_sensibles(self):
        """Deuxième barrière, dans la configuration du serveur.

        Les règles vivent dans commun.conf, inclus par les configurations HTTP
        et HTTPS ; tests/test_deploiement/test_https.py vérifie cette inclusion.
        """
        conf = (RACINE / "nginx" / "commun.conf").read_text(encoding="utf-8")

        for bloc in ("location /media/bdc/", "location /media/tmp/"):
            debut = conf.index(bloc)
            assert "return 404;" in conf[debut : debut + 120]
        # Les règles de refus doivent précéder la règle générale /media/
        assert conf.index("location /media/bdc/") < conf.index("location /media/ {")


# ─── Écran de création : double affichage ────────────────────────────────────


class TestEcranCreation:
    def _preparer_import(self, client, extraction_ok=True):
        _poser_pdf_en_session(client)
        session = client.session
        session["bdc_extrait"] = {"numero_bdc": "450099"} if extraction_ok else {}
        session["bdc_extraction_ok"] = extraction_ok
        session.save()

    def test_pdf_reconnu_affiche_cote_a_cote(self, client_secretaire):
        self._preparer_import(client_secretaire, extraction_ok=True)

        contenu = client_secretaire.get(reverse("bdc:nouveau")).content.decode()

        assert f'src="{reverse("bdc:pdf_import")}"' in contenu
        assert "/media/" not in contenu

    def test_pdf_non_reconnu_affiche_aussi_le_pdf(self, client_secretaire):
        """C'est là qu'il est le plus utile : tout est saisi à la main."""
        self._preparer_import(client_secretaire, extraction_ok=False)

        contenu = client_secretaire.get(reverse("bdc:nouveau")).content.decode()

        assert f'src="{reverse("bdc:pdf_import")}"' in contenu
        assert "saisie" in contenu.lower()

    def test_pdf_toujours_la_apres_une_erreur_de_saisie(self, client_secretaire):
        self._preparer_import(client_secretaire)

        contenu = client_secretaire.post(reverse("bdc:nouveau"), {"numero_bdc": ""}).content.decode()

        assert f'src="{reverse("bdc:pdf_import")}"' in contenu

    def test_import_perdu_propose_de_recommencer(self, client_secretaire):
        session = client_secretaire.session
        session["bdc_extrait"] = {}
        session["bdc_extraction_ok"] = True
        session.save()

        contenu = client_secretaire.get(reverse("bdc:nouveau")).content.decode()

        assert "n'est plus disponible" in contenu

    def test_la_fiche_pointe_vers_la_vue_protegee(self, client_secretaire, bdc_avec_pdf):
        contenu = client_secretaire.get(reverse("bdc:detail", args=[bdc_avec_pdf.pk])).content.decode()

        assert reverse("bdc:pdf", args=[bdc_avec_pdf.pk]) in contenu
        assert "/media/bdc/" not in contenu


def test_utilisateur_sans_groupe_peut_consulter_le_pdf(client, bdc_avec_pdf):
    """Tout utilisateur authentifié voit la fiche : le PDF suit la même règle."""
    User.objects.create_user(username="stagiaire", password="x")
    client.login(username="stagiaire", password="x")

    assert client.get(reverse("bdc:pdf", args=[bdc_avec_pdf.pk])).status_code == 200
