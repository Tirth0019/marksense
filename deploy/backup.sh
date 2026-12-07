#!/usr/bin/env bash
# Nightly backup (plan step 2.6). Cron, as root:
#   0 2 * * * /opt/marksense/deploy/backup.sh >> /var/log/marksense-backup.log 2>&1
# Restore:
#   mkdir /tmp/restore && tar xzf /backups/marksense-YYYY-MM-DD.tar.gz -C /tmp/restore
set -euo pipefail
mkdir -p /backups
tar czf "/backups/marksense-$(date +%F).tar.gz" -C /opt/marksense data students.csv answer_keys skills.json static/logo.jpg
find /backups -name 'marksense-*.tar.gz' -mtime +14 -delete
echo "$(date -Is) backup ok"
