#!/usr/bin/env python3
"""Run committed source in a disposable, credential-free local test workspace.

This is an offline smoke/regression runner, not a security sandbox or a
replacement for a separate MySQL/Redis integration environment.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FOCUS = (
    "tests/test_autonomous_campaign_processing.py",
    "tests/test_direct_submission.py",
    "tests/test_order_cancellation.py",
    "tests/test_payment_integrity.py",
    "tests/test_financial_stress.py",
    "tests/test_payment_recovery.py",
    "tests/test_payment_gateway_contract.py",
    "tests/test_automatic_budget.py",
    "tests/test_native_budget.py",
    "tests/test_financial_recovery.py",
    "tests/test_funding_reconciliation.py",
    "tests/test_refunds.py",
    "tests/test_rejection_recovery.py",
    "tests/test_treasury_protection.py",
    "tests/test_treasury_cache_clock.py",
    "tests/test_autonomous_maintenance.py",
    "tests/test_exception_command_center.py",
    "tests/test_telegram_ads_connections.py",
    "tests/test_telegram_bot.py",
    "tests/test_security.py",
    "tests/test_submission_safety.py",
)

BOOTSTRAP = """
import sys

def block_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyaddr", "socket.sendto", "socket.getnameinfo"}:
        raise RuntimeError("Network is disabled in the isolated quality runner")

sys.addaudithook(block_network)
import pytest
raise SystemExit(pytest.main(sys.argv[1:]))
"""


def isolated_env(work):
    # Never inherit DATABASE_URL, production settings, tokens, proxy settings,
    # PYTHONPATH, Redis URLs or any credentials from the operator environment.
    env = {
        "PATH": os.defpath,
        "HOME": str(work / "home"),
        "TMPDIR": str(work / "tmp"),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "DJANGO_SETTINGS_MODULE": "config.settings.local",
        "APP_ENV": "LOCAL",
        "SECRET_KEY": "dev-isolated-quality-only-not-for-deployment",
        "DATABASE_URL": "sqlite:///" + str(work / "quality.sqlite3"),
        "CELERY_BROKER_URL": "memory://",
        "CELERY_RESULT_BACKEND": "cache+memory://",
        "PAYMENT_GATEWAY": "fake",
        "PAYMENT_FAKE_ENABLED": "true",
        "NOBITEX_API_BASE_URL": "http://127.0.0.1:1",
        "NOBITEX_HTTP_TIMEOUT_SECONDS": "1",
        "NOBITEX_HTTP_RETRIES": "0",
    }
    if os.name == "nt":
        for key in ("SystemRoot", "WINDIR"):
            if key in os.environ:
                env[key] = os.environ[key]
        env["TEMP"] = env["TMP"] = str(work / "tmp")
        env["USERPROFILE"] = str(work / "home")
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Run every Python test instead of focused regressions.")
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with tempfile.TemporaryDirectory(prefix="gramads-quality-") as tmp:
        work = Path(tmp)
        source = work / "source"
        source.mkdir()
        (work / "home").mkdir()
        (work / "tmp").mkdir()
        archive = work / "source.tar"
        # git archive includes only committed files, not the operator's working
        # tree, .env, media, runtime session files or untracked databases.
        subprocess.run(["git", "archive", "--format=tar", "--output", str(archive), revision],
                       cwd=ROOT, check=True)
        with tarfile.open(archive) as bundle:
            for entry in bundle.getmembers():
                path = Path(entry.name)
                if (entry.issym() or entry.islnk() or
                        path.name == ".env" or path.suffix in {".session", ".sqlite3"} or
                        (path.parts and path.parts[0] in {"runtime", "media", "logs", "staticfiles"})):
                    raise RuntimeError("Unexpected runtime file or link in committed archive")
            bundle.extractall(source, filter="data")
        archive.unlink()
        env = isolated_env(work)
        print(f"Testing committed revision {revision} in an isolated SQLite workspace.", flush=True)
        print("No inherited credentials; Python network access blocked. MySQL-specific tests may skip.", flush=True)
        command = [sys.executable, "-c", BOOTSTRAP, "-ra", "--tb=short",
                   "--ds=config.settings.local", "--create-db"]
        command.extend(["tests"] if args.all else FOCUS)
        return subprocess.run(command, cwd=source, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
