#!/usr/bin/env bash
# Read-only logical MySQL dump; run under a trusted operator on the DB host.
set -euo pipefail
umask 077
if [[ $# -ne 3 ]]; then
  echo 'Usage: bash deploy/backup-mysql.sh /absolute/private/client.cnf DATABASE /absolute/private/backup-directory' >&2
  exit 2
fi
config=$1; db=$2; destination=$3
[[ "$config" = /* && "$destination" = /* && "$db" =~ ^[A-Za-z0-9_]+$ ]] || { echo 'Invalid paths or database name' >&2; exit 2; }
[[ -f "$config" && ! -L "$config" && "$(stat -c %u "$config")" = "$(id -u)" && "$(stat -c %a "$config")" = 600 ]] || { echo 'Credential file must be owned by the current user, mode 600, not a symlink' >&2; exit 2; }
mkdir -p -m 700 -- "$destination"
[[ -d "$destination" && ! -L "$destination" && "$(stat -c %u "$destination")" = "$(id -u)" && "$(stat -c %a "$destination")" = 700 ]] || { echo 'Backup directory must be private (700), owned and not a symlink' >&2; exit 2; }
for cmd in mysql mysqldump gzip sha256sum; do command -v "$cmd" >/dev/null; done
# A single-transaction dump is consistent only for transactional tables.
non_innodb=$(mysql --defaults-extra-file="$config" --batch --skip-column-names "$db" -e "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE' AND ENGINE <> 'InnoDB'")
[[ "$non_innodb" = 0 ]] || { echo 'Non-InnoDB tables require a separate consistent backup plan' >&2; exit 1; }
stamp=$(date -u +%Y%m%dT%H%M%SZ)
work=$(mktemp -d "$destination/.backup-$stamp-XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mysqldump --defaults-extra-file="$config" --single-transaction --quick --skip-lock-tables --no-tablespaces --set-gtid-purged=OFF --hex-blob "$db" | gzip -c > "$work/database.sql.gz"
gzip -t "$work/database.sql.gz"
test -s "$work/database.sql.gz"
(cd "$work" && sha256sum database.sql.gz > SHA256SUMS && sha256sum -c SHA256SUMS)
final="$destination/gramads-$stamp-${work##*-}"
[[ ! -e "$final" ]] || exit 1
mv -T -- "$work" "$final"
trap - EXIT
printf 'Backup archive and checksum: %s\n' "$final"
