from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0048_repairpart"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="org_scope",
            field=models.CharField(
                choices=[("xinnai", "新奈"), ("agent", "代理商")],
                default="xinnai",
                help_text="新奈/代理商",
                max_length=20,
                verbose_name="组织属性",
            ),
        ),
    ]
