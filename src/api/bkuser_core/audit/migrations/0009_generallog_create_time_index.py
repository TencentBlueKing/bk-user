from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0008_alter_login_reason"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="generallog",
            index=models.Index(fields=["create_time"], name="audit_generallog_ct_idx"),
        ),
    ]
