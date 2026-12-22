"""
Logique métier du workflow BDC.
Toute la logique de transition de statut et d'historique est ici,
jamais dans les vues ni les modèles.
"""

import logging
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.sous_traitants.models import SousTraitant

from .models import (
    ActionChoices,
    BlocageBDC,
    BonDeCommande,
    ChecklistItem,
    HistoriqueAction,
    LigneForfaitAttribution,
    MotifBlocageChoices,
    StatutChoices,
    TransitionChoices,
)

logger = logging.getLogger(__name__)

# ─── Dictionnaire de transitions autorisées ───────────────────────────────────

TRANSITIONS: dict[str, list[str]] = {
    StatutChoices.A_TRAITER: [StatutChoices.A_FAIRE],
    StatutChoices.A_FAIRE: [StatutChoices.A_TRAITER, StatutChoices.EN_COURS],
    StatutChoices.EN_COURS: [StatutChoices.A_FAIRE, StatutChoices.A_FACTURER],
    StatutChoices.A_FACTURER: [StatutChoices.EN_COURS, StatutChoices.FACTURE],
    StatutChoices.FACTURE: [],  # état terminal
}


# ─── Exceptions ───────────────────────────────────────────────────────────────


class TransitionInvalide(Exception):  # noqa: N818
    """Levée quand une transition de statut n'est pas autorisée."""


class BDCIncomplet(Exception):  # noqa: N818
    """Levée quand un BDC ne remplit pas les conditions pour changer de statut."""


class BlocageInvalide(Exception):  # noqa: N818
    """Levée quand une mise en attente ou une reprise n'a pas lieu d'être."""


def _verifier_checklist_transition(bdc, ancien_statut, nouveau_statut):
    """Vérifie que tous les items de checklist sont cochés pour une transition donnée."""
    transition_key = f"{ancien_statut}__{nouveau_statut}"
    if transition_key not in TransitionChoices.values:
        return
    items_actifs = ChecklistItem.objects.filter(actif=True, transition=transition_key).count()
    if items_actifs > 0:
        items_coches = bdc.checklist_resultats.filter(
            item__actif=True, item__transition=transition_key, coche=True
        ).count()
        if items_coches < items_actifs:
            raise BDCIncomplet("Tous les points de contrôle doivent être cochés.")


# ─── Fonctions de service ─────────────────────────────────────────────────────


def changer_statut(bdc: BonDeCommande, nouveau_statut: str, utilisateur: User) -> BonDeCommande:
    """
    Fait passer un BDC à un nouveau statut après validation des règles métier.

    Args:
        bdc: Le BDC à modifier
        nouveau_statut: La valeur cible (une des constantes StatutChoices)
        utilisateur: L'utilisateur qui effectue l'action

    Returns:
        Le BDC modifié et sauvegardé

    Raises:
        TransitionInvalide: Si la transition n'est pas autorisée depuis le statut actuel
        BDCIncomplet: Si les conditions métier ne sont pas remplies (ex: vacant/occupé manquant)
    """
    ancien_statut = bdc.statut

    # Validation : transition autorisée ?
    transitions_possibles = TRANSITIONS.get(ancien_statut, [])
    if nouveau_statut not in transitions_possibles:
        raise TransitionInvalide(
            f"Transition '{ancien_statut}' → '{nouveau_statut}' non autorisée. "
            f"Transitions possibles depuis '{ancien_statut}' : {transitions_possibles or ['aucune (état terminal)']}"
        )

    # Ces transitions exigent une saisie : elles passent par valider_realisation / valider_facturation
    if nouveau_statut == StatutChoices.A_FACTURER:
        raise BDCIncomplet("La date d'intervention est obligatoire : utilisez l'action « Valider ».")
    if nouveau_statut == StatutChoices.FACTURE:
        raise BDCIncomplet(
            "Le n° et la date de facture sont obligatoires : utilisez l'action « Passer en facturation »."
        )

    # Règles métier : champs obligatoires avant passage en À_FAIRE (À attribuer)
    if nouveau_statut == StatutChoices.A_FAIRE:
        if not bdc.occupation:
            raise BDCIncomplet("Le champ 'Vacant / Occupé' est obligatoire avant passage en 'À attribuer'.")
        if bdc.occupation == "VACANT" and not bdc.type_acces:
            raise BDCIncomplet("Le type d'accès est obligatoire avant passage en 'À attribuer'.")
        if bdc.occupation == "OCCUPE" and not bdc.rdv_date:
            raise BDCIncomplet(
                "La date de RDV est obligatoire pour un logement occupé avant passage en 'À attribuer'."
            )
        _verifier_checklist_transition(bdc, ancien_statut, nouveau_statut)

    with transaction.atomic():
        # Règle métier : retour A_FACTURER → EN_COURS remet date_realisation à null
        if ancien_statut == StatutChoices.A_FACTURER and nouveau_statut == StatutChoices.EN_COURS:
            bdc.date_realisation = None

        # Application du changement
        bdc.statut = nouveau_statut
        bdc.save(update_fields=["statut", "date_realisation", "updated_at"])

        # Traçabilité
        HistoriqueAction.objects.create(
            bdc=bdc,
            utilisateur=utilisateur,
            action=ActionChoices.STATUT_CHANGE,
            details={
                "ancien_statut": ancien_statut,
                "nouveau_statut": nouveau_statut,
            },
        )

    return bdc


def enregistrer_action(
    bdc: BonDeCommande,
    utilisateur: User,
    action: str,
    details: dict | None = None,
) -> HistoriqueAction:
    """
    Enregistre une action dans l'historique sans changer le statut.

    Args:
        bdc: Le BDC concerné
        utilisateur: L'utilisateur qui effectue l'action
        action: Une des constantes ActionChoices
        details: Données complémentaires en JSON (optionnel)

    Returns:
        L'entrée HistoriqueAction créée
    """
    return HistoriqueAction.objects.create(
        bdc=bdc,
        utilisateur=utilisateur,
        action=action,
        details=details,
    )


# ─── Validation réalisation / Facturation ────────────────────────────────────


def valider_realisation(bdc: BonDeCommande, utilisateur: User, date_intervention: date | None) -> BonDeCommande:
    """
    Marque un BDC EN_COURS comme réalisé → A_FACTURER.
    La date d'intervention saisie est obligatoire, ne peut pas être future,
    et est enregistrée dans date_realisation. Trace l'action VALIDATION.
    """
    if bdc.statut != StatutChoices.EN_COURS:
        raise TransitionInvalide(
            f"Validation impossible : le BDC est en '{bdc.get_statut_display()}', il doit être en 'En cours'."
        )
    if not date_intervention:
        raise BDCIncomplet("La date d'intervention est obligatoire.")
    if date_intervention > date.today():
        raise BDCIncomplet("La date d'intervention ne peut pas être dans le futur.")

    _verifier_checklist_transition(bdc, StatutChoices.EN_COURS, StatutChoices.A_FACTURER)

    with transaction.atomic():
        bdc.statut = StatutChoices.A_FACTURER
        bdc.date_realisation = date_intervention
        bdc.save(update_fields=["statut", "date_realisation", "updated_at"])

        HistoriqueAction.objects.create(
            bdc=bdc,
            utilisateur=utilisateur,
            action=ActionChoices.VALIDATION,
            details={"date_realisation": str(bdc.date_realisation)},
        )

    return bdc


def valider_facturation(
    bdc: BonDeCommande, utilisateur: User, numero_facture: str, date_facturation: date | None
) -> BonDeCommande:
    """
    Passe un BDC A_FACTURER au statut FACTURE.
    Le n° de facture (unique) et la date de facturation sont obligatoires ;
    la date ne peut être ni future ni antérieure à la date d'intervention.
    Trace l'action FACTURATION.
    """
    if bdc.statut != StatutChoices.A_FACTURER:
        raise TransitionInvalide(
            f"Facturation impossible : le BDC est en '{bdc.get_statut_display()}', il doit être en 'À facturer'."
        )

    numero_facture = (numero_facture or "").strip()
    if not numero_facture:
        raise BDCIncomplet("Le n° de facture est obligatoire.")
    if not date_facturation:
        raise BDCIncomplet("La date de facturation est obligatoire.")
    if date_facturation > date.today():
        raise BDCIncomplet("La date de facturation ne peut pas être dans le futur.")
    if bdc.date_realisation and date_facturation < bdc.date_realisation:
        raise BDCIncomplet(
            f"La date de facturation ne peut pas précéder la date d'intervention "
            f"({bdc.date_realisation.strftime('%d/%m/%Y')})."
        )
    doublon = BonDeCommande.objects.filter(numero_facture=numero_facture).exclude(pk=bdc.pk).first()
    if doublon:
        raise BDCIncomplet(f"Le n° de facture {numero_facture} est déjà utilisé par le BDC n°{doublon.numero_bdc}.")

    _verifier_checklist_transition(bdc, StatutChoices.A_FACTURER, StatutChoices.FACTURE)

    try:
        with transaction.atomic():
            bdc.statut = StatutChoices.FACTURE
            bdc.numero_facture = numero_facture
            bdc.date_facturation = date_facturation
            bdc.save(update_fields=["statut", "numero_facture", "date_facturation", "updated_at"])

            HistoriqueAction.objects.create(
                bdc=bdc,
                utilisateur=utilisateur,
                action=ActionChoices.FACTURATION,
                details={"numero_facture": numero_facture, "date_facturation": str(date_facturation)},
            )
    except IntegrityError as e:
        # Saisie concurrente du même n° : la contrainte en base tranche
        bdc.refresh_from_db()
        raise BDCIncomplet(f"Le n° de facture {numero_facture} est déjà utilisé par un autre BDC.") from e

    return bdc


def renvoyer_controle(bdc: BonDeCommande, commentaire: str, utilisateur: User) -> BonDeCommande:
    """
    Renvoie un BDC A_FAIRE au contrôle (A_TRAITER) avec un commentaire du CDT.
    """
    if bdc.statut != StatutChoices.A_FAIRE:
        raise TransitionInvalide(
            f"Renvoi impossible : le BDC est en '{bdc.get_statut_display()}', il doit être en 'À attribuer'."
        )

    with transaction.atomic():
        bdc.statut = StatutChoices.A_TRAITER
        bdc.save(update_fields=["statut", "updated_at"])

        HistoriqueAction.objects.create(
            bdc=bdc,
            utilisateur=utilisateur,
            action=ActionChoices.RENVOI,
            details={"commentaire": commentaire},
        )

    return bdc


# ─── Attribution / Réattribution ─────────────────────────────────────────────


def mettre_en_attente(
    bdc: BonDeCommande,
    motif: str,
    utilisateur: User,
    commentaire: str = "",
    relance_le: date | None = None,
) -> BlocageBDC:
    """
    Met un BDC en attente, sans toucher à son statut.

    L'attente est une cause extérieure à l'entreprise : le statut, lui, ne bouge pas.

    Args:
        bdc: Le BDC bloqué
        motif: Une des constantes MotifBlocageChoices
        utilisateur: L'utilisateur qui constate le blocage
        commentaire: Précisions libres (facultatif)
        relance_le: Date à laquelle relancer (facultatif)

    Returns:
        Le blocage créé

    Raises:
        BlocageInvalide: Si le bon est déjà en attente ou si le motif est inconnu
    """
    if motif not in MotifBlocageChoices.values:
        raise BlocageInvalide(f"Motif de mise en attente inconnu : '{motif}'.")
    if bdc.est_bloque:
        raise BlocageInvalide("Ce bon est déjà en attente.")

    with transaction.atomic():
        blocage = BlocageBDC.objects.create(
            bdc=bdc,
            motif=motif,
            commentaire=commentaire.strip(),
            relance_le=relance_le,
            statut_au_blocage=bdc.statut,
            cree_par=utilisateur,
        )
        enregistrer_action(
            bdc,
            utilisateur,
            ActionChoices.MISE_EN_ATTENTE,
            {
                "motif": motif,
                "commentaire": blocage.commentaire,
                "relance_le": str(relance_le) if relance_le else None,
                "statut": bdc.statut,
            },
        )

    logger.info("BDC %s mis en attente (%s) par %s", bdc.numero_bdc, motif, utilisateur)
    return blocage


def lever_attente(bdc: BonDeCommande, utilisateur: User) -> BlocageBDC:
    """
    Lève la mise en attente : le bon reprend son cours, au statut où il était.

    Raises:
        BlocageInvalide: Si le bon n'est pas en attente
    """
    blocage = bdc.blocage_actif
    if blocage is None:
        raise BlocageInvalide("Ce bon n'est pas en attente.")

    with transaction.atomic():
        blocage.date_fin = timezone.now()
        blocage.leve_par = utilisateur
        blocage.save(update_fields=["date_fin", "leve_par"])
        enregistrer_action(
            bdc,
            utilisateur,
            ActionChoices.LEVEE_ATTENTE,
            {"motif": blocage.motif, "jours": blocage.jours, "statut": bdc.statut},
        )

    logger.info("BDC %s : attente levée après %s jour(s) par %s", bdc.numero_bdc, blocage.jours, utilisateur)
    return blocage


def _calculer_montant_st(bdc: BonDeCommande, pourcentage: Decimal) -> Decimal | None:
    if bdc.montant_ht is None or pourcentage is None:
        return None
    return (bdc.montant_ht * pourcentage / Decimal("100")).quantize(Decimal("0.01"))


def _appliquer_montant_st(
    bdc: BonDeCommande,
    pourcentage: Decimal | None,
    mode: str,
    lignes_forfait: list[dict] | None,
) -> None:
    """
    Calcule et applique le montant ST sur le BDC selon le mode d'attribution.

    Un BDC ne peut jamais être attribué sans montant : sans cette garantie, le BDC
    compte dans les effectifs mais pèse zéro dans les totaux (Sum ignore les NULL),
    ce qui creuse un écart silencieux entre attribution et relevés.

    Raises:
        BDCIncomplet: Si aucun montant ne peut être déterminé.
    """
    if mode == "forfait":
        if not lignes_forfait:
            raise BDCIncomplet(
                "Attribution en forfait impossible : aucune ligne de prestation valide. "
                "Renseignez au moins une ligne avec une référence, une quantité et un prix unitaire."
            )

        bdc.lignes_forfait.all().delete()
        total = Decimal("0")
        for ligne in lignes_forfait:
            montant_ligne = (ligne["quantite"] * ligne["prix_unitaire"]).quantize(Decimal("0.01"))
            LigneForfaitAttribution.objects.create(
                bdc=bdc,
                prix_forfaitaire_id=ligne["prix_id"],
                quantite=ligne["quantite"],
                prix_unitaire=ligne["prix_unitaire"],
                montant=montant_ligne,
            )
            total += montant_ligne

        bdc.montant_st = total
        if bdc.montant_ht and bdc.montant_ht > 0:
            bdc.pourcentage_st = (total / bdc.montant_ht * Decimal("100")).quantize(Decimal("0.01"))
        else:
            bdc.pourcentage_st = None
        return

    if pourcentage is None:
        raise BDCIncomplet("Attribution impossible : le pourcentage ST est obligatoire en mode pourcentage.")

    # Note : si le BDC n'a pas de montant HT, montant_st reste None. Comportement
    # délibéré et couvert par test_montant_st_none_si_pas_montant_ht.
    bdc.pourcentage_st = pourcentage
    bdc.montant_st = _calculer_montant_st(bdc, pourcentage)


def attribuer_st(
    bdc: BonDeCommande,
    sous_traitant: SousTraitant,
    pourcentage: Decimal | None,
    utilisateur: User,
    commentaire: str = "",
    mode: str = "pourcentage",
    lignes_forfait: list[dict] | None = None,
    joindre_bdc: bool = True,
) -> BonDeCommande:
    """
    Attribue un BDC à un sous-traitant. Le BDC doit être en statut A_FAIRE.
    Passe le statut en EN_COURS et trace l'attribution.
    """
    if bdc.statut != StatutChoices.A_FAIRE:
        raise TransitionInvalide(
            f"Attribution impossible : le BDC est en '{bdc.get_statut_display()}', il doit être en 'À attribuer'."
        )

    _verifier_checklist_transition(bdc, StatutChoices.A_FAIRE, StatutChoices.EN_COURS)

    with transaction.atomic():
        bdc.sous_traitant = sous_traitant
        bdc.mode_attribution = mode

        _appliquer_montant_st(bdc, pourcentage, mode, lignes_forfait)

        bdc.statut = StatutChoices.EN_COURS
        bdc.save(
            update_fields=[
                "sous_traitant",
                "pourcentage_st",
                "montant_st",
                "mode_attribution",
                "statut",
                "updated_at",
            ]
        )

        HistoriqueAction.objects.create(
            bdc=bdc,
            utilisateur=utilisateur,
            action=ActionChoices.ATTRIBUTION,
            details={
                "sous_traitant": str(sous_traitant),
                "pourcentage": str(pourcentage),
                "montant_st": str(bdc.montant_st) if bdc.montant_st else None,
            },
        )

    _notifier_st_si_possible(bdc, commentaire=commentaire, joindre_bdc=joindre_bdc)

    return bdc


def reattribuer_st(
    bdc: BonDeCommande,
    nouveau_st: SousTraitant,
    pourcentage: Decimal | None,
    utilisateur: User,
    commentaire: str = "",
    mode: str = "pourcentage",
    lignes_forfait: list[dict] | None = None,
    joindre_bdc: bool = True,
) -> BonDeCommande:
    """
    Réattribue un BDC en cours à un autre sous-traitant.
    Le statut reste EN_COURS. Trace l'ancien et le nouveau ST.
    """
    if bdc.statut != StatutChoices.EN_COURS:
        raise TransitionInvalide(
            f"Réattribution impossible : le BDC est en '{bdc.get_statut_display()}', il doit être en 'En cours'."
        )

    ancien_st = str(bdc.sous_traitant) if bdc.sous_traitant else ""
    ancien_st_telephone = bdc.sous_traitant.telephone if bdc.sous_traitant else ""
    ancien_st_email = bdc.sous_traitant.email if bdc.sous_traitant else ""

    with transaction.atomic():
        bdc.sous_traitant = nouveau_st
        bdc.mode_attribution = mode

        _appliquer_montant_st(bdc, pourcentage, mode, lignes_forfait)

        bdc.save(
            update_fields=[
                "sous_traitant",
                "pourcentage_st",
                "montant_st",
                "mode_attribution",
                "updated_at",
            ]
        )

        HistoriqueAction.objects.create(
            bdc=bdc,
            utilisateur=utilisateur,
            action=ActionChoices.REATTRIBUTION,
            details={
                "ancien_st": ancien_st,
                "nouveau_st": str(nouveau_st),
                "pourcentage": str(pourcentage),
            },
        )

    _notifier_reattribution_si_possible(
        bdc, ancien_st_telephone, ancien_st_email, commentaire=commentaire, joindre_bdc=joindre_bdc
    )

    return bdc


def annuler_attribution(bdc: BonDeCommande, utilisateur: User) -> BonDeCommande:
    """
    Annule l'attribution d'un BDC en cours : retour en 'À attribuer' et remise à zéro
    complète des champs d'attribution.

    Un simple changement de statut ne suffit pas : il laisserait le BDC porter son
    ancien sous-traitant et son ancien montant. C'est aussi le passage obligé pour
    rendre un BDC attribué de nouveau supprimable.

    Raises:
        TransitionInvalide: Si le BDC n'est pas en cours, ou s'il figure dans un relevé.
    """
    if bdc.statut != StatutChoices.EN_COURS:
        raise TransitionInvalide(
            f"Annulation impossible : le BDC est en '{bdc.get_statut_display()}', il doit être en 'En cours'."
        )

    if bdc.releves_facturation.exists():
        raise TransitionInvalide(
            "Annulation impossible : ce BDC figure dans un relevé de facturation. Retirez-le d'abord du relevé."
        )

    ancien_st = str(bdc.sous_traitant) if bdc.sous_traitant else ""
    ancien_montant = str(bdc.montant_st) if bdc.montant_st is not None else None
    # Capture avant detachement : apres la transaction, bdc.sous_traitant est None.
    ancien_telephone = bdc.sous_traitant.telephone if bdc.sous_traitant else ""
    ancien_email = bdc.sous_traitant.email if bdc.sous_traitant else ""

    with transaction.atomic():
        bdc.lignes_forfait.all().delete()

        bdc.sous_traitant = None
        bdc.montant_st = None
        bdc.pourcentage_st = None
        bdc.mode_attribution = ""
        bdc.statut = StatutChoices.A_FAIRE
        bdc.save(
            update_fields=[
                "sous_traitant",
                "montant_st",
                "pourcentage_st",
                "mode_attribution",
                "statut",
                "updated_at",
            ]
        )

        HistoriqueAction.objects.create(
            bdc=bdc,
            utilisateur=utilisateur,
            action=ActionChoices.ANNULATION,
            details={
                "ancien_st": ancien_st,
                "ancien_montant_st": ancien_montant,
            },
        )

    _notifier_annulation_si_possible(bdc, ancien_telephone, ancien_email)

    return bdc


def supprimer_bdc(bdc: BonDeCommande, utilisateur: User) -> str:
    """
    Supprime définitivement un BDC. Réservé aux statuts 'À contrôler' et 'À attribuer'.

    Cas d'usage : le bailleur renvoie un bon corrigé. La suppression libère le
    numéro de BDC, ce qui permet de réimporter le bon corrigé par le circuit
    d'upload habituel.

    Au-delà de 'À attribuer', il faut d'abord annuler l'attribution : cette
    restriction garantit qu'aucun BDC présent dans un relevé ne puisse disparaître.

    Returns:
        Le numéro du BDC supprimé.

    Raises:
        TransitionInvalide: Si le statut n'autorise pas la suppression.
    """
    if bdc.statut not in (StatutChoices.A_TRAITER, StatutChoices.A_FAIRE):
        raise TransitionInvalide(
            f"Suppression impossible : le BDC est en '{bdc.get_statut_display()}'. "
            "Seuls les BDC 'À contrôler' et 'À attribuer' peuvent être supprimés. "
            "Annulez d'abord l'attribution."
        )

    numero = bdc.numero_bdc
    logger.info("Suppression du BDC %s par %s", numero, utilisateur)
    bdc.delete()
    return numero


def _notifier_st_si_possible(bdc: BonDeCommande, commentaire: str = "", joindre_bdc: bool = True) -> None:
    """Envoie les notifications SMS et email au ST, non-bloquant."""
    try:
        from apps.notifications.sms import envoyer_sms_attribution

        envoyer_sms_attribution(bdc)
    except Exception:
        logger.warning("Échec SMS attribution BDC %s", bdc.numero_bdc, exc_info=True)

    try:
        from apps.notifications.email import envoyer_email_attribution

        envoyer_email_attribution(bdc, commentaire=commentaire, joindre_bdc=joindre_bdc)
    except Exception:
        logger.warning("Échec email attribution BDC %s", bdc.numero_bdc, exc_info=True)


def _notifier_annulation_si_possible(bdc: BonDeCommande, telephone: str, email: str) -> None:
    """Prévient le sous-traitant que le BDC lui est retiré, non-bloquant."""
    try:
        from apps.notifications.sms import envoyer_sms_annulation

        envoyer_sms_annulation(bdc, telephone)
    except Exception:
        logger.warning("Échec SMS annulation BDC %s", bdc.numero_bdc, exc_info=True)

    try:
        from apps.notifications.email import envoyer_email_annulation

        envoyer_email_annulation(bdc, email)
    except Exception:
        logger.warning("Échec email annulation BDC %s", bdc.numero_bdc, exc_info=True)


def _notifier_reattribution_si_possible(
    bdc: BonDeCommande, ancien_st_telephone: str, ancien_st_email: str, commentaire: str = "", joindre_bdc: bool = True
) -> None:
    """Envoie les notifications de réattribution, non-bloquant."""
    try:
        from apps.notifications.sms import envoyer_sms_reattribution

        envoyer_sms_reattribution(bdc, ancien_st_telephone)
    except Exception:
        logger.warning("Échec SMS réattribution BDC %s", bdc.numero_bdc, exc_info=True)

    try:
        from apps.notifications.email import envoyer_email_reattribution

        envoyer_email_reattribution(bdc, ancien_st_email, commentaire=commentaire, joindre_bdc=joindre_bdc)
    except Exception:
        logger.warning("Échec email réattribution BDC %s", bdc.numero_bdc, exc_info=True)
