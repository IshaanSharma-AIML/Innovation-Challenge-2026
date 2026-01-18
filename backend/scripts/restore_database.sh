#!/bin/bash
# Database Restore Script for Aurora MySQL
# Usage: ./restore_database.sh backup_file.sql.gz

set -e  # Exit on error

# Configuration - Update these values
DB_HOST="${MYSQL_HOST:-your-aurora-endpoint.cluster-xxxxx.region.rds.amazonaws.com}"
DB_USER="${MYSQL_USER:-admin}"
DB_NAME="${MYSQL_DATABASE:-chatbot_db}"

BACKUP_FILE="$1"

if [ -z "$BACKUP_FILE" ]; then
    echo "❌ Error: Backup file required"
    echo "Usage: ./restore_database.sh backup_file.sql.gz"
    exit 1
fi

if [ ! -f "$BACKUP_FILE" ]; then
    echo "❌ Error: Backup file not found: $BACKUP_FILE"
    exit 1
fi

# Verify checksum if available
CHECKSUM_FILE="${BACKUP_FILE}.sha256"
if [ -f "$CHECKSUM_FILE" ]; then
    echo "🔐 Verifying backup checksum..."
    sha256sum -c "$CHECKSUM_FILE" || {
        echo "❌ Checksum verification failed! Backup may be corrupted."
        read -p "Continue anyway? (y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            exit 1
        fi
    }
fi

echo "⚠️  WARNING: This will DROP and recreate the database!"
echo "📦 Database: $DB_NAME"
echo "📁 Backup file: $BACKUP_FILE"
read -p "Are you sure you want to continue? (yes/no): " -r
echo

if [[ ! $REPLY =~ ^[Yy][Ee][Ss]$ ]]; then
    echo "❌ Restore cancelled"
    exit 1
fi

# Decompress if needed
if [[ "$BACKUP_FILE" == *.gz ]]; then
    echo "📦 Decompressing backup..."
    gunzip -c "$BACKUP_FILE" > /tmp/restore_backup.sql
    SQL_FILE="/tmp/restore_backup.sql"
else
    SQL_FILE="$BACKUP_FILE"
fi

# Restore database
echo "🔄 Restoring database..."
mysql \
  -h "$DB_HOST" \
  -u "$DB_USER" \
  -p \
  < "$SQL_FILE"

# Cleanup
if [[ "$BACKUP_FILE" == *.gz ]]; then
    rm -f /tmp/restore_backup.sql
fi

echo "✅ Database restored successfully!"
echo "🔍 Verifying restoration..."

# Quick verification
mysql -h "$DB_HOST" -u "$DB_USER" -p -e "USE $DB_NAME; SHOW TABLES;" | head -10

echo "✨ Restore complete!"
