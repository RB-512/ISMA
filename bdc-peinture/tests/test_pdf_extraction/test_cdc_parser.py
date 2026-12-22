"""
Tests unitaires de CDCParser — pdfplumber mocké avec du texte au format réel.

Le texte reproduit la structure des bons CDC Habitat (marché 004073/T44/001),
avec des coordonnées d'occupant fictives.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

from apps.pdf_extraction.cdc_parser import CDCParser

PDF_FICTIF = Path("/tmp/cdc_test.pdf")

TEXTE_CDC_PAGE1 = (
    "Adresse de facturation :\n"
    "SCI MILLY\n"
    "SIRET : 470 801 168 03039 BY PEINTURE\n"
    "N° TVA intracom : FR26889599841\n"
    "585 RUE EDOUARD DALADIER\n"
    "33 Avenue Pierre Mendès France\n"
    "ZA TERRADOU\n"
    "TSA 31431\n"
    "75621 PARIS CEDEX 13 84200 CARPENTRAS\n"
    "Contact : MARTIN Sophie\n"
    "Mail : Sophie.MARTIN@cdc-habitat.fr\n"
    "Travaux à réaliser entre le 18/12/2026 et le 25/12/2026 Mail : bypeinture@gmail.com\n"
    "Marché n° 004073/T44/001 Tél : 0972892663\n"
    "Portable : 0652908666\n"
    "BON DE COMMANDE N°CDE/634/028537\n"
    "Le 18/12/2026\n"
    "Objet : BON DE COMMANDE\n"
    "Référence : Commande n° CDE/634/028537 du 18/12/2026\n"
    "Pièce(s) jointe(s) : Annexe « Conditions générales de facturation »\n"
    "Prestation Parties Privatives\n"
    "RESIDENCE LA FOURANE ( 0634 -A148 -B000 -BH00 ) Occupant actuel : MME DUPONT Marie (886839/65)\n"
    "BATIMENT B ESC H 3 AVENUE WINSTON CHURCHILL\n"
    "13090 AIX EN PROVENCE\n"
    "Appartement n°304226, porte n°, 01er étage, Type 4 Tél. :0600000001 - Portable : 0600000001\n"
    "PRESTATION P.U.HT (€) Quantité Montant HT (€) TVA (€)\n"
    "0634-A148 RESIDENCE LA FOURANE\n"
    "PEINTURE CUISINE (PEI161) 339,59 1,00 FT 339,59 33,96\n"
    "Application peinture acrylique satiné au choix du maître d'ouvrage .Réfe ction complète en peinture Murs,\n"
    "compris (canalis sations, radiateurs etc.) selon description articles correspondant ( cf. PEI144 ).\n"
    "0634-A148 RESIDENCE LA FOURANE\n"
    "ACRYLIQUE 2 COUCHES (PEI144) 6,40 9,36 M2 59,90 5,99\n"
    "Séjour 2/Peinture\n"
    "plafonds\n"
    "Reconnaissance et analyse des anciennes peintures, Lessivage, brossage, rinçage et séchage,\n"
    "CDC Habitat - Société Anonyme d'Économie Mixte à Directoire et Conseil de surveillance N4BDCDEC\n"
)

TEXTE_CDC_PAGE2 = (
    "BON DE COMMANDE N°CDE/634/028537\n"
    "Total HT 399,49 €\n"
    "Total TVA 10,00 % 39,95 €\n"
    "Escompte de 0,00 %\n"
    "TOTAL TTC 439,44 €\n"
    "Signataire\n"
    "MARTIN Sophie\n"
)


def _mock_pdf(*textes_pages):
    """Crée un mock pdfplumber.PDF retournant le texte fourni, page par page."""
    pages = []
    for texte in textes_pages:
        page = MagicMock()
        page.extract_text.return_value = texte
        pages.append(page)

    mock_pdf = MagicMock()
    mock_pdf.pages = pages
    mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
    mock_pdf.__exit__ = MagicMock(return_value=False)
    return mock_pdf


# ─── Identification ──────────────────────────────────────────────────────────


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_bailleur_code(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    assert CDCParser(PDF_FICTIF).extraire()["bailleur_code"] == "CDC"


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_numero_bdc_et_marche(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()
    assert resultat["numero_bdc"] == "CDE/634/028537"
    assert resultat["numero_marche"] == "004073/T44/001"


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_dates(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()
    assert resultat["date_emission"] == date(2026, 12, 18)
    # Le délai correspond à la fin de la plage « Travaux à réaliser entre … et … »
    assert resultat["delai_execution"] == date(2026, 12, 25)


# ─── Localisation ────────────────────────────────────────────────────────────


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_localisation(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()
    assert resultat["programme_residence"] == "RESIDENCE LA FOURANE"
    assert resultat["adresse"] == "BATIMENT B ESC H 3 AVENUE WINSTON CHURCHILL"
    assert resultat["code_postal"] == "13090"
    assert resultat["ville"] == "AIX EN PROVENCE"


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_logement(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()
    assert resultat["logement_numero"] == "304226"
    assert resultat["logement_type"] == "T4"
    assert resultat["logement_etage"] == "01er étage"
    assert resultat["logement_porte"] == ""


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_contacts(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()
    # La référence interne du locataire (886839/65) n'est pas reprise dans le nom
    assert resultat["occupant_nom"] == "MME DUPONT Marie"
    assert resultat["occupant_telephone"] == "0600000001"
    assert resultat["emetteur_nom"] == "MARTIN Sophie"


# ─── Montants ────────────────────────────────────────────────────────────────


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_montants_format_francais(mock_open):
    """Les montants sont écrits à la française (virgule décimale)."""
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()
    assert resultat["montant_ht"] == Decimal("399.49")
    assert resultat["montant_tva"] == Decimal("39.95")
    assert resultat["montant_ttc"] == Decimal("439.44")


def test_montant_avec_separateur_de_milliers():
    from apps.pdf_extraction.cdc_parser import _montant_fr

    assert _montant_fr("1.984,80") == Decimal("1984.80")
    assert _montant_fr("1 984,80") == Decimal("1984.80")
    assert _montant_fr("339,59") == Decimal("339.59")
    assert _montant_fr("") is None
    assert _montant_fr(None) is None


# ─── Lignes de prestation ────────────────────────────────────────────────────


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_lignes_prestation_avec_references(mock_open):
    """Chaque ligne porte le code du prix au bordereau, utile aux statistiques."""
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    lignes = CDCParser(PDF_FICTIF).extraire()["lignes_prestation"]

    assert len(lignes) == 2

    assert lignes[0]["code"] == "PEI161"
    assert lignes[0]["designation"] == "PEINTURE CUISINE"
    assert lignes[0]["prix_unitaire"] == Decimal("339.59")
    assert lignes[0]["quantite"] == Decimal("1.00")
    assert lignes[0]["unite"] == "FT"
    assert lignes[0]["montant_ht"] == Decimal("339.59")
    assert lignes[0]["ordre"] == 0

    assert lignes[1]["code"] == "PEI144"
    assert lignes[1]["designation"] == "ACRYLIQUE 2 COUCHES"
    assert lignes[1]["quantite"] == Decimal("9.36")
    assert lignes[1]["unite"] == "M2"
    assert lignes[1]["montant_ht"] == Decimal("59.90")
    assert lignes[1]["ordre"] == 1


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_descriptions_non_reprises_dans_les_designations(mock_open):
    """Les paragraphes de description qui suivent chaque ligne sont ignorés."""
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    lignes = CDCParser(PDF_FICTIF).extraire()["lignes_prestation"]

    for ligne in lignes:
        assert "Application peinture" not in ligne["designation"]
        assert "Reconnaissance" not in ligne["designation"]
        assert len(ligne["designation"]) < 60


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_objet_travaux(mock_open):
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    assert CDCParser(PDF_FICTIF).extraire()["objet_travaux"] == "Prestation Parties Privatives"


@patch("apps.pdf_extraction.cdc_parser.pdfplumber.open")
def test_toutes_les_cles_attendues_sont_presentes(mock_open):
    """Le dict retourné couvre les champs utilisés à la création d'un BDC."""
    mock_open.return_value = _mock_pdf(TEXTE_CDC_PAGE1, TEXTE_CDC_PAGE2)
    resultat = CDCParser(PDF_FICTIF).extraire()

    attendues = {
        "bailleur_code",
        "numero_bdc",
        "numero_marche",
        "date_emission",
        "delai_execution",
        "programme_residence",
        "adresse",
        "code_postal",
        "ville",
        "logement_numero",
        "logement_type",
        "logement_etage",
        "logement_porte",
        "objet_travaux",
        "occupant_nom",
        "occupant_telephone",
        "occupant_email",
        "emetteur_nom",
        "emetteur_telephone",
        "montant_ht",
        "montant_tva",
        "montant_ttc",
        "lignes_prestation",
    }
    assert attendues <= set(resultat)
