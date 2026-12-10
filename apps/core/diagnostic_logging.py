"""Private operational diagnostics: no request bodies, secrets, or exception values."""
import logging
import os
import traceback
from logging.handlers import WatchedFileHandler
from pathlib import Path


class SafeDiagnosticFormatter(logging.Formatter):
    def format(self, record):
        # Do not render arbitrary messages, exception values, locals, or source lines.
        # Only explicitly controlled event metadata is included.
        request = getattr(record, "request", None)
        match = getattr(request, "resolver_match", None)
        event = getattr(record, "event", "django_error")
        parts = [self.formatTime(record, "%Y-%m-%d %H:%M:%S"), record.levelname, record.name,
                 "event=" + str(event), "pid=" + str(record.process)]
        for key, value in (
            ("method", getattr(request, "method", getattr(record, "method", None))),
            ("route", getattr(match, "view_name", None) or getattr(record, "route", None)),
            ("status", getattr(record, "status_code", None)),
            ("duration_ms", getattr(record, "duration_ms", None)),
            ("operation_id", getattr(record, "operation_id", None)),
            ("stage", getattr(record, "stage", None)),
        ):
            if value is not None:
                parts.append(key + "=" + str(value).replace("\n", "").replace("\r", "")[:160])
        if record.exc_info and record.exc_info[0]:
            exc_type, exc, tb = record.exc_info
            parts.append("exception=" + exc_type.__name__)
            # Numeric database error codes only, never SQL or raw exception messages.
            from django.db import DatabaseError
            seen = set()
            current = exc
            while current is not None and id(current) not in seen:
                seen.add(id(current))
                if isinstance(current, DatabaseError):
                    for candidate in (current, current.__cause__):
                        args = getattr(candidate, "args", ())
                        if args and type(args[0]) is int and 0 <= args[0] <= 99999:
                            parts.append("db_error_code=" + str(args[0]))
                            break
                    break
                current = current.__cause__
            for frame in traceback.extract_tb(tb):
                parts.append("\n  " + frame.filename + ":" + str(frame.lineno) + " in " + frame.name)
        return " ".join(parts)


def private_file_handler(filename):
    """External logrotate handles rotation safely across Gunicorn/Celery processes."""
    path = Path(filename)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        return WatchedFileHandler(path, encoding="utf-8")
    except OSError:
        # Keep the application available; the paired console handler still logs.
        import sys
        print("GramAds: private diagnostic file unavailable; check logs directory permissions.", file=sys.stderr)
        return logging.NullHandler()
