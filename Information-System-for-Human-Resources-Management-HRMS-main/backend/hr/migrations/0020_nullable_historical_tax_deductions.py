from django.db import migrations, models


def mark_previous_payslips_as_missing(apps, schema_editor):
    Payslip = apps.get_model("hr", "Payslip")
    Payslip.objects.using(schema_editor.connection.alias).update(
        audiovisual_fee=None,
        irpp_ts_rate=None,
        irpp_ts_amount=None,
        tdl_amount=None,
    )


def restore_missing_payslips_as_zero(apps, schema_editor):
    Payslip = apps.get_model("hr", "Payslip")
    Payslip.objects.using(schema_editor.connection.alias).update(
        audiovisual_fee=0,
        irpp_ts_rate=0,
        irpp_ts_amount=0,
        tdl_amount=0,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0019_payslip_tax_deductions"),
    ]

    operations = [
        migrations.AlterField(
            model_name="payslip",
            name="audiovisual_fee",
            field=models.DecimalField(
                blank=True, decimal_places=2, default=None, max_digits=12, null=True,
                verbose_name="Redevance audiovisuelle",
            ),
        ),
        migrations.AlterField(
            model_name="payslip",
            name="irpp_ts_rate",
            field=models.DecimalField(
                blank=True, decimal_places=2, default=None, max_digits=4, null=True,
                verbose_name="Taux IRPP/TS (%)",
            ),
        ),
        migrations.AlterField(
            model_name="payslip",
            name="irpp_ts_amount",
            field=models.DecimalField(
                blank=True, decimal_places=2, default=None, max_digits=12, null=True,
                verbose_name="Montant IRPP/TS",
            ),
        ),
        migrations.AlterField(
            model_name="payslip",
            name="tdl_amount",
            field=models.DecimalField(
                blank=True, decimal_places=2, default=None, max_digits=12, null=True, verbose_name="TDL",
            ),
        ),
        migrations.RunPython(mark_previous_payslips_as_missing, restore_missing_payslips_as_zero),
    ]
