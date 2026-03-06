from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0037_sms_send_task_limits"),
    ]

    operations = [
        migrations.CreateModel(
            name="PerformanceWeight",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, help_text="记录创建时间", verbose_name="创建时间")),
                ("updated_at", models.DateTimeField(auto_now=True, help_text="记录最后更新时间", verbose_name="更新时间")),
                ("sla_weight", models.FloatField(default=0.4, verbose_name="SLA权重")),
                ("complaint_weight", models.FloatField(default=0.3, verbose_name="投诉权重")),
                ("close_weight", models.FloatField(default=0.3, verbose_name="结案时长权重")),
                ("max_close_hours", models.PositiveIntegerField(default=168, verbose_name="结案时长上限(小时)")),
                ("active", models.BooleanField(default=True, verbose_name="是否启用")),
                ("tenant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to="core.tenant", verbose_name="租户")),
            ],
            options={
                "verbose_name": "绩效权重",
                "verbose_name_plural": "绩效权重",
            },
        ),
    ]
