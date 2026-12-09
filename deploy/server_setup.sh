#!/usr/bin/env bash
# One-time server setup on Ubuntu 24.04 (plan steps 2.1-2.3). Run as root. Safe to re-run.
#
#   bash server_setup.sh git@github.com:OWNER/marksense.git
#
# 1st run: swap, firewall, packages, the app user and a GitHub deploy key. If GitHub doesn't
#          know the key yet, it prints it and stops: add it to the repo as a READ-ONLY deploy key
#          (Settings > Deploy keys, or: gh repo deploy-key add key.pub --repo OWNER/marksense)
# 2nd run: clones the repo and installs the service, backups and Caddy.
#
# Check you can log in with your SSH key first: this turns off password login.
set -euo pipefail
REPO_URL="${1:?usage: server_setup.sh git@github.com:OWNER/marksense.git}"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a   # no prompts halfway through
APP=/opt/marksense
HOME_DIR=/home/marksense
KEY=$HOME_DIR/.ssh/github_deploy
# GitHub's published ed25519 host key fingerprint (docs.github.com "GitHub's SSH key fingerprints")
GITHUB_FP="SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"

# --- swap: a 1 GB droplet needs a safety net for OpenCV + report spikes ----------------------
if ! swapon --show=NAME --noheadings | grep -qx /swapfile; then
  [ -f /swapfile ] || { fallocate -l 2G /swapfile; chmod 600 /swapfile; mkswap /swapfile >/dev/null; }
  swapon /swapfile
fi
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' > /etc/sysctl.d/99-marksense.conf   # use real RAM first
sysctl -q -p /etc/sysctl.d/99-marksense.conf

# --- 2.1 lock down ----------------------------------------------------------------------------
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl reload ssh
ufw allow OpenSSH && ufw allow 80,443/tcp && ufw --force enable
apt-get update
apt-get install -y unattended-upgrades python3-venv git libgl1 libglib2.0-0 \
  debian-keyring debian-archive-keyring apt-transport-https curl gnupg
dpkg-reconfigure -f noninteractive unattended-upgrades

# Caddy from its official repo (Ubuntu's own package is 2.6, too old)
if [ ! -f /etc/apt/sources.list.d/caddy-stable.list ]; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
    | gpg --batch --yes --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt \
    > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update
fi
apt-get install -y caddy

id marksense >/dev/null 2>&1 || \
  useradd --system --create-home --home-dir "$HOME_DIR" --shell /usr/sbin/nologin marksense

# --- deploy key (read-only access to the private repo, owned by the app user) ----------------
install -d -o marksense -g marksense -m 700 "$HOME_DIR/.ssh"
[ -f "$KEY" ] || sudo -u marksense ssh-keygen -q -t ed25519 -N "" -C "marksense-deploy@$(hostname)" -f "$KEY"
if ! ssh-keygen -F github.com -f "$HOME_DIR/.ssh/known_hosts" >/dev/null 2>&1; then
  ssh-keyscan -t ed25519 github.com 2>/dev/null > /tmp/github.hostkey
  [ "$(ssh-keygen -lf /tmp/github.hostkey | awk '{print $2}')" = "$GITHUB_FP" ] \
    || { echo "ABORT: github.com host key does not match GitHub's published fingerprint"; exit 1; }
  cat /tmp/github.hostkey >> "$HOME_DIR/.ssh/known_hosts"
  chown marksense:marksense "$HOME_DIR/.ssh/known_hosts"
fi
printf 'Host github.com\n  IdentityFile %s\n  IdentitiesOnly yes\n' "$KEY" > "$HOME_DIR/.ssh/config"
chown marksense:marksense "$HOME_DIR/.ssh/config"; chmod 600 "$HOME_DIR/.ssh/config"
if ! sudo -u marksense git ls-remote "$REPO_URL" >/dev/null 2>&1; then
  echo; echo "Add this as a READ-ONLY deploy key on the GitHub repo, then run this script again:"
  cat "$KEY.pub"; exit 2
fi

# --- 2.2 install (as the app user, so later `sudo -u marksense git pull` just works) ----------
if [ ! -d "$APP/.git" ]; then
  install -d -o marksense -g marksense "$APP"
  sudo -u marksense git clone -q "$REPO_URL" "$APP"
fi
cd "$APP"
[ -d venv ] || sudo -u marksense python3 -m venv venv
sudo -u marksense venv/bin/pip install -q --upgrade pip
sudo -u marksense venv/bin/pip install -q -r requirements.lock   # exact tested versions

# timezone = client's (Perth) so cron and log times match her day
timedatectl set-timezone Australia/Perth

# --- 2.6 nightly backup at 02:00 Perth (bash: Windows commits lose the executable bit) --------
mkdir -p /backups /var/log/caddy
chown caddy:caddy /var/log/caddy
echo "0 2 * * * root bash $APP/deploy/backup.sh >> /var/log/marksense-backup.log 2>&1" > /etc/cron.d/marksense-backup

# --- 2.3 service -----------------------------------------------------------------------------
cp deploy/marksense.service /etc/systemd/system/
[ -f /etc/marksense.env ] || { cp deploy/marksense.env.example /etc/marksense.env; }
chown root:marksense /etc/marksense.env; chmod 640 /etc/marksense.env
systemctl daemon-reload
systemctl enable marksense
systemctl restart marksense
echo "Done. Next: check /etc/marksense.env and /etc/caddy/Caddyfile, then systemctl restart marksense caddy"
echo "Then add logins: sudo -u marksense $APP/venv/bin/python $APP/tools/set_password.py admin"
