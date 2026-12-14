from django.db import migrations, models


def normalize_employee_roles(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.using(schema_editor.connection.alias).filter(role="").update(role="employee")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0031_company_rccm"),
    ]

    operations = [
        migrations.RunPython(normalize_employee_roles, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.CharField(
                choices=[
                    ("super_admin", "Superadministrateur"),
                    ("company_admin", "Administrateur d'entreprise"),
                    ("hr_manager", "Responsable Capital Humain (RH)"),
                    ("payroll_manager", "Responsable Paie et Conformité"),
                    ("manager", "Responsable de département"),
                    ("employee", "Employé"),
                ],
                default="employee",
                max_length=20,
            ),
        ),
    ]
