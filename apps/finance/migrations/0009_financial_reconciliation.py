from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance","0008_payment_recovery")]
    operations = [
        migrations.AddField(model_name="advertisingorder",name="reconcile_attempts",field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name="advertisingorder",name="reconcile_next_at",field=models.DateTimeField(null=True,blank=True)),
        migrations.AddField(model_name="advertisingorder",name="reconcile_reason",field=models.CharField(max_length=40,blank=True,default="")),
        migrations.AddField(model_name="accountfundingtransfer",name="reconcile_attempts",field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name="accountfundingtransfer",name="reconcile_next_at",field=models.DateTimeField(null=True,blank=True)),
        migrations.AddField(model_name="accountfundingtransfer",name="reconcile_reason",field=models.CharField(max_length=40,blank=True,default="")),
        migrations.AddIndex(model_name="advertisingorder",index=models.Index(fields=["status","reconcile_next_at"],name="order_reconcile_due_idx")),
        migrations.AddIndex(model_name="accountfundingtransfer",index=models.Index(fields=["status","reconcile_next_at"],name="funding_reconcile_due_idx")),
    ]
