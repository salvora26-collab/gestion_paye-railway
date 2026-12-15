from django.db import migrations, models
import django.db.models.deletion


def fill_or_clean_companies(apps, schema_editor):
    """Remplit ou supprime les entreprises sans directeur avant de rendre le champ obligatoire."""
    Company = apps.get_model("accounts", "Company")
    CompanyLeader = apps.get_model("accounts", "CompanyLeader")
    db_alias = schema_editor.connection.alias

    leader = CompanyLeader.objects.using(db_alias).first()

    if leader:
        # Assigne le premier dirigeant disponible aux entreprises sans director
        Company.objects.using(db_alias).filter(director__isnull=True).update(director=leader)
    else:
        # Aucun dirigeant n'existe : on supprime les entreprises orphelines
        Company.objects.using(db_alias).filter(director__isnull=True).delete()


class Migration(migrations.Migration):

    # Data update and ALTER TABLE on the same table cannot share one Postgres
    # transaction (pending deferred FK trigger events).
    atomic = False

    dependencies = [
        ("accounts", "0021_remove_company_director_last_name_company_director"),
    ]

    operations = [
        # Étape 1 : remplir ou supprimer les entreprises sans directeur
        migrations.RunPython(fill_or_clean_companies, migrations.RunPython.noop),
        # Étape 2 : rendre le champ non-nullable et protégé à la suppression
        migrations.AlterField(
            model_name="company",
            name="director",
            field=models.ForeignKey(
                blank=False,
                help_text="Sélectionnez un dirigeant existant dans la liste.",
                null=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="directed_companies",
                to="accounts.companyleader",
                verbose_name="dirigeant",
            ),
        ),
    ]
