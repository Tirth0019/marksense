#!/usr/bin/env bash
# One-time server setup on Ubuntu 24.04 (plan steps 2.1-2.3). Run as root after
# adding your SSH key. Review before running - it disables password SSH login.
set -euo pipefail
REPO_URL="${1:?usage: server_setup.sh <git-repo-url>}"

# 2.1 lock down
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl reload ssh
ufw allow OpenSSH && ufw allow 80,443/tcp && ufw --force enable
apt-get update && apt-get install -y unattended-upgrades python3-venv git caddy libgl1 libglib2.0-0
dpkg-reconfigure -f noninteractive unattended-upgrades
id marksense >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin marksense

# 2.2 install
git clone "$REPO_URL" /opt/marksense
cd /opt/marksense
python3 -m venv venv
venv/bin/pip install -r requirements.lock   # exact tested versions
chown -R marksense:marksense /opt/marksense

# timezone = client's (Perth) so cron and log times match her day
timedatectl set-timezone Australia/Perth

# 2.6 nightly backup at 02:00 Perth
mkdir -p /backups /var/log/caddy
echo "0 2 * * * root /opt/marksense/deploy/backup.sh >> /var/log/marksense-backup.log 2>&1" > /etc/cron.d/marksense-backup

# 2.3 service
cp deploy/marksense.service /etc/systemd/system/
[ -f /etc/marksense.env ] || { cp deploy/marksense.env.example /etc/marksense.env; chown root:marksense /etc/marksense.env; chmod 640 /etc/marksense.env; }
systemctl daemon-reload
systemctl enable --now marksense
echo "Next: edit /etc/marksense.env and /etc/caddy/Caddyfile, then systemctl restart marksense caddy"
