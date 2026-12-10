from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0018_payslip_social_security_rate"),
    ]

    operations = [
        migrations.AddField(
            model_name="payslip",
            name="audiovisual_fee",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name="Redevance audiovisuelle"),
        ),
        migrations.AddField(
            model_name="payslip",
            name="irpp_ts_rate",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=4, verbose_name="Taux IRPP/TS (%)"),
        ),
        migrations.AddField(
            model_name="payslip",
            name="irpp_ts_amount",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name="Montant IRPP/TS"),
        ),
        migrations.AddField(
            model_name="payslip",
            name="tdl_amount",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name="TDL"),
        ),
    ]
