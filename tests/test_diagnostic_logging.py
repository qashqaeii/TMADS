import logging
import sys
from apps.core.diagnostic_logging import SafeDiagnosticFormatter


def test_diagnostics_omit_exception_values_and_arbitrary_messages():
    try:
        raise RuntimeError("SECRET_TOKEN_TEST")
    except RuntimeError:
        record = logging.LogRecord("gramads.diagnostics", logging.ERROR, __file__, 1,
                                   "SECRET_BODY_TEST", (), sys.exc_info())
    record.event = "remote_execution_failed"
    record.stage = "write_or_confirmation"
    result = SafeDiagnosticFormatter().format(record)
    assert "RuntimeError" in result
    assert "remote_execution_failed" in result
    assert "test_diagnostics_omit_exception_values" in result
    assert "SECRET_TOKEN_TEST" not in result
    assert "SECRET_BODY_TEST" not in result


def test_database_error_code_without_raw_message():
    from django.db import OperationalError
    try:
        raise OperationalError(1205, "PRIVATE_SQL_TEXT")
    except OperationalError:
        record = logging.LogRecord("gramads.diagnostics", logging.ERROR, __file__, 1,
                                   "ignored", (), sys.exc_info())
    result = SafeDiagnosticFormatter().format(record)
    assert "db_error_code=1205" in result
    assert "PRIVATE_SQL_TEXT" not in result
