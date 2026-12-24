#!/usr/bin/env bash
# Dump the running Primevent databases, check each dump, keep the newest ones.
# Restore: docker compose exec -T db pg_restore -U USER -d DATABASE --clean --if-exists < FILE.dump
set -euo pipefail
umask 077

cd "$(dirname "$0")/.."
backup_dir="${BACKUP_DIR:-$HOME/backups/primevent-databases}"
keep="${BACKUP_KEEP:-14}"
[[ "$keep" =~ ^[1-9][0-9]*$ ]] || { echo "BACKUP_KEEP must be a positive number" >&2; exit 2; }
mkdir -p "$backup_dir"
stamp="$(date '+%Y%m%dT%H%M%S')"
failed=0

for service in db crm_db; do
  if [[ -z "$(docker compose ps --status running -q "$service")" ]]; then
    echo "$service is not running, skipped"
    continue
  fi
  target="$backup_dir/$service-$stamp.dump"
  # Write to .part first, so a broken dump never looks like a finished backup.
  if docker compose exec -T "$service" sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$target.part" \
    && docker compose exec -T "$service" pg_restore --list < "$target.part" > /dev/null; then
    mv "$target.part" "$target"
    echo "$service saved to $target ($(stat -c %s "$target") bytes)"
    # Old copies go only after a good new one exists.
    find "$backup_dir" -maxdepth 1 -type f -name "$service-*.dump" -printf '%f\n' \
      | sort -r | tail -n "+$((keep + 1))" \
      | while IFS= read -r old; do rm -f -- "$backup_dir/$old"; done
  else
    rm -f -- "$target.part"
    echo "$service backup FAILED" >&2
    failed=1
  fi
done
exit "$failed"
