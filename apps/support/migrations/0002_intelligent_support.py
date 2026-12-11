from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("support","0001_initial")]
    operations = [
        migrations.AddField(model_name="supportticket",name="related_payment_id",field=models.UUIDField(null=True,blank=True)),
        migrations.AddField(model_name="supportticket",name="category",field=models.CharField(max_length=16,default="general",choices=[("general","عمومی"),("payment","پرداخت و شارژ"),("wallet","کیف پول و اعتبار"),("campaign","وضعیت کمپین"),("rejection","رد تبلیغ"),("refund","لغو و بازپرداخت"),("account","حساب تلگرام"),("settings","مدیریت تبلیغ")])),
        migrations.AddField(model_name="supportticket",name="triage_reason",field=models.CharField(max_length=48,blank=True,default="")),
        migrations.AddField(model_name="supportticket",name="request_key",field=models.UUIDField(null=True,blank=True)),
        migrations.AddField(model_name="supportticket",name="request_digest",field=models.CharField(max_length=64,blank=True,default="")),
        migrations.AddConstraint(model_name="supportticket",constraint=models.UniqueConstraint(fields=["customer","request_key"],name="uq_support_customer_request")),
        migrations.AddIndex(model_name="supportticket",index=models.Index(fields=["status","category"],name="support_status_category_idx")),
    ]
