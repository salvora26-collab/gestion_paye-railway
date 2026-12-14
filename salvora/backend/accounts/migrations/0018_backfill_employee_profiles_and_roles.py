import django.db.models.deletion
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations, models


ROLE_LABELS = {
    "super_admin": (
        "Administrateur de la plateforme",
        "Gestion globale de la plateforme et des entreprises.",
    ),
    "company_admin": (
        "Administrateur de compte entreprise",
        "Administration des comptes et des opérations de son entreprise.",
    ),
    "hr_manager": (
        "Responsable Capital Humain",
        "Gestion des dossiers employés, contrats, congés et recrutement.",
    ),
    "payroll_manager": (
        "Responsable Paie et Conformité",
        "Préparation, contrôle et validation de la paie.",
    ),
}


def backfill_employee_profiles(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    CompanyLeader = apps.get_model("accounts", "CompanyLeader")
    EmployeeProfile = apps.get_model("hr", "EmployeeProfile")
    db = schema_editor.connection.alias

    if User.objects.using(db).filter(role="manager").exists():
        raise RuntimeError(
            "Des comptes utilisent encore le rôle 'manager'. Attribuez-leur "
            "un des quatre rôles conservés avant d'appliquer cette migration."
        )
    unsupported_roles = (
        User.objects.using(db)
        .exclude(role__in=["", "employee", *ROLE_LABELS])
        .values_list("role", flat=True)
        .distinct()
    )
    if unsupported_roles.exists():
        roles = ", ".join(sorted(unsupported_roles))
        raise RuntimeError(
            f"Des comptes utilisent des rôles non pris en charge ({roles}). "
            "Attribuez-leur un des quatre rôles conservés avant d'appliquer cette migration."
        )
    unlinked_employee_users = User.objects.using(db).filter(role="employee", employee__isnull=True)
    for employee_user in unlinked_employee_users:
        if not EmployeeProfile.objects.using(db).filter(email__iexact=employee_user.email).exists():
            raise RuntimeError(
                f"Le compte {employee_user.pk} au rôle 'employee' n'est relié à aucun "
                "dossier employé correspondant. Créez ou rattachez son dossier avant "
                "d'appliquer cette migration."
            )
    if CompanyLeader.objects.using(db).filter(user__isnull=True).exists():
        raise RuntimeError(
            "Chaque dirigeant doit être lié à un compte utilisateur avant "
            "d'appliquer cette migration."
        )

    for profile in EmployeeProfile.objects.using(db).select_related("service"):
        service_company_id = profile.service.company_id
        company_id = profile.company_id or service_company_id
        if company_id is None:
            raise RuntimeError(
                f"Le dossier employé {profile.pk} n'a pas d'entreprise "
                "et son service n'est rattaché à aucune entreprise."
            )
        if service_company_id != company_id:
            raise RuntimeError(
                f"Le dossier employé {profile.pk} et son service appartiennent "
                "à des entreprises différentes."
            )

        email = profile.email.strip().lower()
        user = User.objects.using(db).filter(employee_id=profile.pk).first()
        if user is None:
            matching_users = list(
                User.objects.using(db).filter(email__iexact=email).order_by("pk")[:2]
            )
            if len(matching_users) > 1:
                raise RuntimeError(
                    f"Plusieurs comptes utilisent l'adresse {email}; "
                    "rattachez manuellement ce dossier."
                )
            user = matching_users[0] if matching_users else None
        if user is None:
            if User.objects.using(db).filter(username__iexact=email).exists():
                raise RuntimeError(
                    f"Le nom de connexion {email} est déjà utilisé par un autre compte."
                )
            user = User(
                username=email,
                email=email,
                first_name=profile.first_name,
                last_name=profile.last_name,
                role="",
                company_id=company_id,
                is_active=profile.status == "active",
                must_change_password=True,
                password=make_password(None),
            )
            user.save(using=db)
        else:
            if user.employee_id not in (None, profile.pk):
                raise RuntimeError(
                    f"Le compte {user.pk} est déjà rattaché à un autre dossier employé."
                )
            if user.is_superuser or user.role == "super_admin":
                raise RuntimeError(
                    f"Le compte {user.pk} est un compte administrateur de plateforme "
                    "et ne peut pas être rattaché à un dossier employé."
                )
            email_conflict = User.objects.using(db).filter(email__iexact=email).exclude(pk=user.pk).exists()
            if email_conflict:
                raise RuntimeError(
                    f"L'adresse {email} est déjà utilisée par un autre compte."
                )
            if user.company_id not in (None, company_id):
                raise RuntimeError(
                    f"Le compte de l'employé {profile.pk} et son dossier "
                    "appartiennent à des entreprises différentes."
                )
            user.email = email
            user.first_name = profile.first_name
            user.last_name = profile.last_name
            user.company_id = company_id
            if user.role == "employee":
                user.role = ""
            user.save(using=db)

        linked_leader_id = user.company_leader_id
        if linked_leader_id:
            leader = CompanyLeader.objects.using(db).filter(
                pk=linked_leader_id, company_id=company_id
            ).first()
        else:
            leaders = CompanyLeader.objects.using(db).filter(company_id=company_id)
            leader = leaders.first() if leaders.count() == 1 else None
        if leader is None:
            raise RuntimeError(
                f"L'employé {profile.pk} doit être rattaché à un dirigeant "
                f"unique de l'entreprise {company_id}."
            )
        if leader.user.company_id != company_id:
            raise RuntimeError(
                f"Le compte du dirigeant {leader.pk} n'est pas rattaché "
                f"à l'entreprise {company_id}."
            )

        profile.user_id = user.pk
        profile.leader_id = leader.pk
        profile.save(using=db, update_fields=["user", "leader"])


def update_role_catalog(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    db = schema_editor.connection.alias
    for code, (label, description) in ROLE_LABELS.items():
        Role.objects.using(db).update_or_create(
            code=code,
            defaults={"libelle": label, "description": description, "actif": True},
        )
    Role.objects.using(db).exclude(code__in=ROLE_LABELS).delete()


def clear_role_catalog(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.using(schema_editor.connection.alias).all().delete()


def restore_employee_links(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    EmployeeProfile = apps.get_model("hr", "EmployeeProfile")
    db = schema_editor.connection.alias

    for profile in EmployeeProfile.objects.using(db).all():
        user = User.objects.using(db).get(pk=profile.user_id)
        user.employee_id = profile.pk
        if not user.role:
            user.role = "employee"
        user.save(using=db, update_fields=["employee", "role"])


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0017_role"),
        ("hr", "0004_rename_employeeprofile_add_links"),
    ]

    operations = [
        migrations.RunPython(backfill_employee_profiles, restore_employee_links),
        migrations.RemoveField(
            model_name="user",
            name="employee",
        ),
        migrations.AlterField(
            model_name="companyleader",
            name="user",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="company_leader_profile",
                to=settings.AUTH_USER_MODEL,
                verbose_name="compte email du propriétaire (connexion)",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.CharField(
                blank=True,
                choices=[
                    ("super_admin", "Administrateur de la plateforme"),
                    ("company_admin", "Administrateur de compte entreprise"),
                    ("hr_manager", "Responsable Capital Humain"),
                    ("payroll_manager", "Responsable Paie et Conformité"),
                ],
                default="",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="role",
            name="code",
            field=models.CharField(
                help_text="Identifiant technique : super_admin, company_admin, hr_manager ou payroll_manager.",
                max_length=20,
                unique=True,
                verbose_name="code",
            ),
        ),
        migrations.RunPython(update_role_catalog, clear_role_catalog),
    ]
