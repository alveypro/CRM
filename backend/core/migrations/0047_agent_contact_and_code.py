from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0046_auditlog_audit_target_created_idx_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="agent",
            name="agent_code",
            field=models.CharField(
                blank=True,
                help_text="统一编号（唯一）",
                max_length=50,
                null=True,
                unique=True,
                verbose_name="代理商编号",
            ),
        ),
        migrations.AddField(
            model_name="agent",
            name="contact_email",
            field=models.EmailField(
                blank=True,
                help_text="可联系邮箱",
                max_length=254,
                verbose_name="联系邮箱",
            ),
        ),
        migrations.AddField(
            model_name="agent",
            name="contact_name",
            field=models.CharField(
                blank=True,
                help_text="主要联系人姓名",
                max_length=100,
                verbose_name="联系人",
            ),
        ),
        migrations.AddField(
            model_name="agent",
            name="contact_phone",
            field=models.CharField(
                blank=True,
                help_text="可联系手机号/座机",
                max_length=50,
                verbose_name="联系电话",
            ),
        ),
    ]
