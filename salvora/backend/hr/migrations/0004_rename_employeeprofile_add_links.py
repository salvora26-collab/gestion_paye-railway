import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0017_role"),
        ("hr", "0003_service_unique_per_company"),
    ]

    operations = [
        migrations.RenameModel(
            old_name="Employee",
            new_name="EmployeeProfile",
        ),
        migrations.AddField(
            model_name="employeeprofile",
            name="user",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="employee_profile",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="employeeprofile",
            name="leader",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="employees",
                to="accounts.companyleader",
            ),
        ),
        migrations.AlterModelOptions(
            name="employeeprofile",
            options={"ordering": ["user__last_name", "user__first_name"]},
        ),
    ]
