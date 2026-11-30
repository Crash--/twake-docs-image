from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("twake", "0007_mark_grant_invitations"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentgestures",
            name="drives_at",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
