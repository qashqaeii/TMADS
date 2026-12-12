#!/usr/bin/env bash
# Safe observational checks. No migrations, service restarts or external provider writes.
set -uo pipefail
cd "$(dirname "$0")/.."
status=0
if [[ $# -gt 2 ]]; then
  echo 'Usage: bash deploy/check-release.sh [https://origin [absolute-private-backup-directory]]' >&2
  exit 2
fi
run() { printf '\n--- %s ---\n' "$1"; shift; "$@" || status=1; }
python=".venv/bin/python"
[[ -x "$python" ]] || { echo 'Project virtualenv is missing' >&2; exit 2; }
export DJANGO_SETTINGS_MODULE=config.settings.production APP_ENV=PRODUCTION
run 'Django production settings' "$python" manage.py check --deploy
run 'Pending migrations' "$python" manage.py migrate --check
run 'Local release audit' "$python" manage.py gramads_release_audit
run 'Live local maintenance probe' "$python" manage.py maintenance_status --probe --strict
printf '\n--- Configured automation gates (CLI settings, not live process environment) ---\n'
"$python" - <<'PY' || status=1
import django
django.setup()
from django.conf import settings
from apps.operations.release_checks import readiness_summary

report = readiness_summary()
for item in report["items"]:
    print(f"{item.key}: {item.state}")
print("External evidence pending; this is not a production certification.")
for name in (
    "TELEGRAM_ADS_WRITE_ENABLED", "TELEGRAM_ADS_PAID_SUBMISSION_ENABLED",
    "TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED", "TELEGRAM_ADS_CUSTOMER_ASSETS_ENABLED",
    "GRAMADS_AUTO_SUBMISSION_ENABLED", "GRAMADS_AUTO_ACCOUNT_ENABLED",
    "GRAMADS_AUTO_CANCEL_ENABLED", "GRAMADS_PAYMENT_RECOVERY_ENABLED",
    "GRAMADS_DIRECT_SELF_SERVICE_ENABLED", "GRAMADS_AUTO_BUDGET_ENABLED",
    "GRAMADS_NATIVE_BUDGET_ENABLED", "GRAMADS_AUTO_MANAGED_DECREASE_ENABLED",
    "GRAMADS_AUTO_FINANCIAL_RECONCILIATION_ENABLED",
    "GRAMADS_REJECTION_RECOVERY_ENABLED", "GRAMADS_TREASURY_PROTECTION_ENABLED",
    "GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED",
    "GRAMADS_MAINTENANCE_SESSION_CLEANUP_ENABLED",
    "GRAMADS_SMART_AUTO_PAUSE_ENABLED",
):
    print(f"{name}={'on' if getattr(settings, name, False) else 'off'}")
for name in ("GRAMADS_AUTO_SUBMISSION_MAX_IRR", "GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR",
             "GRAMADS_AUTO_ACCOUNT_DAILY_MAX", "GRAMADS_AUTO_BUDGET_MAX_IRR"):
    print(f"{name}={int(getattr(settings, name, 0))}")
# Only mandatory local configuration blocks this observational check;
# intentionally disabled feature gates and external evidence remain explicit.
if any(item.state != "ready" for item in report["items"]
       if item.key in {"settings", "database", "payment"}):
    raise SystemExit(1)
PY
run 'Systemd state' systemctl is-active gramads-web.service gramads-worker.service gramads-beat.service gramads-redis.service
run 'Service restarts and memory' systemctl show gramads-web.service gramads-worker.service gramads-beat.service gramads-redis.service -p Id -p ActiveState -p SubState -p NRestarts -p MemoryCurrent
printf '\n--- Boot persistence ---\n'
for service in gramads-web.service gramads-worker.service gramads-beat.service gramads-redis.service; do
  state=$(systemctl is-enabled "$service" 2>/dev/null) || true
  printf '%s: %s\n' "$service" "${state:-unknown}"
  [[ "$state" = enabled ]] || status=1
done
if command -v apache2ctl >/dev/null; then
  run 'Apache configuration' apache2ctl configtest
else
  echo 'Apache configuration check unavailable' >&2; status=1
fi
run 'Disk capacity' df -h .
run 'Memory capacity' free -h
# The optional URL is the operator's own origin; no credentials, redirects, payment or campaign requests.
if [[ $# -ge 1 ]]; then
  origin=${1%/}
  if [[ "$origin" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?$ ]]; then
    for path in / /accounts/login/; do
      for attempt in 1 2 3; do
        printf '\n--- Public read %s sample %s ---\n' "$path" "$attempt"
        if result=$(curl --silent --show-error --fail --max-time 15 --output /dev/null --write-out 'http=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s' "$origin$path"); then
          printf '%s\n' "$result"
          [[ "$result" == http=200\ * ]] || status=1
        else
          status=1
        fi
      done
    done
  else
    echo 'Origin must be a bare HTTPS origin' >&2; status=1
  fi
fi
else_backup_note() {
  echo 'Backup verification: pending (supply an existing backup archive directory as argument 2).'
}
if [[ $# -eq 2 ]]; then
  backup=$2
  printf '\n--- Backup archive integrity (not a restore test) ---\n'
  if [[ "$backup" = /* && -d "$backup" && ! -L "$backup" &&
        "$(stat -c %a -- "$backup")" = 700 &&
        -f "$backup/database.sql.gz" && ! -L "$backup/database.sql.gz" &&
        -f "$backup/SHA256SUMS" && ! -L "$backup/SHA256SUMS" &&
        "$(stat -c %a -- "$backup/database.sql.gz")" = 600 &&
        "$(stat -c %a -- "$backup/SHA256SUMS")" = 600 &&
        -s "$backup/database.sql.gz" ]] &&
      gzip -t -- "$backup/database.sql.gz" &&
      expected=$(cat -- "$backup/SHA256SUMS") &&
      [[ "$expected" =~ ^[0-9a-f]{64}\ \ database\.sql\.gz$ ]] &&
      actual=$(cd "$backup" && sha256sum database.sql.gz) &&
      [[ "$actual" = "$expected" ]]; then
    echo 'Backup archive: gzip and SHA256 verified; restoration and off-host copy remain unverified.'
  else
    echo 'Backup archive verification failed; no file modified.' >&2
    status=1
  fi
else
  else_backup_note
fi
echo 'Exit status covers executed local checks only; external verification remains required.'
exit "$status"
