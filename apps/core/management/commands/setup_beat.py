"""Register the current configured periodic tasks, not obsolete schedules."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_celery_beat.models import IntervalSchedule, PeriodicTask


class Command(BaseCommand):
    help = "Register current settings-based intervals in the database; preserve disabled tasks."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        entries = settings.CELERY_BEAT_SCHEDULE
        for name, item in entries.items():
            seconds = item.get("schedule")
            opts = item.get("options", {})
            if (not isinstance(seconds, (int, float)) or seconds <= 0 or int(seconds) != seconds
                    or set(opts) - {"expires"} or set(item) - {"task", "schedule", "options"}):
                raise CommandError("Unsupported schedule type; use the configured Celery scheduler: " + name)
        for name, item in entries.items():
            seconds = int(item["schedule"])
            expires = item.get("options", {}).get("expires")
            self.stdout.write(f"{name}: {seconds}s")
            if options["dry_run"]:
                continue
            interval, _ = IntervalSchedule.objects.get_or_create(every=seconds, period=IntervalSchedule.SECONDS)
            PeriodicTask.objects.update_or_create(
                name=name,
                defaults={"task": item["task"], "interval": interval, "crontab": None,
                          "solar": None, "clocked": None, "expire_seconds": expires, "expires": None},
            )
        from apps.operations.integrity_checks import periodic_task_flags
        if not options["dry_run"]:
            flags = periodic_task_flags()
            if flags["duplicate"]:
                self.stdout.write(self.style.WARNING("Duplicate enabled task names require operator review; no custom schedule was disabled."))
        self.stdout.write(self.style.SUCCESS("Schedule inventory complete."))
