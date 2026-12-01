import re

from django.db import migrations, models


def as_host(value):
    """normalize_instance of twake.models, kept here as it was."""
    host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (value or "").strip(), flags=re.IGNORECASE)
    return host.split("/", 1)[0].lower()


def instances_as_hosts(apps, schema_editor):
    for name in ("WorkplaceUser", "GrantMember"):
        model = apps.get_model("twake", name)
        for row in model.objects.exclude(workplace_fqdn="").only("pk", "workplace_fqdn"):
            host = as_host(row.workplace_fqdn)
            if host != row.workplace_fqdn:
                model.objects.filter(pk=row.pk).update(workplace_fqdn=host)


class Migration(migrations.Migration):
    dependencies = [
        ("twake", "0008_documentgestures_drives_at"),
    ]

    operations = [
        migrations.RunPython(instances_as_hosts, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="workplaceuser",
            name="workplace_fqdn",
            field=models.CharField(blank=True, db_index=True, max_length=255),
        ),
        migrations.AlterField(
            model_name="grantmember",
            name="workplace_fqdn",
            field=models.CharField(blank=True, db_index=True, max_length=255),
        ),
        migrations.AlterField(
            model_name="grantmember",
            name="sub",
            field=models.CharField(blank=True, db_index=True, max_length=255),
        ),
    ]
