"""
Crée le bailleur CDC Habitat, dont les bons de commande sont désormais
analysés automatiquement par CDCParser.
"""

from django.db import migrations


def creer_bailleur_cdc(apps, schema_editor):
    Bailleur = apps.get_model("bdc", "Bailleur")
    Bailleur.objects.get_or_create(code="CDC", defaults={"nom": "CDC Habitat"})


def supprimer_bailleur_cdc(apps, schema_editor):
    """Ne supprime le bailleur que s'il n'est rattaché à aucun bon de commande."""
    Bailleur = apps.get_model("bdc", "Bailleur")
    Bailleur.objects.filter(code="CDC", bons_de_commande__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("bdc", "0020_ligneprestation_reference"),
    ]

    operations = [
        migrations.RunPython(creer_bailleur_cdc, supprimer_bailleur_cdc),
    ]
