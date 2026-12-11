#!/usr/bin/env bash
# Safe observational checks. No migrations, service restarts or external provider writes.
set -uo pipefail
cd "$(dirname "$0")/.."
status=0
run() { printf '\n--- %s ---\n' "$1"; shift; "$@" || status=1; }
python=".venv/bin/python"
[[ -x "$python" ]] || { echo 'Project virtualenv is missing' >&2; exit 2; }
export DJANGO_SETTINGS_MODULE=config.settings.production APP_ENV=PRODUCTION
run 'Django production settings' "$python" manage.py check --deploy
run 'Pending migrations' "$python" manage.py migrate --check
run 'Local release audit' "$python" manage.py gramads_release_audit
run 'Systemd state' systemctl is-active gramads-web.service gramads-worker.service gramads-beat.service gramads-redis.service
run 'Service restarts and memory' systemctl show gramads-web.service gramads-worker.service gramads-beat.service gramads-redis.service -p Id -p ActiveState -p SubState -p NRestarts -p MemoryCurrent
run 'Disk capacity' df -h .
run 'Memory capacity' free -h
# The optional URL is the operator's own origin; no credentials, redirects, payment or campaign requests.
if [[ $# -eq 1 ]]; then
  origin=${1%/}
  if [[ "$origin" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?$ ]]; then
    for path in / /accounts/login/; do
      for attempt in 1 2 3; do
        run "Public read $path sample $attempt" curl --silent --show-error --fail --max-time 15 --output /dev/null --write-out 'http=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s\n' "$origin$path"
      done
    done
  else
    echo 'Origin must be a bare HTTPS origin' >&2; status=1
  fi
fi
exit "$status"
