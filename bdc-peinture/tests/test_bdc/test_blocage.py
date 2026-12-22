"""
Tests de la mise en attente (indicateur posé à côté du statut).
"""

from datetime import date, timedelta

import pytest
from django.contrib.auth.models import User
from django.db.utils import IntegrityError
from django.urls import reverse
from django.utils import timezone

from apps.bdc.models import (
    ActionChoices,
    BlocageBDC,
    BonDeCommande,
    MotifBlocageChoices,
    StatutChoices,
)
from apps.bdc.services import BlocageInvalide, lever_attente, mettre_en_attente

pytestmark = pytest.mark.django_db


@pytest.fixture
def bdc_bloque(bdc_a_faire, utilisateur_secretaire) -> BonDeCommande:
    """BDC en attente depuis 5 jours."""
    blocage = mettre_en_attente(
        bdc_a_faire,
        MotifBlocageChoices.LOCATAIRE_INJOIGNABLE,
        utilisateur_secretaire,
        commentaire="3 appels sans réponse.",
    )
    BlocageBDC.objects.filter(pk=blocage.pk).update(date_debut=timezone.now() - timedelta(days=5))
    return bdc_a_faire


# ─── Services ────────────────────────────────────────────────────────────────


class TestMiseEnAttente:
    def test_le_statut_ne_change_pas(self, bdc_a_faire, utilisateur_secretaire):
        """Le blocage répond à « peut-on avancer ? », pas à « où en est le chantier ? »."""
        mettre_en_attente(bdc_a_faire, MotifBlocageChoices.ACCES_REFUSE, utilisateur_secretaire)

        bdc_a_faire.refresh_from_db()
        assert bdc_a_faire.statut == StatutChoices.A_FAIRE

    def test_blocage_cree_avec_ses_informations(self, bdc_a_faire, utilisateur_secretaire):
        relance = date.today() + timedelta(days=7)

        blocage = mettre_en_attente(
            bdc_a_faire,
            MotifBlocageChoices.ATTENTE_BAILLEUR,
            utilisateur_secretaire,
            commentaire="  Mail envoyé au gestionnaire.  ",
            relance_le=relance,
        )

        assert blocage.motif == MotifBlocageChoices.ATTENTE_BAILLEUR
        assert blocage.commentaire == "Mail envoyé au gestionnaire."
        assert blocage.relance_le == relance
        assert blocage.cree_par == utilisateur_secretaire
        assert blocage.statut_au_blocage == StatutChoices.A_FAIRE
        assert blocage.est_actif

    def test_historise(self, bdc_a_faire, utilisateur_secretaire):
        mettre_en_attente(bdc_a_faire, MotifBlocageChoices.AUTRE, utilisateur_secretaire, commentaire="Chantier gelé")

        action = bdc_a_faire.historique.first()
        assert action.action == ActionChoices.MISE_EN_ATTENTE
        assert action.details["motif"] == MotifBlocageChoices.AUTRE
        assert action.details["statut"] == StatutChoices.A_FAIRE

    def test_deux_fois_de_suite_refuse(self, bdc_bloque, utilisateur_cdt):
        with pytest.raises(BlocageInvalide):
            mettre_en_attente(bdc_bloque, MotifBlocageChoices.ACCES_REFUSE, utilisateur_cdt)

    def test_motif_inconnu_refuse(self, bdc_a_faire, utilisateur_secretaire):
        with pytest.raises(BlocageInvalide):
            mettre_en_attente(bdc_a_faire, "VACANCES", utilisateur_secretaire)

    def test_un_seul_blocage_actif_en_base(self, bdc_bloque, utilisateur_cdt):
        """Garde-fou en base, au cas où le service serait contourné."""
        with pytest.raises(IntegrityError):
            BlocageBDC.objects.create(
                bdc=bdc_bloque,
                motif=MotifBlocageChoices.AUTRE,
                statut_au_blocage=bdc_bloque.statut,
                cree_par=utilisateur_cdt,
            )


class TestLeveeAttente:
    def test_le_bon_repart_de_son_statut(self, bdc_bloque, utilisateur_cdt):
        lever_attente(bdc_bloque, utilisateur_cdt)

        bdc_bloque.refresh_from_db()
        assert bdc_bloque.statut == StatutChoices.A_FAIRE
        assert not bdc_bloque.est_bloque

    def test_le_blocage_est_clos_et_conserve(self, bdc_bloque, utilisateur_cdt):
        blocage = lever_attente(bdc_bloque, utilisateur_cdt)

        assert blocage.date_fin is not None
        assert blocage.leve_par == utilisateur_cdt
        assert blocage.jours == 5
        assert BlocageBDC.objects.filter(bdc=bdc_bloque).count() == 1

    def test_historise_avec_la_duree(self, bdc_bloque, utilisateur_cdt):
        lever_attente(bdc_bloque, utilisateur_cdt)

        action = bdc_bloque.historique.first()
        assert action.action == ActionChoices.LEVEE_ATTENTE
        assert action.details["jours"] == 5

    def test_sans_blocage_refuse(self, bdc_a_traiter, utilisateur_cdt):
        with pytest.raises(BlocageInvalide):
            lever_attente(bdc_a_traiter, utilisateur_cdt)

    def test_un_bon_peut_etre_rebloque_plus_tard(self, bdc_bloque, utilisateur_cdt):
        lever_attente(bdc_bloque, utilisateur_cdt)

        mettre_en_attente(bdc_bloque, MotifBlocageChoices.ATTENTE_DEVIS, utilisateur_cdt)

        assert BlocageBDC.objects.filter(bdc=bdc_bloque).count() == 2
        assert bdc_bloque.blocage_actif.motif == MotifBlocageChoices.ATTENTE_DEVIS


# ─── Modèle ──────────────────────────────────────────────────────────────────


class TestModeleBlocage:
    def test_jours_en_cours(self, bdc_bloque):
        assert bdc_bloque.blocage_actif.jours == 5

    def test_relance_due_quand_la_date_est_atteinte(self, bdc_a_faire, utilisateur_secretaire):
        blocage = mettre_en_attente(
            bdc_a_faire,
            MotifBlocageChoices.ATTENTE_BAILLEUR,
            utilisateur_secretaire,
            relance_le=date.today(),
        )

        assert blocage.relance_due

    def test_relance_non_due_dans_le_futur(self, bdc_a_faire, utilisateur_secretaire):
        blocage = mettre_en_attente(
            bdc_a_faire,
            MotifBlocageChoices.ATTENTE_BAILLEUR,
            utilisateur_secretaire,
            relance_le=date.today() + timedelta(days=3),
        )

        assert not blocage.relance_due

    def test_relance_non_due_apres_levee(self, bdc_bloque, utilisateur_cdt):
        BlocageBDC.objects.filter(bdc=bdc_bloque).update(relance_le=date.today())
        blocage = lever_attente(bdc_bloque, utilisateur_cdt)

        assert not blocage.relance_due


class TestFiltresQuerySet:
    def test_hors_attente_garde_les_bons_sans_blocage(self, bdc_a_traiter, bdc_bloque):
        """Piège classique : un bon sans aucun blocage ne doit pas être écarté."""
        resultat = BonDeCommande.objects.hors_attente()

        assert bdc_a_traiter in resultat
        assert bdc_bloque not in resultat

    def test_en_attente_ne_garde_que_les_bons_bloques(self, bdc_a_traiter, bdc_bloque):
        resultat = BonDeCommande.objects.en_attente()

        assert list(resultat) == [bdc_bloque]

    def test_un_bon_debloque_revient_dans_hors_attente(self, bdc_bloque, utilisateur_cdt):
        lever_attente(bdc_bloque, utilisateur_cdt)

        assert bdc_bloque in BonDeCommande.objects.hors_attente()


# ─── Vues et droits ──────────────────────────────────────────────────────────


class TestVuesBlocage:
    def _payload(self, **extra):
        donnees = {"motif": MotifBlocageChoices.LOCATAIRE_INJOIGNABLE, "commentaire": "", "relance_le": ""}
        donnees.update(extra)
        return donnees

    def test_la_secretaire_peut_mettre_en_attente(self, client_secretaire, bdc_a_faire):
        reponse = client_secretaire.post(
            reverse("bdc:mettre_en_attente", args=[bdc_a_faire.pk]),
            self._payload(commentaire="Injoignable depuis lundi", relance_le="2027-01-15"),
        )

        assert reponse.status_code == 302
        blocage = bdc_a_faire.blocage_actif
        assert blocage.commentaire == "Injoignable depuis lundi"
        assert blocage.relance_le == date(2027, 1, 15)

    def test_le_cdt_peut_mettre_en_attente(self, client_cdt, bdc_a_faire):
        client_cdt.post(reverse("bdc:mettre_en_attente", args=[bdc_a_faire.pk]), self._payload())

        assert bdc_a_faire.est_bloque

    def test_un_utilisateur_sans_groupe_ne_peut_pas(self, client, bdc_a_faire):
        User.objects.create_user(username="curieux", password="x")
        client.login(username="curieux", password="x")

        reponse = client.post(reverse("bdc:mettre_en_attente", args=[bdc_a_faire.pk]), self._payload())

        assert reponse.status_code == 403
        assert not bdc_a_faire.est_bloque

    def test_motif_absent_refuse(self, client_secretaire, bdc_a_faire):
        reponse = client_secretaire.post(
            reverse("bdc:mettre_en_attente", args=[bdc_a_faire.pk]), {"motif": "", "commentaire": ""}
        )

        assert reponse.status_code == 302
        assert not bdc_a_faire.est_bloque

    def test_levee_en_un_clic(self, client_cdt, bdc_bloque):
        reponse = client_cdt.post(reverse("bdc:lever_attente", args=[bdc_bloque.pk]))

        assert reponse.status_code == 302
        bdc_bloque.refresh_from_db()
        assert not bdc_bloque.est_bloque
        assert bdc_bloque.statut == StatutChoices.A_FAIRE

    def test_get_ne_fait_rien(self, client_cdt, bdc_bloque):
        client_cdt.get(reverse("bdc:lever_attente", args=[bdc_bloque.pk]))

        assert bdc_bloque.est_bloque

    def test_le_badge_apparait_sur_la_fiche(self, client_secretaire, bdc_bloque):
        contenu = client_secretaire.get(reverse("bdc:detail", args=[bdc_bloque.pk])).content.decode()

        assert "Locataire injoignable" in contenu
        assert "Lever l'attente" in contenu

    def test_le_bouton_est_dans_la_barre_d_actions(self, client_secretaire, bdc_a_faire):
        """Il doit se trouver là où l'utilisateur cherche les actions, pas en texte discret."""
        contenu = client_secretaire.get(reverse("bdc:detail", args=[bdc_a_faire.pk])).content.decode()

        assert "Mettre en attente" in contenu
        # Dans l'en-tête, avant le corps de la fiche, et non en texte discret
        assert contenu.index("Mettre en attente") < contenu.index("Localisation")
        assert "Ce bon est bloqué" not in contenu

    def test_pas_de_bouton_sur_un_bon_deja_en_attente(self, client_secretaire, bdc_bloque):
        contenu = client_secretaire.get(reverse("bdc:detail", args=[bdc_bloque.pk])).content.decode()

        assert contenu.count("Mettre en attente") == 0

    def test_pas_de_bouton_sans_les_droits(self, client, bdc_a_faire):
        User.objects.create_user(username="curieuse", password="x")
        client.login(username="curieuse", password="x")

        contenu = client.get(reverse("bdc:detail", args=[bdc_a_faire.pk])).content.decode()

        assert "Mettre en attente" not in contenu


class TestPanneauLateral:
    """Le panneau du tableau de bord : on doit pouvoir agir sans ouvrir la fiche."""

    def test_le_bouton_est_dans_le_panneau(self, client_secretaire, bdc_a_traiter):
        contenu = client_secretaire.get(reverse("bdc:detail_sidebar", args=[bdc_a_traiter.pk])).content.decode()

        assert "Mettre en attente" in contenu
        assert f'action="{reverse("bdc:mettre_en_attente", args=[bdc_a_traiter.pk])}"' in contenu

    @pytest.mark.parametrize(
        "statut",
        [StatutChoices.A_TRAITER, StatutChoices.A_FAIRE, StatutChoices.EN_COURS, StatutChoices.A_FACTURER],
    )
    def test_le_bouton_est_la_a_chaque_etape(self, client_cdt, bdc_a_faire, statut):
        """Un bon peut être bloqué à n'importe quelle étape du circuit."""
        bdc_a_faire.statut = statut
        bdc_a_faire.save(update_fields=["statut"])

        contenu = client_cdt.get(reverse("bdc:detail_sidebar", args=[bdc_a_faire.pk])).content.decode()

        assert "Mettre en attente" in contenu

    def test_pas_de_bouton_sur_un_bon_facture(self, client_cdt, bdc_a_faire):
        bdc_a_faire.statut = StatutChoices.FACTURE
        bdc_a_faire.save(update_fields=["statut"])

        contenu = client_cdt.get(reverse("bdc:detail_sidebar", args=[bdc_a_faire.pk])).content.decode()

        assert "Mettre en attente" not in contenu

    def test_le_panneau_propose_de_lever_l_attente(self, client_secretaire, bdc_bloque):
        contenu = client_secretaire.get(reverse("bdc:detail_sidebar", args=[bdc_bloque.pk])).content.decode()

        assert "Lever l'attente" in contenu
        assert "Locataire injoignable" in contenu
        assert "Mettre en attente" not in contenu

    def test_pas_de_bouton_sans_les_droits(self, client, bdc_a_traiter):
        User.objects.create_user(username="visiteuse", password="x")
        client.login(username="visiteuse", password="x")

        contenu = client.get(reverse("bdc:detail_sidebar", args=[bdc_a_traiter.pk])).content.decode()

        assert "Mettre en attente" not in contenu

    def test_retour_sur_l_onglet_d_ou_l_on_vient(self, client_secretaire, bdc_a_faire):
        reponse = client_secretaire.post(
            reverse("bdc:mettre_en_attente", args=[bdc_a_faire.pk]),
            {"motif": MotifBlocageChoices.ACCES_REFUSE, "next": "/?statut=A_FAIRE"},
        )

        assert reponse["Location"] == "/?statut=A_FAIRE"

    def test_retour_sur_l_onglet_apres_une_levee(self, client_cdt, bdc_bloque):
        reponse = client_cdt.post(reverse("bdc:lever_attente", args=[bdc_bloque.pk]), {"next": "/?blocage=1"})

        assert reponse["Location"] == "/?blocage=1"

    def test_une_redirection_vers_un_autre_site_est_ignoree(self, client_secretaire, bdc_a_faire):
        """Garde-fou contre la redirection ouverte."""
        reponse = client_secretaire.post(
            reverse("bdc:mettre_en_attente", args=[bdc_a_faire.pk]),
            {"motif": MotifBlocageChoices.ACCES_REFUSE, "next": "https://exemple-malveillant.test/"},
        )

        assert reponse["Location"] == reverse("bdc:detail", args=[bdc_a_faire.pk])


# ─── Tableau de bord ─────────────────────────────────────────────────────────


class TestTableauDeBord:
    def test_les_bons_en_attente_sortent_des_compteurs(self, client_secretaire, bdc_a_traiter, bdc_bloque):
        """Le bon bloqué quitte le compteur de son statut et rejoint « En attente »."""
        contexte = client_secretaire.get(reverse("bdc:index")).context

        assert contexte["compteurs"][StatutChoices.A_TRAITER] == 1
        assert contexte["compteurs"][StatutChoices.A_FAIRE] == 0
        assert contexte["compteur_blocage"] == 1
        assert contexte["total"] == 1

    def test_les_bons_en_attente_sortent_de_la_liste(self, client_secretaire, bdc_a_traiter, bdc_bloque):
        page = client_secretaire.get(reverse("bdc:index")).context["page_obj"]

        assert list(page.object_list) == [bdc_a_traiter]

    def test_onglet_en_attente(self, client_secretaire, bdc_a_traiter, bdc_bloque):
        page = client_secretaire.get(reverse("bdc:index"), {"blocage": "1"}).context["page_obj"]

        assert list(page.object_list) == [bdc_bloque]

    def test_onglet_vide_sans_proposition_d_import(self, client_secretaire, bdc_a_traiter):
        """On n'importe pas un bon depuis une liste filtrée : l'import est dans le menu."""
        contenu = client_secretaire.get(reverse("bdc:index"), {"blocage": "1"}).content.decode()

        assert "Aucun bon en attente" in contenu
        assert "Uploader un PDF" not in contenu
        assert reverse("bdc:upload") not in contenu.split("isma-table-content")[-1]

    def test_la_recherche_retrouve_un_bon_en_attente(self, client_secretaire, bdc_bloque):
        """On doit pouvoir retrouver un bon par son numéro, quel que soit son état."""
        page = client_secretaire.get(reverse("bdc:index"), {"q": bdc_bloque.numero_bdc}).context["page_obj"]

        assert list(page.object_list) == [bdc_bloque]


# ─── Alertes de délai ────────────────────────────────────────────────────────


class TestAlertesDelais:
    def test_un_bon_en_attente_n_est_plus_signale_en_retard(self, bdc_a_faire, utilisateur_secretaire):
        from apps.notifications.alertes import get_bdc_en_retard

        bdc_a_faire.delai_execution = date.today() - timedelta(days=3)
        bdc_a_faire.save(update_fields=["delai_execution"])
        assert bdc_a_faire in get_bdc_en_retard()

        mettre_en_attente(bdc_a_faire, MotifBlocageChoices.ACCES_REFUSE, utilisateur_secretaire)

        assert bdc_a_faire not in get_bdc_en_retard()

    def test_un_bon_actif_reste_signale(self, bdc_a_faire):
        from apps.notifications.alertes import get_bdc_en_retard

        bdc_a_faire.delai_execution = date.today() - timedelta(days=3)
        bdc_a_faire.save(update_fields=["delai_execution"])

        assert bdc_a_faire in get_bdc_en_retard()


# ─── Export de facturation ───────────────────────────────────────────────────


class TestExportFacturation:
    def test_un_bon_en_attente_est_exclu(self, client_cdt, bdc_a_traiter, bdc_bloque):
        contexte = client_cdt.get(reverse("bdc:export_facturation")).context

        assert contexte["count"] == 1
        assert contexte["nb_en_attente"] == 1
