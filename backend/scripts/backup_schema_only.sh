#!/bin/bash
# Schema-Only Backup (Structure without data)
# Useful for version control and quick schema restoration

set -e

DB_HOST="${MYSQL_HOST:-your-aurora-endpoint.cluster-xxxxx.region.rds.amazonaws.com}"
DB_USER="${MYSQL_USER:-admin}"
DB_NAME="${MYSQL_DATABASE:-chatbot_db}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")

mkdir -p "$BACKUP_DIR"

echo "🔄 Creating schema-only backup..."

# Backup schema only (no data)
mysqldump \
  -h "$DB_HOST" \
  -u "$DB_USER" \
  -p \
  --no-data \
  --routines \
  --triggers \
  --events \
  --add-drop-database \
  --databases "$DB_NAME" \
  > "$BACKUP_DIR/schema_${TIMESTAMP}.sql"

echo "✅ Schema backup created: $BACKUP_DIR/schema_${TIMESTAMP}.sql"
