# Data migration: insertion des 6 rôles initiaux configurables depuis l'admin Django

from django.db import migrations


ROLES_INITIAUX = [
    ("super_admin", "Superadministrateur", "Accès global à toutes les entreprises et fonctionnalités.", True),
    ("company_admin", "Administrateur d'entreprise", "Responsable de l'entreprise ou créateur de l'entreprise. Gère les utilisateurs, rôles et référentiels de son entreprise.", True),
    ("hr_manager", "Responsable RH", "Dossiers salariés, contrats, congés, recrutement et mouvements.", True),
    ("payroll_manager", "Responsable paie et comptabilité", "Préparation, simulation, contrôle et édition des bulletins.", True),
    ("manager", "Responsable de département", "Responsable de département créé par l'administrateur d'entreprise.", True),
    ("employee", "Employé", "Consultation de ses informations, bulletins, documents et demandes.", True),
]


def creer_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    for code, libelle, description, actif in ROLES_INITIAUX:
        Role.objects.get_or_create(
            code=code,
            defaults={"libelle": libelle, "description": description, "actif": actif},
        )


def supprimer_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.filter(code__in=[r[0] for r in ROLES_INITIAUX]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0010_role"),
    ]

    operations = [
        migrations.RunPython(creer_roles, supprimer_roles),
    ]
