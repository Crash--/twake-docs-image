import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0035_mention"),
        ("twake", "0005_documentgestures"),
    ]

    operations = [
        migrations.CreateModel(
            name="ManagedInvitation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "invitation",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="twake_managed",
                        to="core.invitation",
                    ),
                ),
            ],
            options={
                "db_table": "twake_managed_invitation",
            },
        ),
    ]
