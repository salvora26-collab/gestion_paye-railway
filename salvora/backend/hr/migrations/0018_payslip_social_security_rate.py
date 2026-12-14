from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0017_contract_tdl_amount"),
    ]

    operations = [
        migrations.AddField(
            model_name="payslip",
            name="social_security_rate",
            field=models.DecimalField(decimal_places=4, default=Decimal("0.0900"), max_digits=5),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="payslip",
            name="social_security_rate",
            field=models.DecimalField(decimal_places=4, default=Decimal("0.0420"), max_digits=5),
        ),
    ]
