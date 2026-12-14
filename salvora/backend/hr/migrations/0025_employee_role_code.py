from django.db import migrations, models


def normalize_employee_profile_roles(apps, schema_editor):
    EmployeeProfile = apps.get_model("hr", "EmployeeProfile")
    EmployeeProfile.objects.using(schema_editor.connection.alias).filter(role="").update(
        role="employee"
    )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0032_employee_role_code"),
        ("hr", "0024_service_manager"),
    ]

    operations = [
        migrations.RunPython(
            normalize_employee_profile_roles,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="employeeprofile",
            name="role",
            field=models.CharField(
                choices=[
                    ("employee", "Collaborateur"),
                    ("super_admin", "Administrateur de la plateforme"),
                    ("company_admin", "Administrateur de compte entreprise"),
                    ("hr_manager", "Responsable Capital Humain"),
                    ("payroll_manager", "Responsable Paie et Conformité"),
                ],
                default="employee",
                max_length=20,
            ),
        ),
    ]
