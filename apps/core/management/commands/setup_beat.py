"""Register the current configured periodic tasks, not obsolete schedules."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_celery_beat.models import IntervalSchedule, PeriodicTask
from apps.core.beat_config import expiry_seconds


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
                    or set(opts) - {"expire_seconds"} or set(item) - {"task", "schedule", "options"}):
                raise CommandError("Unsupported DatabaseScheduler configuration: " + name)
            try:
                expiry_seconds(item)
            except ValueError as exc:
                raise CommandError(f"{name}: {exc}") from exc
        for name, item in entries.items():
            seconds = int(item["schedule"])
            expires = expiry_seconds(item)
            self.stdout.write(f"{name}: {seconds}s | expiry={expires if expires is not None else 'none'}")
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
