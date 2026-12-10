from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0020_nullable_historical_tax_deductions"),
    ]

    operations = [
        migrations.AddField(
            model_name="payslip",
            name="cac_irpp",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                default=None,
                max_digits=12,
                null=True,
                verbose_name="CAC IRPP",
            ),
        ),
    ]
