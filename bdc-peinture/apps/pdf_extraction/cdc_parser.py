"""
Parser pour les bons de commande CDC Habitat.

Format observé (marché 004073/T44/001) :
    BON DE COMMANDE N°CDE/634/028537
    Le 18/12/2026
    Marché n° 004073/T44/001
    Travaux à réaliser entre le 18/12/2026 et le 25/12/2026
    RESIDENCE LA FOURANE ( 0634 -A148 ... ) Occupant actuel : MME X (886839/65)
    BATIMENT B ESC H 3 AVENUE WINSTON CHURCHILL
    13090 AIX EN PROVENCE
    Appartement n°304226, porte n°, 01er étage, Type 4 Tél. :0621154139
    PEINTURE CUISINE (PEI161) 339,59 1,00 FT 339,59 33,96

Les montants sont au format français (virgule décimale).
"""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import pdfplumber

from .base import PDFParser

# ─── Expressions régulières ───────────────────────────────────────────────────

NUMERO_BDC = re.compile(r"BON DE COMMANDE\s+N°\s*(\S+)")
NUMERO_MARCHE = re.compile(r"March[ée]\s+n°\s*(\S+)")
DATE_EMISSION = re.compile(r"Commande\s+n°\s*\S+\s+du\s+(\d{2}/\d{2}/\d{4})")
DATE_EMISSION_SECOURS = re.compile(r"^Le\s+(\d{2}/\d{2}/\d{4})\s*$", re.MULTILINE)
DELAI = re.compile(r"Travaux à réaliser entre le \d{2}/\d{2}/\d{4} et le (\d{2}/\d{2}/\d{4})")

# "RESIDENCE LA FOURANE ( 0634 -A148 ... ) Occupant actuel : MME MULLER Florence (884221/66)"
RESIDENCE_OCCUPANT = re.compile(r"^(.+?)\s*\([^)]*\)\s*Occupant actuel\s*:\s*(.+?)\s*$", re.MULTILINE)
CODE_POSTAL_VILLE = re.compile(r"^(\d{5})\s+(.+?)\s*$", re.MULTILINE)

# "Appartement n°304169, porte n°, 02ème étage, Type 3 Portable : 0610017762"
LOGEMENT = re.compile(
    r"Appartement\s+n°\s*(?P<numero>[^,]*),\s*porte\s+n°\s*(?P<porte>[^,]*),"
    r"\s*(?P<etage>[^,]*),\s*Type\s*(?P<type>\w+)",
)
TELEPHONE = re.compile(r"(?:Tél\.?|Portable)\s*:\s*(0\d{9})")

CONTACT = re.compile(r"^Contact\s*:\s*(.+?)\s*$", re.MULTILINE)
OBJET = re.compile(r"^Prestation\s+(?!P\.U\.)(.+?)\s*$", re.MULTILINE)

MONTANT_FR = r"((?:\d{1,3}[ .])*\d+,\d{2})"
TOTAL_HT = re.compile(r"Total\s+HT\s+" + MONTANT_FR)
TOTAL_TVA = re.compile(r"Total\s+TVA\s+[\d,]+\s*%\s+" + MONTANT_FR)
TOTAL_TTC = re.compile(r"TOTAL\s+TTC\s+" + MONTANT_FR)

# "PEINTURE CUISINE (PEI161) 339,59 1,00 FT 339,59 33,96"
#  désignation        (code)   P.U.  qté  u.  montant  TVA
LIGNE_PRESTATION = re.compile(
    r"^(?P<designation>.+?)\s*\((?P<code>[A-Z0-9][A-Z0-9\-_/.]*)\)\s+"
    r"(?P<pu>" + MONTANT_FR[1:-1] + r")\s+"
    r"(?P<quantite>" + MONTANT_FR[1:-1] + r")\s+"
    r"(?P<unite>[A-Za-z0-9²]+)\s+"
    r"(?P<montant>" + MONTANT_FR[1:-1] + r")\s+"
    r"(?P<tva>" + MONTANT_FR[1:-1] + r")\s*$",
    re.MULTILINE,
)


def _montant_fr(valeur: str | None) -> Decimal | None:
    """Convertit un montant au format français (1 234,56 ou 1.234,56) en Decimal."""
    if not valeur:
        return None
    nettoye = valeur.replace("\xa0", "").replace(" ", "").replace(".", "").replace(",", ".")
    try:
        return Decimal(nettoye).quantize(Decimal("0.01"))
    except (InvalidOperation, ArithmeticError):
        return None


def _date_fr(valeur: str | None):
    """Convertit une date jj/mm/aaaa en objet date."""
    if not valeur:
        return None
    try:
        return datetime.strptime(valeur, "%d/%m/%Y").date()
    except ValueError:
        return None


class CDCParser(PDFParser):
    """Parser pour les BDC CDC Habitat (parties privatives)."""

    BAILLEUR_CODE = "CDC"

    def extraire(self) -> dict[str, Any]:
        texte = self._extraire_texte()

        donnees: dict[str, Any] = {
            "bailleur_code": self.BAILLEUR_CODE,
            "numero_bdc": self._chercher(NUMERO_BDC, texte),
            "numero_marche": self._chercher(NUMERO_MARCHE, texte),
            "date_emission": _date_fr(self._chercher(DATE_EMISSION, texte))
            or _date_fr(self._chercher(DATE_EMISSION_SECOURS, texte)),
            "delai_execution": _date_fr(self._chercher(DELAI, texte)),
            "montant_ht": _montant_fr(self._chercher(TOTAL_HT, texte)),
            "montant_tva": _montant_fr(self._chercher(TOTAL_TVA, texte)),
            "montant_ttc": _montant_fr(self._chercher(TOTAL_TTC, texte)),
            "emetteur_nom": self._chercher(CONTACT, texte),
            "emetteur_telephone": "",
            "occupant_email": "",
            "lignes_prestation": self._extraire_lignes(texte),
        }

        donnees.update(self._extraire_localisation(texte))
        donnees["objet_travaux"] = self._extraire_objet(texte, donnees["lignes_prestation"])
        return donnees

    # ── Texte ────────────────────────────────────────────────────────────────

    def _extraire_texte(self) -> str:
        """Concatène le texte de toutes les pages."""
        pages = []
        with pdfplumber.open(self.pdf_path) as pdf:
            for page in pdf.pages:
                pages.append(page.extract_text() or "")
        return "\n".join(pages)

    def _chercher(self, pattern: re.Pattern, texte: str, groupe: int = 1) -> str:
        match = pattern.search(texte)
        return self._nettoyer_texte(match.group(groupe)) if match else ""

    # ── Localisation / occupant ──────────────────────────────────────────────

    def _extraire_localisation(self, texte: str) -> dict[str, str]:
        """Résidence, occupant, adresse, code postal, ville et détail du logement."""
        resultat = {
            "programme_residence": "",
            "occupant_nom": "",
            "occupant_telephone": "",
            "adresse": "",
            "code_postal": "",
            "ville": "",
            "logement_numero": "",
            "logement_type": "",
            "logement_etage": "",
            "logement_porte": "",
        }

        lignes = texte.split("\n")

        # Ligne « RESIDENCE ... ( codes ) Occupant actuel : NOM (référence) »
        index_residence = None
        for i, ligne in enumerate(lignes):
            match = RESIDENCE_OCCUPANT.match(ligne.strip())
            if match:
                resultat["programme_residence"] = self._nettoyer_texte(match.group(1))
                # Le nom est suivi de la référence interne du locataire : (886839/65)
                occupant = re.sub(r"\s*\([^)]*\)\s*$", "", match.group(2))
                resultat["occupant_nom"] = self._nettoyer_texte(occupant)
                index_residence = i
                break

        if index_residence is None:
            return resultat

        # L'adresse occupe les lignes suivantes, jusqu'au code postal
        adresse_parties = []
        for ligne in lignes[index_residence + 1 :]:
            ligne = ligne.strip()
            if not ligne:
                continue
            match_cp = CODE_POSTAL_VILLE.match(ligne)
            if match_cp:
                resultat["code_postal"] = match_cp.group(1)
                resultat["ville"] = self._nettoyer_texte(match_cp.group(2))
                break
            if ligne.startswith("Appartement"):
                break
            adresse_parties.append(ligne)
        resultat["adresse"] = self._nettoyer_texte(" ".join(adresse_parties))[:255]

        # Détail du logement
        match_logement = LOGEMENT.search(texte)
        if match_logement:
            resultat["logement_numero"] = self._nettoyer_texte(match_logement.group("numero"))[:50]
            resultat["logement_porte"] = self._nettoyer_texte(match_logement.group("porte"))[:20]
            resultat["logement_etage"] = self._nettoyer_texte(match_logement.group("etage"))[:20]
            resultat["logement_type"] = f"T{match_logement.group('type')}"[:20]

            # Téléphone de l'occupant : sur la même ligne que le logement
            ligne_logement = texte[match_logement.start() : texte.find("\n", match_logement.start())]
            match_tel = TELEPHONE.search(ligne_logement)
            if match_tel:
                resultat["occupant_telephone"] = match_tel.group(1)

        return resultat

    # ── Objet / prestations ──────────────────────────────────────────────────

    def _extraire_objet(self, texte: str, lignes: list[dict]) -> str:
        """Nature des travaux : ligne « Prestation … », sinon désignations des lignes."""
        objet = self._chercher(OBJET, texte)
        if objet:
            return f"Prestation {objet}"
        return " ; ".join(ligne["designation"] for ligne in lignes)

    def _extraire_lignes(self, texte: str) -> list[dict]:
        """
        Extrait les lignes de prestation.

        Les paragraphes de description qui suivent chaque ligne ne sont pas repris :
        seules les lignes « désignation (code) PU qté unité montant TVA » comptent.
        """
        lignes = []
        for match in LIGNE_PRESTATION.finditer(texte):
            quantite = _montant_fr(match.group("quantite"))
            prix_unitaire = _montant_fr(match.group("pu"))
            montant = _montant_fr(match.group("montant"))
            if quantite is None or prix_unitaire is None:
                continue
            if montant is None:
                montant = (quantite * prix_unitaire).quantize(Decimal("0.01"))

            lignes.append(
                {
                    "code": match.group("code"),
                    "designation": self._nettoyer_texte(match.group("designation")),
                    "quantite": quantite,
                    "unite": match.group("unite"),
                    "prix_unitaire": prix_unitaire,
                    "montant_ht": montant,
                    "ordre": len(lignes),
                }
            )
        return lignes
