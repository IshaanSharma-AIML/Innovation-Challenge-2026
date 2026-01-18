#!/bin/bash
# Setup Automated Backups for Aurora MySQL
# This script sets up cron jobs for automated database backups

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$SCRIPT_DIR/../backups}"
BACKUP_SCRIPT="$SCRIPT_DIR/backup_database.sh"

echo "🔧 Setting up automated database backups..."

# Create backup directory
mkdir -p "$BACKUP_DIR"
echo "✅ Created backup directory: $BACKUP_DIR"

# Make scripts executable
chmod +x "$BACKUP_SCRIPT"
chmod +x "$SCRIPT_DIR/restore_database.sh"
chmod +x "$SCRIPT_DIR/backup_schema_only.sh"
echo "✅ Made scripts executable"

# Check if cron job already exists
CRON_JOB="0 2 * * * $BACKUP_SCRIPT daily_backup >> $BACKUP_DIR/backup.log 2>&1"

if crontab -l 2>/dev/null | grep -q "$BACKUP_SCRIPT"; then
    echo "⚠️  Cron job already exists"
    read -p "Replace existing cron job? (y/N): " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        # Remove existing job
        crontab -l 2>/dev/null | grep -v "$BACKUP_SCRIPT" | crontab -
        # Add new job
        (crontab -l 2>/dev/null; echo "$CRON_JOB") | crontab -
        echo "✅ Cron job updated"
    fi
else
    # Add cron job
    (crontab -l 2>/dev/null; echo "$CRON_JOB") | crontab -
    echo "✅ Daily backup cron job added (runs at 2 AM)"
fi

# Add weekly backup
WEEKLY_CRON="0 1 * * 0 $BACKUP_SCRIPT weekly_backup >> $BACKUP_DIR/backup.log 2>&1"
if crontab -l 2>/dev/null | grep -q "weekly_backup"; then
    echo "⚠️  Weekly backup cron job already exists"
else
    (crontab -l 2>/dev/null; echo "$WEEKLY_CRON") | crontab -
    echo "✅ Weekly backup cron job added (runs Sunday at 1 AM)"
fi

# Show current cron jobs
echo ""
echo "📋 Current backup cron jobs:"
crontab -l | grep "$BACKUP_SCRIPT" || echo "No backup jobs found"

echo ""
echo "✨ Automated backup setup complete!"
echo ""
echo "📝 Next steps:"
echo "1. Verify environment variables (MYSQL_HOST, MYSQL_USER, etc.)"
echo "2. Test backup manually: $BACKUP_SCRIPT test_backup"
echo "3. Check backup logs: tail -f $BACKUP_DIR/backup.log"
echo "4. Monitor backup directory: ls -lh $BACKUP_DIR"
