"""
Tests du module de suggestions d'amélioration.
"""

import io
import zipfile

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from apps.suggestions.forms import SuggestionForm
from apps.suggestions.models import StatutSuggestion, Suggestion

pytestmark = pytest.mark.django_db


def _image_png(nom: str = "capture.png") -> SimpleUploadedFile:
    """Petite image PNG valide, pour tester l'envoi d'une capture."""
    tampon = io.BytesIO()
    Image.new("RGB", (20, 10), color="blue").save(tampon, format="PNG")
    return SimpleUploadedFile(nom, tampon.getvalue(), content_type="image/png")


@pytest.fixture
def suggestion(utilisateur_secretaire) -> Suggestion:
    return Suggestion.objects.create(
        auteur=utilisateur_secretaire,
        message="Le bouton Enregistrer est trop bas, on le cherche.",
        page_url="/nouveau/",
    )


# ─── Modèle ──────────────────────────────────────────────────────────────────


class TestModeleSuggestion:
    def test_statut_initial(self, suggestion):
        assert suggestion.statut == StatutSuggestion.NOUVELLE

    def test_auteur_affiche_prend_le_nom_complet(self, suggestion):
        assert suggestion.auteur_affiche == "Sophie Martin"

    def test_auteur_affiche_retombe_sur_le_login(self, db):
        utilisateur = User.objects.create_user(username="sans_nom", password="x")
        suggestion = Suggestion.objects.create(auteur=utilisateur, message="Test")

        assert suggestion.auteur_affiche == "sans_nom"

    def test_lien_ecran_accepte_un_chemin_interne(self, suggestion):
        assert suggestion.lien_ecran == "/nouveau/"

    def test_lien_ecran_refuse_une_adresse_exterieure(self, suggestion):
        """Le champ vient du navigateur : il ne doit jamais renvoyer hors de l'application."""
        suggestion.page_url = "https://exemple-malveillant.test/piege"

        assert suggestion.lien_ecran == ""

    def test_tri_du_plus_recent_au_plus_ancien(self, utilisateur_secretaire):
        ancienne = Suggestion.objects.create(auteur=utilisateur_secretaire, message="1")
        recente = Suggestion.objects.create(auteur=utilisateur_secretaire, message="2")

        assert list(Suggestion.objects.all()) == [recente, ancienne]


# ─── Formulaire ──────────────────────────────────────────────────────────────


class TestFormulaire:
    def test_message_obligatoire(self):
        assert not SuggestionForm(data={"message": ""}).is_valid()

    def test_capture_facultative(self):
        assert SuggestionForm(data={"message": "Une idée"}).is_valid()

    def test_capture_trop_lourde_refusee(self):
        gros_fichier = SimpleUploadedFile("gros.png", b"x" * (5 * 1024 * 1024 + 1), content_type="image/png")

        form = SuggestionForm(data={"message": "Une idée"}, files={"capture": gros_fichier})

        assert not form.is_valid()
        assert "capture" in form.errors

    def test_url_exterieure_ignoree(self):
        form = SuggestionForm(data={"message": "Une idée", "page_url": "https://exemple.test/piege"})

        assert form.is_valid()
        assert form.cleaned_data["page_url"] == ""


# ─── Dépôt depuis le panneau flottant ────────────────────────────────────────


class TestDepot:
    def test_panneau_refuse_les_anonymes(self, client):
        reponse = client.get(reverse("suggestions:panneau"))

        assert reponse.status_code == 302

    def test_panneau_pre_remplit_l_ecran_courant(self, client_secretaire):
        reponse = client_secretaire.get(
            reverse("suggestions:panneau"),
            headers={"HX-Current-URL": "http://testserver/upload/?x=1"},
        )

        assert reponse.status_code == 200
        assert 'value="/upload/?x=1"' in reponse.content.decode()

    def test_creation_enregistre_l_auteur(self, client_secretaire, utilisateur_secretaire):
        reponse = client_secretaire.post(
            reverse("suggestions:creer"),
            {"message": "Il manque un filtre par mois.", "page_url": "/"},
        )

        assert reponse.status_code == 200
        suggestion = Suggestion.objects.get()
        assert suggestion.auteur == utilisateur_secretaire
        assert suggestion.statut == StatutSuggestion.NOUVELLE
        assert "Merci" in reponse.content.decode()

    def test_creation_avec_capture(self, client_secretaire):
        client_secretaire.post(
            reverse("suggestions:creer"),
            {"message": "Voir la capture.", "page_url": "/", "capture": _image_png()},
        )

        assert Suggestion.objects.get().capture

    def test_message_vide_renvoie_le_formulaire(self, client_secretaire):
        reponse = client_secretaire.post(reverse("suggestions:creer"), {"message": "", "page_url": "/"})

        assert reponse.status_code == 200
        assert Suggestion.objects.count() == 0
        assert "<form" in reponse.content.decode()


# ─── Liste ───────────────────────────────────────────────────────────────────


class TestListe:
    def test_la_secretaire_voit_toutes_les_suggestions(self, client_secretaire, suggestion, utilisateur_cdt):
        autre = Suggestion.objects.create(auteur=utilisateur_cdt, message="Suggestion du chef de travaux")

        contenu = client_secretaire.get(reverse("suggestions:liste")).content.decode()

        assert suggestion.message in contenu
        assert autre.message in contenu

    def test_filtre_par_statut(self, client_secretaire, suggestion, utilisateur_cdt):
        faite = Suggestion.objects.create(
            auteur=utilisateur_cdt, message="Déjà corrigé", statut=StatutSuggestion.FAITE
        )

        contenu = client_secretaire.get(reverse("suggestions:liste"), {"statut": "FAITE"}).content.decode()

        assert faite.message in contenu
        assert suggestion.message not in contenu

    def test_la_secretaire_ne_pilote_pas_l_avancement(self, client_secretaire, suggestion):
        contenu = client_secretaire.get(reverse("suggestions:liste")).content.decode()

        assert "Avancement" not in contenu

    def test_le_cdt_pilote_l_avancement(self, client_cdt, suggestion):
        contenu = client_cdt.get(reverse("suggestions:liste")).content.decode()

        assert "Avancement" in contenu


# ─── Avancement ──────────────────────────────────────────────────────────────


class TestAvancement:
    def test_le_cdt_change_le_statut(self, client_cdt, suggestion):
        reponse = client_cdt.post(
            reverse("suggestions:changer_statut", args=[suggestion.pk]),
            {"statut": "EN_COURS", "reponse": "Prévu pour janvier"},
        )

        suggestion.refresh_from_db()
        assert reponse.status_code == 200
        assert suggestion.statut == StatutSuggestion.EN_COURS
        assert suggestion.reponse == "Prévu pour janvier"

    def test_la_secretaire_n_y_a_pas_acces(self, client_secretaire, suggestion):
        reponse = client_secretaire.post(
            reverse("suggestions:changer_statut", args=[suggestion.pk]), {"statut": "FAITE"}
        )

        suggestion.refresh_from_db()
        assert reponse.status_code == 403
        assert suggestion.statut == StatutSuggestion.NOUVELLE

    def test_statut_inconnu_ignore(self, client_cdt, suggestion):
        client_cdt.post(reverse("suggestions:changer_statut", args=[suggestion.pk]), {"statut": "N_IMPORTE_QUOI"})

        suggestion.refresh_from_db()
        assert suggestion.statut == StatutSuggestion.NOUVELLE


# ─── Export pour le développement ────────────────────────────────────────────


class TestExport:
    def test_archive_contient_le_markdown_et_la_capture(self, client_secretaire, utilisateur_secretaire):
        Suggestion.objects.create(
            auteur=utilisateur_secretaire,
            message="Le total ne se reporte pas tout seul.",
            page_url="/nouveau/",
            capture=_image_png(),
        )

        reponse = client_secretaire.get(reverse("suggestions:exporter"))

        assert reponse.status_code == 200
        assert reponse["Content-Type"] == "application/zip"
        archive = zipfile.ZipFile(io.BytesIO(reponse.content))
        noms = archive.namelist()
        assert "suggestions.md" in noms
        assert any(nom.startswith("captures/") for nom in noms)
        markdown = archive.read("suggestions.md").decode()
        assert "Le total ne se reporte pas tout seul." in markdown
        assert "/nouveau/" in markdown

    def test_export_respecte_le_filtre(self, client_secretaire, utilisateur_secretaire):
        Suggestion.objects.create(auteur=utilisateur_secretaire, message="Nouvelle idée")
        Suggestion.objects.create(auteur=utilisateur_secretaire, message="Déjà faite", statut=StatutSuggestion.FAITE)

        reponse = client_secretaire.get(reverse("suggestions:exporter"), {"statut": "FAITE"})

        markdown = zipfile.ZipFile(io.BytesIO(reponse.content)).read("suggestions.md").decode()
        assert "Déjà faite" in markdown
        assert "Nouvelle idée" not in markdown

    def test_export_sans_suggestion_redirige(self, client_secretaire):
        reponse = client_secretaire.get(reverse("suggestions:exporter"))

        assert reponse.status_code == 302


# ─── Bouton flottant ─────────────────────────────────────────────────────────


class TestBoutonFlottant:
    def test_present_sur_les_ecrans_connectes(self, client_secretaire):
        contenu = client_secretaire.get(reverse("bdc:index")).content.decode()

        assert "Une idée ?" in contenu
        assert reverse("suggestions:panneau") in contenu

    def test_absent_pour_les_anonymes(self, client):
        contenu = client.get(reverse("account_login")).content.decode()

        assert "Une idée ?" not in contenu


class TestEntreeDeMenu:
    def test_lien_dans_le_menu_lateral(self, client_secretaire):
        contenu = client_secretaire.get(reverse("bdc:index")).content.decode()

        assert f'href="{reverse("suggestions:liste")}"' in contenu

    def test_pas_de_menu_pour_les_anonymes(self, client):
        contenu = client.get(reverse("account_login")).content.decode()

        assert reverse("suggestions:liste") not in contenu
