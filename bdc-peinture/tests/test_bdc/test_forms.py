"""Tests des formulaires BDC."""

from datetime import date

import pytest

from apps.bdc.forms import BDCEditionForm

pytestmark = pytest.mark.django_db


class TestBDCEditionForm:
    def test_fields_include_type_acces_and_acces_complement(self):
        form = BDCEditionForm()
        assert "type_acces" in form.fields
        assert "acces_complement" in form.fields

    def test_fields_exclude_rdv_pris(self):
        form = BDCEditionForm()
        assert "rdv_pris" not in form.fields

    def test_nouveau_statut_hidden_field(self):
        form = BDCEditionForm()
        assert "nouveau_statut" in form.fields
        assert form.fields["nouveau_statut"].required is False
        assert form.fields["nouveau_statut"].widget.input_type == "hidden"


class TestDatesFormatISO:
    """
    Les champs <input type="date"> n'acceptent que le format ISO (AAAA-MM-JJ).

    Sans format explicite, Django rend la date à la française (18/12/2026) et
    le navigateur affiche un champ vide : la date extraite du PDF était perdue.
    """

    def test_date_emission_rendue_en_iso(self):
        from apps.bdc.forms import BonDeCommandeForm

        form = BonDeCommandeForm(initial={"date_emission": date(2026, 12, 18)})

        assert 'value="2026-12-18"' in str(form["date_emission"])

    def test_delai_execution_rendu_en_iso(self):
        from apps.bdc.forms import BonDeCommandeForm

        form = BonDeCommandeForm(initial={"delai_execution": date(2026, 12, 25)})

        assert 'value="2026-12-25"' in str(form["delai_execution"])
