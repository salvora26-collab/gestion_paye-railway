import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0018_backfill_employee_profiles_and_roles"),
        ("hr", "0004_rename_employeeprofile_add_links"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="payslip",
            options={"ordering": ["-period", "employee__user__last_name"]},
        ),
        migrations.RemoveField(
            model_name="employeeprofile",
            name="first_name",
        ),
        migrations.RemoveField(
            model_name="employeeprofile",
            name="last_name",
        ),
        migrations.RemoveField(
            model_name="employeeprofile",
            name="email",
        ),
        migrations.RemoveField(
            model_name="employeeprofile",
            name="company",
        ),
        migrations.AlterField(
            model_name="employeeprofile",
            name="user",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="employee_profile",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="employeeprofile",
            name="leader",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="employees",
                to="accounts.companyleader",
            ),
        ),
    ]
