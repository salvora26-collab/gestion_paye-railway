from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0028_company_monthly_working_days"),
    ]

    operations = [
        migrations.AddField(
            model_name="company",
            name="city",
            field=models.CharField(blank=True, max_length=100, verbose_name="ville"),
        ),
        migrations.AddField(
            model_name="company",
            name="cnps_employer_number",
            field=models.CharField(blank=True, max_length=50, verbose_name="numéro CNPS employeur"),
        ),
        migrations.AddField(
            model_name="company",
            name="email",
            field=models.EmailField(blank=True, max_length=254, verbose_name="adresse e-mail"),
        ),
        migrations.AddField(
            model_name="company",
            name="phone",
            field=models.CharField(blank=True, max_length=30, verbose_name="téléphone"),
        ),
    ]
