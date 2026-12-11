from celery import shared_task


@shared_task(ignore_result=True, soft_time_limit=20, time_limit=30)
def task_evaluate_campaign_monitoring():
    from apps.campaigns.automation import evaluate_due_rules
    return evaluate_due_rules()
