from celery import shared_task


@shared_task(ignore_result=True, soft_time_limit=30, time_limit=40)
def task_refresh_system_health():
    from apps.operations.system_health import refresh
    return refresh()
