#!/bin/bash
# Database Backup Script for Aurora MySQL
# Usage: ./backup_database.sh [backup_name]

set -e  # Exit on error

# Configuration - Update these values
DB_HOST="${MYSQL_HOST:-your-aurora-endpoint.cluster-xxxxx.region.rds.amazonaws.com}"
DB_USER="${MYSQL_USER:-admin}"
DB_NAME="${MYSQL_DATABASE:-chatbot_db}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
BACKUP_NAME="${1:-backup_${TIMESTAMP}}"

# Create backup directory if it doesn't exist
mkdir -p "$BACKUP_DIR"

# Full database backup
echo "🔄 Starting database backup..."
echo "📦 Database: $DB_NAME"
echo "📁 Backup file: $BACKUP_DIR/${BACKUP_NAME}.sql"

# Create full backup
mysqldump \
  -h "$DB_HOST" \
  -u "$DB_USER" \
  -p \
  --single-transaction \
  --routines \
  --triggers \
  --events \
  --add-drop-database \
  --databases "$DB_NAME" \
  > "$BACKUP_DIR/${BACKUP_NAME}.sql"

# Compress backup
echo "📦 Compressing backup..."
gzip "$BACKUP_DIR/${BACKUP_NAME}.sql"

# Create checksum
echo "🔐 Creating checksum..."
sha256sum "$BACKUP_DIR/${BACKUP_NAME}.sql.gz" > "$BACKUP_DIR/${BACKUP_NAME}.sql.gz.sha256"

# Get backup size
BACKUP_SIZE=$(du -h "$BACKUP_DIR/${BACKUP_NAME}.sql.gz" | cut -f1)

echo "✅ Backup completed successfully!"
echo "📊 Backup size: $BACKUP_SIZE"
echo "📁 Location: $BACKUP_DIR/${BACKUP_NAME}.sql.gz"
echo "🔐 Checksum: $BACKUP_DIR/${BACKUP_NAME}.sql.gz.sha256"

# Keep only last 30 backups (optional)
echo "🧹 Cleaning old backups (keeping last 30)..."
cd "$BACKUP_DIR"
ls -t *.sql.gz 2>/dev/null | tail -n +31 | xargs -r rm -f
ls -t *.sha256 2>/dev/null | tail -n +31 | xargs -r rm -f

echo "✨ Backup process complete!"
