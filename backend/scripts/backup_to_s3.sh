#!/bin/bash
# Backup Database and Upload to S3
# Requires AWS CLI configured with credentials

set -e

# Configuration
DB_HOST="${MYSQL_HOST}"
DB_USER="${MYSQL_USER}"
DB_NAME="${MYSQL_DATABASE}"
S3_BUCKET="${S3_BACKUP_BUCKET:-your-backup-bucket}"
S3_PREFIX="${S3_BACKUP_PREFIX:-database-backups}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
BACKUP_NAME="backup_${TIMESTAMP}"

# Check AWS CLI
if ! command -v aws &> /dev/null; then
    echo "❌ AWS CLI not found. Install it first: https://aws.amazon.com/cli/"
    exit 1
fi

# Create local backup
echo "🔄 Creating local backup..."
mkdir -p "$BACKUP_DIR"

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

# Compress
gzip "$BACKUP_DIR/${BACKUP_NAME}.sql"

# Upload to S3
echo "☁️  Uploading to S3..."
aws s3 cp "$BACKUP_DIR/${BACKUP_NAME}.sql.gz" \
  "s3://${S3_BUCKET}/${S3_PREFIX}/${BACKUP_NAME}.sql.gz" \
  --storage-class STANDARD_IA

# Create checksum and upload
sha256sum "$BACKUP_DIR/${BACKUP_NAME}.sql.gz" > "$BACKUP_DIR/${BACKUP_NAME}.sql.gz.sha256"
aws s3 cp "$BACKUP_DIR/${BACKUP_NAME}.sql.gz.sha256" \
  "s3://${S3_BUCKET}/${S3_PREFIX}/${BACKUP_NAME}.sql.gz.sha256"

echo "✅ Backup uploaded to S3: s3://${S3_BUCKET}/${S3_PREFIX}/${BACKUP_NAME}.sql.gz"

# Cleanup old local backups (keep last 7 days)
find "$BACKUP_DIR" -name "*.sql.gz" -mtime +7 -delete
find "$BACKUP_DIR" -name "*.sha256" -mtime +7 -delete

echo "✨ Backup complete!"
