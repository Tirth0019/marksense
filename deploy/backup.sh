#!/usr/bin/env bash
# Nightly backup (plan step 2.6). cron: /etc/cron.d/marksense-backup (02:00 Perth).
# Restore: tar xzf /backups/marksense-DATE.tar.gz -C /opt/marksense && systemctl restart marksense
set -euo pipefail
umask 077  # backups hold login hashes and the session key: root only
cd /opt/marksense
# only what exists: a new server has no students.csv until the first student is added
items=()
for p in data students.csv answer_keys report_engine/config report_engine/banks static/logo.jpg; do [ -e "$p" ] && items+=("$p"); done
mkdir -p /backups && chmod 700 /backups
tar czf "/backups/marksense-$(date +%F).tar.gz" "${items[@]}"
find /backups -name 'marksense-*.tar.gz' -mtime +14 -delete
# A readable "last good backup" stamp, so the go-live check (run as the app user) can see a
# backup exists without being able to read the backups themselves.
mkdir -p /var/lib/marksense-backup && chmod 755 /var/lib/marksense-backup
( umask 022; echo "$(date -Is) marksense-$(date +%F).tar.gz" > /var/lib/marksense-backup/last-ok )
echo "$(date -Is) backup ok (${items[*]})"
