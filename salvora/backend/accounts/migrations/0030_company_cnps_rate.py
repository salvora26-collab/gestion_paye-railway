from decimal import Decimal

from django.db import migrations, models
from django.core.validators import MaxValueValidator, MinValueValidator


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0029_company_city_company_cnps_employer_number_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="company",
            name="cnps_rate",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("4.20"),
                help_text="Taux de cotisation CNPS appliqué aux bulletins de paie de cette entreprise.",
                max_digits=5,
                validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
                verbose_name="Taux CNPS (%)",
            ),
        ),
    ]
