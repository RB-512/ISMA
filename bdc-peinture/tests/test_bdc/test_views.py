"""
Tests des vues BDC : upload_pdf, creer_bdc, detail_bdc.
Tests unitaires (parsers mockés) et tests d'intégration (flux complet).
"""

import io
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.messages import get_messages
from django.urls import reverse

from apps.bdc.models import (
    ActionChoices,
    BonDeCommande,
    HistoriqueAction,
    LignePrestation,
    PrixForfaitaire,
    StatutChoices,
)

# ─── Helpers ──────────────────────────────────────────────────────────────────


def _fake_pdf_file(content: bytes = b"%PDF-1.4 fake content") -> io.BytesIO:
    """Crée un faux fichier PDF en mémoire."""
    buf = io.BytesIO(content)
    buf.name = "test.pdf"
    return buf


def _mock_donnees_gdh(**overrides) -> dict:
    """Données extraites GDH simulées."""
    base = {
        "bailleur_code": "GDH",
        "numero_bdc": "450099",
        "numero_marche": "MRC-2024-001",
        "date_emission": None,
        "programme_residence": "Résidence Test",
        "adresse": "1 Rue du Test",
        "code_postal": "84000",
        "ville": "AVIGNON",
        "logement_numero": "A01",
        "logement_type": "T3",
        "logement_etage": "2",
        "logement_porte": "A",
        "objet_travaux": "Peinture complète",
        "delai_execution": None,
        "occupant_nom": "",
        "occupant_telephone": "",
        "occupant_email": "",
        "emetteur_nom": "Jean Test",
        "emetteur_telephone": "0490123456",
        "montant_ht": Decimal("1000.00"),
        "montant_tva": Decimal("100.00"),
        "montant_ttc": Decimal("1100.00"),
        "lignes_prestation": [
            {
                "designation": "Peinture murs",
                "quantite": Decimal("20.00"),
                "unite": "m²",
                "prix_unitaire": Decimal("10.00"),
                "montant": Decimal("200.00"),
            },
        ],
    }
    base.update(overrides)
    return base


# ─── Tests upload_pdf ─────────────────────────────────────────────────────────


class TestUploadPDF:
    def test_get_affiche_formulaire(self, client, utilisateur_secretaire):
        client.force_login(utilisateur_secretaire)
        response = client.get(reverse("bdc:upload"))
        assert response.status_code == 200
        assert b"pdf_file" in response.content

    def test_acces_non_authentifie_redirige(self, client):
        response = client.get(reverse("bdc:upload"))
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_cdt_can_access_upload(self, client, utilisateur_cdt):
        client.force_login(utilisateur_cdt)
        response = client.get(reverse("bdc:upload"))
        assert response.status_code == 200

    def test_post_sans_fichier_affiche_erreur(self, client, utilisateur_secretaire):
        client.force_login(utilisateur_secretaire)
        response = client.post(reverse("bdc:upload"), {})
        assert response.status_code == 200
        msgs = list(get_messages(response.wsgi_request))
        assert any("sélectionner" in str(m) for m in msgs)

    def test_post_fichier_non_pdf_affiche_erreur(self, client, utilisateur_secretaire):
        client.force_login(utilisateur_secretaire)
        fake_word = io.BytesIO(b"PK\x03\x04 fake docx")
        fake_word.name = "document.docx"
        response = client.post(reverse("bdc:upload"), {"pdf_file": fake_word})
        assert response.status_code == 200
        msgs = list(get_messages(response.wsgi_request))
        assert any("PDF" in str(m) for m in msgs)

    @patch("apps.bdc.views.detecter_parser")
    @patch("apps.bdc.views.default_storage")
    def test_post_pdf_inconnu_redirige_vers_saisie_manuelle(
        self, mock_storage, mock_detect, client, utilisateur_secretaire
    ):
        """PDF non reconnu : pas d'erreur bloquante, on bascule sur la saisie à la main."""
        from apps.pdf_extraction.detector import PDFTypeInconnu

        mock_detect.side_effect = PDFTypeInconnu(
            "Type de PDF non reconnu pour 'test.pdf'. Formats supportés : GDH, ERILIA"
        )
        mock_storage.save.return_value = "tmp/fake-uuid.pdf"
        client.force_login(utilisateur_secretaire)
        pdf = _fake_pdf_file()
        response = client.post(reverse("bdc:upload"), {"pdf_file": pdf})

        assert response.status_code == 302
        assert response.url == reverse("bdc:nouveau")
        session = client.session
        assert session["bdc_extrait"] == {}
        assert session["bdc_extraction_ok"] is False
        assert "non reconnu" in session["bdc_extraction_motif"]
        msgs = list(get_messages(response.wsgi_request))
        assert any("saisissez le bon à la main" in str(m) for m in msgs)

    @patch("apps.bdc.views.detecter_parser")
    @patch("apps.bdc.views.default_storage")
    def test_post_pdf_inconnu_conserve_le_pdf(self, mock_storage, mock_detect, client, utilisateur_secretaire):
        """Le PDF non reconnu est tout de même stocké pour être joint au bon."""
        from apps.pdf_extraction.detector import PDFTypeInconnu

        mock_detect.side_effect = PDFTypeInconnu("Type de PDF non reconnu")
        mock_storage.save.return_value = "tmp/fake-uuid.pdf"
        client.force_login(utilisateur_secretaire)
        client.post(reverse("bdc:upload"), {"pdf_file": _fake_pdf_file()})

        assert mock_storage.save.called
        assert client.session["bdc_pdf_name"] == "test.pdf"

    @patch("apps.bdc.views.detecter_parser")
    @patch("apps.bdc.views.default_storage")
    def test_post_pdf_valide_gdh_redirige(
        self, mock_storage, mock_detect, client, utilisateur_secretaire, bailleur_gdh
    ):
        mock_parser = MagicMock()
        mock_parser.extraire.return_value = _mock_donnees_gdh()
        mock_detect.return_value = mock_parser
        mock_storage.save.return_value = "tmp/fake-uuid.pdf"

        client.force_login(utilisateur_secretaire)
        pdf = _fake_pdf_file()
        response = client.post(reverse("bdc:upload"), {"pdf_file": pdf})

        assert response.status_code == 302
        assert response.url == reverse("bdc:nouveau")
        # La session contient les données extraites
        session = client.session
        assert "bdc_extrait" in session
        assert session["bdc_extrait"]["numero_bdc"] == "450099"

    @patch("apps.bdc.views.detecter_parser")
    @patch("apps.bdc.views.default_storage")
    def test_post_exception_generique_bascule_en_saisie_manuelle(
        self, mock_storage, mock_detect, client, utilisateur_secretaire
    ):
        """PDF illisible : on bascule sur la saisie à la main plutôt que de refuser le fichier."""
        mock_detect.side_effect = Exception("pdfplumber crash")
        mock_storage.save.return_value = "tmp/fake-uuid.pdf"
        client.force_login(utilisateur_secretaire)
        response = client.post(reverse("bdc:upload"), {"pdf_file": _fake_pdf_file()})

        assert response.status_code == 302
        assert response.url == reverse("bdc:nouveau")
        assert client.session["bdc_extraction_ok"] is False
        assert "corrompu" in client.session["bdc_extraction_motif"]


# ─── Tests creer_bdc ──────────────────────────────────────────────────────────


class TestCreerBDC:
    def _set_session(self, client, numero_bdc="NOUVEAU-001", bailleur_code="GDH", extraction_ok=True, **extra):
        """Met les données extraites en session pour simuler un import PDF réussi."""
        session = client.session
        session["bdc_extrait"] = {
            "bailleur_code": bailleur_code,
            "numero_bdc": numero_bdc,
            "adresse": "2 Rue des Tests",
            "lignes_prestation": [],
            **extra,
        }
        session["bdc_extraction_ok"] = extraction_ok
        session.save()

    def _set_session_manuelle(self, client, motif="Type de PDF non reconnu"):
        """Simule un PDF importé mais non reconnu : formulaire vierge, saisie à la main."""
        session = client.session
        session["bdc_extrait"] = {}
        session["bdc_extraction_ok"] = False
        session["bdc_extraction_motif"] = motif
        session["bdc_pdf_name"] = "bon_inconnu.pdf"
        session.save()

    def _payload(self, bailleur, numero_bdc="NOUVEAU-001", **extra):
        """Données POST minimales du formulaire de création."""
        data = {
            "numero_bdc": numero_bdc,
            "bailleur": str(bailleur.pk),
            "adresse": "2 Rue des Tests",
        }
        data.update(extra)
        return data

    # ── GET ──────────────────────────────────────────────────────────────────

    def test_get_sans_session_redirige_vers_upload(self, client, utilisateur_secretaire):
        client.force_login(utilisateur_secretaire)
        response = client.get(reverse("bdc:nouveau"))
        assert response.status_code == 302
        assert response.url == reverse("bdc:upload")

    def test_get_avec_session_affiche_formulaire_prerempli(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="450099", adresse="1 Rue du Test")
        response = client.get(reverse("bdc:nouveau"))
        contenu = response.content.decode()

        assert response.status_code == 200
        # Les données extraites sont dans des champs modifiables, pas en lecture seule
        assert 'name="numero_bdc"' in contenu
        assert 'value="450099"' in contenu
        assert 'name="adresse"' in contenu
        assert "Enregistrer" in contenu

    def test_get_preselectionne_le_bailleur_extrait(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client)
        response = client.get(reverse("bdc:nouveau"))
        assert f'value="{bailleur_gdh.pk}" selected' in response.content.decode()

    def test_get_bailleur_inconnu_averti_sans_bloquer(self, client, utilisateur_secretaire, bailleur_gdh):
        """Un code bailleur absent de la base n'empêche plus d'arriver sur le formulaire."""
        client.force_login(utilisateur_secretaire)
        self._set_session(client, bailleur_code="INCONNU")
        response = client.get(reverse("bdc:nouveau"))

        assert response.status_code == 200
        msgs = list(get_messages(response.wsgi_request))
        assert any("introuvable" in str(m) for m in msgs)

    def test_get_pdf_non_reconnu_affiche_saisie_manuelle(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session_manuelle(client)
        response = client.get(reverse("bdc:nouveau"))
        contenu = response.content.decode()

        assert response.status_code == 200
        assert "saisie" in contenu.lower()
        assert 'name="numero_bdc"' in contenu
        assert "bon_inconnu.pdf" in contenu

    def test_cdt_can_access_nouveau(self, client, utilisateur_cdt):
        client.force_login(utilisateur_cdt)
        response = client.get(reverse("bdc:nouveau"))
        assert response.status_code == 302

    # ── POST ─────────────────────────────────────────────────────────────────

    def test_post_doublon_affiche_erreur(self, client, utilisateur_secretaire, bdc_a_traiter, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc=bdc_a_traiter.numero_bdc)
        response = client.post(
            reverse("bdc:nouveau"),
            self._payload(bailleur_gdh, numero_bdc=bdc_a_traiter.numero_bdc),
        )
        assert response.status_code == 200
        assert BonDeCommande.objects.filter(numero_bdc=bdc_a_traiter.numero_bdc).count() == 1
        assert "existe déjà" in response.content.decode()

    def test_post_champs_obligatoires_manquants_affiche_erreurs(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client)
        response = client.post(reverse("bdc:nouveau"), {"numero_bdc": "", "bailleur": "", "adresse": ""})

        assert response.status_code == 200
        assert BonDeCommande.objects.count() == 0
        assert "obligatoire" in response.content.decode()

    def test_post_cree_bdc_a_traiter(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client)
        response = client.post(reverse("bdc:nouveau"), self._payload(bailleur_gdh))

        assert response.status_code == 302
        bdc = BonDeCommande.objects.get(numero_bdc="NOUVEAU-001")
        assert bdc.statut == StatutChoices.A_TRAITER
        assert bdc.cree_par == utilisateur_secretaire
        assert bdc.bailleur == bailleur_gdh

    def test_post_enregistre_les_corrections_de_la_secretaire(self, client, utilisateur_secretaire, bailleur_gdh):
        """La valeur saisie dans le formulaire prime sur celle extraite du PDF."""
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="NOUVEAU-002", adresse="Adresse mal lue par le parser")
        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_gdh,
                numero_bdc="NOUVEAU-002",
                adresse="12 Avenue Corrigée",
                ville="AVIGNON",
                code_postal="84000",
                montant_ht="1250.50",
            ),
        )

        bdc = BonDeCommande.objects.get(numero_bdc="NOUVEAU-002")
        assert bdc.adresse == "12 Avenue Corrigée"
        assert bdc.ville == "AVIGNON"
        assert bdc.code_postal == "84000"
        assert bdc.montant_ht == Decimal("1250.50")

    def test_post_saisie_manuelle_sans_extraction(self, client, utilisateur_secretaire, bailleur_erilia):
        """Bon non reconnu : tout est saisi à la main, le BDC est créé normalement."""
        client.force_login(utilisateur_secretaire)
        self._set_session_manuelle(client)
        response = client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_erilia,
                numero_bdc="MANUEL-001",
                adresse="3 Rue Saisie Libre",
                objet_travaux="Remise en peinture complète",
                montant_ht="900.00",
            ),
        )

        assert response.status_code == 302
        bdc = BonDeCommande.objects.get(numero_bdc="MANUEL-001")
        assert bdc.bailleur == bailleur_erilia
        assert bdc.objet_travaux == "Remise en peinture complète"
        assert bdc.statut == StatutChoices.A_TRAITER

    def test_post_cree_historique_creation(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="NOUVEAU-003")
        client.post(reverse("bdc:nouveau"), self._payload(bailleur_gdh, numero_bdc="NOUVEAU-003"))

        bdc = BonDeCommande.objects.get(numero_bdc="NOUVEAU-003")
        assert HistoriqueAction.objects.filter(
            bdc=bdc,
            action=ActionChoices.CREATION,
            utilisateur=utilisateur_secretaire,
        ).exists()

    @patch("apps.bdc.views.default_storage")
    def test_post_cree_lignes_prestation_du_formulaire(
        self, mock_storage, client, utilisateur_secretaire, bailleur_gdh
    ):
        """Le tableau du formulaire (pré-rempli par le PDF) est la source des lignes créées."""
        mock_storage.exists.return_value = False  # Pas de PDF temp

        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="NOUVEAU-004")
        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_gdh,
                numero_bdc="NOUVEAU-004",
                prestation_0_reference="PS1402",
                prestation_0_designation="Peinture murs",
                prestation_0_unite="m²",
                prestation_0_quantite="20",
                prestation_0_prix_unitaire="10",
                prestation_0_montant="200",
            ),
        )

        bdc = BonDeCommande.objects.get(numero_bdc="NOUVEAU-004")
        lignes = LignePrestation.objects.filter(bdc=bdc)
        assert lignes.count() == 1
        assert lignes.first().designation == "Peinture murs"
        assert lignes.first().reference == "PS1402"

    # ── Lignes de prestation ────────────────────────────────────────────────

    def test_post_enregistre_les_lignes_saisies(self, client, utilisateur_secretaire, bailleur_erilia):
        """La secrétaire saisit référence, désignation, unité, quantité, PU et total."""
        client.force_login(utilisateur_secretaire)
        self._set_session_manuelle(client)
        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_erilia,
                numero_bdc="MANUEL-LIGNES",
                prestation_0_reference="PP4-31",
                prestation_0_designation="Peinture finition A sur murs",
                prestation_0_unite="FOR",
                prestation_0_quantite="2",
                prestation_0_prix_unitaire="180.27",
                prestation_0_montant="360.54",
                prestation_1_reference="PP4-43",
                prestation_1_designation="Peinture plafonds T3",
                prestation_1_unite="FOR",
                prestation_1_quantite="1",
                prestation_1_prix_unitaire="578.03",
                prestation_1_montant="578.03",
            ),
        )

        bdc = BonDeCommande.objects.get(numero_bdc="MANUEL-LIGNES")
        lignes = list(bdc.lignes_prestation.order_by("ordre"))
        assert len(lignes) == 2
        assert lignes[0].reference == "PP4-31"
        assert lignes[0].designation == "Peinture finition A sur murs"
        assert lignes[0].unite == "FOR"
        assert lignes[0].quantite == Decimal("2.00")
        assert lignes[0].prix_unitaire == Decimal("180.27")
        assert lignes[0].montant == Decimal("360.54")
        assert lignes[1].reference == "PP4-43"
        assert lignes[1].ordre == 1

    def test_post_ignore_les_lignes_vides(self, client, utilisateur_secretaire, bailleur_gdh):
        """Les lignes laissées vides dans le tableau ne créent pas de prestation."""
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="LIGNES-VIDES")
        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_gdh,
                numero_bdc="LIGNES-VIDES",
                prestation_0_reference="PS1402",
                prestation_0_designation="Préparation et mise en peinture",
                prestation_0_quantite="15",
                prestation_0_prix_unitaire="11.19",
                prestation_0_montant="167.85",
                prestation_1_reference="",
                prestation_1_designation="",
                prestation_1_quantite="",
                prestation_1_prix_unitaire="",
                prestation_1_montant="",
            ),
        )

        bdc = BonDeCommande.objects.get(numero_bdc="LIGNES-VIDES")
        assert bdc.lignes_prestation.count() == 1

    def test_post_calcule_le_montant_absent(self, client, utilisateur_secretaire, bailleur_gdh):
        """Sans total saisi, le montant de la ligne vaut quantité × prix unitaire."""
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="LIGNES-CALCUL")
        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_gdh,
                numero_bdc="LIGNES-CALCUL",
                prestation_0_designation="Peinture murs",
                prestation_0_unite="m²",
                prestation_0_quantite="12",
                prestation_0_prix_unitaire="10.50",
                prestation_0_montant="",
            ),
        )

        ligne = BonDeCommande.objects.get(numero_bdc="LIGNES-CALCUL").lignes_prestation.first()
        assert ligne.montant == Decimal("126.00")

    def test_post_accepte_la_virgule_decimale(self, client, utilisateur_secretaire, bailleur_gdh):
        """Un prix saisi à la française (11,19) est correctement enregistré."""
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="LIGNES-VIRGULE")
        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_gdh,
                numero_bdc="LIGNES-VIRGULE",
                prestation_0_designation="Peinture murs",
                prestation_0_quantite="15",
                prestation_0_prix_unitaire="11,19",
                prestation_0_montant="",
            ),
        )

        ligne = BonDeCommande.objects.get(numero_bdc="LIGNES-VIRGULE").lignes_prestation.get()
        assert ligne.prix_unitaire == Decimal("11.19")
        assert ligne.montant == Decimal("167.85")

    def test_post_corrige_une_ligne_extraite(self, client, utilisateur_secretaire, bailleur_gdh):
        """La ligne envoyée par le formulaire prime sur celle extraite du PDF."""
        client.force_login(utilisateur_secretaire)
        session = client.session
        session["bdc_extrait"] = {
            "bailleur_code": "GDH",
            "numero_bdc": "LIGNES-CORRIGEES",
            "adresse": "5 Rue des Tests",
            "lignes_prestation": [
                {
                    "code": "PS1402",
                    "designation": "Designation mal lue",
                    "quantite": "20.00",
                    "unite": "m²",
                    "prix_unitaire": "10.00",
                    "montant_ht": "200.00",
                },
            ],
        }
        session["bdc_extraction_ok"] = True
        session.save()

        client.post(
            reverse("bdc:nouveau"),
            self._payload(
                bailleur_gdh,
                numero_bdc="LIGNES-CORRIGEES",
                prestation_0_reference="PS1402",
                prestation_0_designation="Préparation et mise en peinture",
                prestation_0_unite="m²",
                prestation_0_quantite="15",
                prestation_0_prix_unitaire="11.19",
                prestation_0_montant="167.85",
            ),
        )

        ligne = BonDeCommande.objects.get(numero_bdc="LIGNES-CORRIGEES").lignes_prestation.get()
        assert ligne.designation == "Préparation et mise en peinture"
        assert ligne.quantite == Decimal("15.00")

    def test_get_affiche_les_lignes_extraites_dans_le_tableau(self, client, utilisateur_secretaire, bailleur_gdh):
        """Les lignes du PDF alimentent le tableau éditable (avec leur référence)."""
        client.force_login(utilisateur_secretaire)
        session = client.session
        session["bdc_extrait"] = {
            "bailleur_code": "GDH",
            "numero_bdc": "LIGNES-AFFICHEES",
            "adresse": "5 Rue des Tests",
            "lignes_prestation": [
                {
                    "code": "PS1402",
                    "designation": "Préparation et mise en peinture",
                    "quantite": "15.00",
                    "unite": "m²",
                    "prix_unitaire": "11.19",
                    "montant_ht": "167.85",
                },
            ],
        }
        session["bdc_extraction_ok"] = True
        session.save()

        contenu = client.get(reverse("bdc:nouveau")).content.decode()
        assert "lignes-initiales" in contenu
        assert "PS1402" in contenu
        assert "prestation_" in contenu

    def test_get_propose_les_references_de_la_bibliotheque(self, client, utilisateur_secretaire, bailleur_gdh):
        """Les prix de la bibliothèque sont proposés en autocomplétion, sans virgule décimale."""
        PrixForfaitaire.objects.create(
            reference="BIB-01",
            designation="Peinture plafond",
            unite="m²",
            prix_unitaire=Decimal("12.50"),
        )
        client.force_login(utilisateur_secretaire)
        self._set_session(client)
        contenu = client.get(reverse("bdc:nouveau")).content.decode()

        assert "prix-bibliotheque" in contenu
        assert "BIB-01" in contenu
        # Le JS lit data-pu : il doit recevoir un point décimal, pas une virgule
        assert 'data-pu="12.50"' in contenu

    def test_post_redirige_vers_detail(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="NOUVEAU-005")
        response = client.post(reverse("bdc:nouveau"), self._payload(bailleur_gdh, numero_bdc="NOUVEAU-005"))

        assert response.status_code == 302
        bdc = BonDeCommande.objects.get(numero_bdc="NOUVEAU-005")
        assert response.url == reverse("bdc:detail", kwargs={"pk": bdc.pk})

    def test_post_nettoie_la_session(self, client, utilisateur_secretaire, bailleur_gdh):
        client.force_login(utilisateur_secretaire)
        self._set_session(client, numero_bdc="NOUVEAU-006")
        client.post(reverse("bdc:nouveau"), self._payload(bailleur_gdh, numero_bdc="NOUVEAU-006"))

        session = client.session
        assert "bdc_extrait" not in session
        assert "bdc_extraction_ok" not in session

    def test_post_sans_session_redirige_vers_upload(self, client, utilisateur_secretaire):
        client.force_login(utilisateur_secretaire)
        response = client.post(reverse("bdc:nouveau"))
        assert response.status_code == 302
        assert response.url == reverse("bdc:upload")


# ─── Tests detail_bdc ─────────────────────────────────────────────────────────


class TestDetailBDC:
    def test_detail_accessible_aux_authentifies(self, client, utilisateur_cdt, bdc_a_traiter):
        client.force_login(utilisateur_cdt)
        response = client.get(reverse("bdc:detail", kwargs={"pk": bdc_a_traiter.pk}))
        assert response.status_code == 200
        assert bdc_a_traiter.numero_bdc.encode() in response.content

    def test_detail_non_authentifie_redirige(self, client, bdc_a_traiter):
        response = client.get(reverse("bdc:detail", kwargs={"pk": bdc_a_traiter.pk}))
        assert response.status_code == 302

    def test_detail_bdc_inexistant_retourne_404(self, client, utilisateur_secretaire):
        client.force_login(utilisateur_secretaire)
        response = client.get(reverse("bdc:detail", kwargs={"pk": 99999}))
        assert response.status_code == 404
