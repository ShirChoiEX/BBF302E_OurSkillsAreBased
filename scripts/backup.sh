#!/usr/bin/env bash
# NFR-03 database backups. Runs in the "backup" service of compose.yaml.
#   docker compose exec backup bash /backup.sh now
#   docker compose exec backup bash /backup.sh list
#   docker compose exec backup bash /backup.sh restore FILE
set -euo pipefail
umask 077
cd /backups
export MYSQL_PWD="$DB_PASSWORD"
connect=(--host=mysql --user=skills_app --default-character-set=utf8mb4)

backup() {  # $1 = file name prefix
  local name
  name="$1_$(date -u +%Y%m%d_%H%M%S).sql"
  # One consistent snapshot without blocking the site. Only a finished dump gets its final name.
  # The view is left out: the schema creates it as root, so skills_app could not replace it, and a restore keeps it.
  if ! mysqldump "${connect[@]}" --single-transaction --no-tablespaces --set-gtid-purged=OFF \
       --ignore-table="$DB_NAME.ExchangeRequestUsers" "$DB_NAME" > "$name.part" ||
     ! tail -n 1 "$name.part" | grep -q 'Dump completed'; then
    rm -f "$name.part"
    echo "Backup failed." >&2
    return 1
  fi
  gzip "$name.part"
  mv "$name.part.gz" "$name.gz"
  echo "Saved backups/$name.gz"
}

prune() {  # keep the newest BACKUP_KEEP regular backups; before-restore copies are never removed
  ls -1 skills_*.sql.gz 2>/dev/null | sort -r | tail -n "+$((BACKUP_KEEP + 1))" | while read -r old; do rm -f -- "$old"; done
}

case "${1:-}" in
  now) backup skills; prune ;;
  list) ls -lh -- *.sql.gz 2>/dev/null || echo "No backups yet." ;;
  schedule)
    # Daily: skipped when a regular backup from the last 24 hours exists, so restarts do not add copies.
    while true; do
      if [ -z "$(find . -maxdepth 1 -name 'skills_*.sql.gz' -mmin -1440)" ]; then
        if backup skills; then prune; fi
      fi
      sleep 600
    done ;;
  restore)
    file="$(basename -- "${2:?Give a file name from the list command}")"
    # Check the whole file before touching the database.
    gunzip -t -- "$file"
    gunzip -c -- "$file" | tail -n 1 | grep -q 'Dump completed' || { echo "$file is not a complete backup." >&2; exit 1; }
    backup before-restore
    gunzip -c -- "$file" | mysql "${connect[@]}" "$DB_NAME"
    echo "Restored $file" ;;
  *) echo "Usage: backup.sh now | list | restore FILE" >&2; exit 2 ;;
esac
