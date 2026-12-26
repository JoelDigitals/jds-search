from django.db import migrations, models


def add_missing_column(apps, schema_editor):
    """Some databases got 0006 before the field "spent" was part of it."""
    AdCampaign = apps.get_model("search", "AdCampaign")
    table = AdCampaign._meta.db_table
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        columns = {column.name for column in connection.introspection.get_table_description(cursor, table)}
    if "spent" in columns:
        return
    schema_editor.add_field(AdCampaign, AdCampaign._meta.get_field("spent"))
    AdCampaign.objects.using(connection.alias).update(spent=models.F("clicks") * models.F("cost_per_click"))


class Migration(migrations.Migration):

    dependencies = [
        ("search", "0006_ads_keywords_and_metadata"),
    ]

    operations = [
        migrations.RunPython(add_missing_column, migrations.RunPython.noop),
    ]
