from celery import shared_task


@shared_task(ignore_result=True, soft_time_limit=30, time_limit=40)
def task_refresh_system_health():
    from apps.operations.system_health import refresh
    return refresh()


@shared_task(ignore_result=True, soft_time_limit=660, time_limit=720)
def task_process_autonomous_campaign():
    from apps.operations.autonomous_submission import process_next
    return process_next()


@shared_task(ignore_result=True, soft_time_limit=300, time_limit=360)
def task_process_direct_campaign():
    from apps.campaigns.direct_submission import process_next
    return process_next()


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def task_recover_rejected_ad_text():
    from apps.campaigns.rejection_recovery import process_next
    return process_next()


@shared_task(ignore_result=True, soft_time_limit=45, time_limit=60)
def task_autonomous_maintenance():
    from apps.operations.maintenance import run
    return run()
