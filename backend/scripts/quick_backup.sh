#!/bin/bash
# Quick Backup - One-liner backup script
# Usage: ./quick_backup.sh

DB_HOST="${MYSQL_HOST}"
DB_USER="${MYSQL_USER}"
DB_NAME="${MYSQL_DATABASE}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")

mkdir -p "$BACKUP_DIR"

echo "🔄 Quick backup in progress..."
mysqldump -h "$DB_HOST" -u "$DB_USER" -p \
  --single-transaction \
  --quick \
  --lock-tables=false \
  "$DB_NAME" \
  | gzip > "$BACKUP_DIR/quick_backup_${TIMESTAMP}.sql.gz"

echo "✅ Backup saved: $BACKUP_DIR/quick_backup_${TIMESTAMP}.sql.gz"
