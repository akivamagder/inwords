#!/usr/bin/env bash
# One-time setup for the Inwords VPS (Ubuntu/Debian). Safe to re-run.
# Serves github.com/akivamagder/inwords (branch main) with nginx,
# pulls new commits every minute, opens ports 80/443, and adds free Let's Encrypt SSL.
set -euo pipefail
DOMAIN=inwords.me
REPO=https://github.com/akivamagder/inwords.git
DIR=/var/www/inwords

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y nginx git certbot python3-certbot-nginx

# Get the site files
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else rm -rf "$DIR"; git clone --branch main "$REPO" "$DIR"; fi

# nginx site
cat > /etc/nginx/sites-available/inwords <<NGINX
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN www.$DOMAIN;
    root $DIR;
    index index.html;
    location ~ /\.git { deny all; }
    location / { try_files \$uri \$uri/ =404; }
}
NGINX
ln -sf /etc/nginx/sites-available/inwords /etc/nginx/sites-enabled/inwords
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable --now nginx
systemctl reload nginx

# Firewall on the server itself (if ufw is present)
if command -v ufw >/dev/null; then
  ufw allow OpenSSH || true
  ufw allow 'Nginx Full' || true
fi

# Auto-deploy: pull main every minute
echo "* * * * * root git -C $DIR pull --ff-only -q" > /etc/cron.d/inwords-deploy
chmod 644 /etc/cron.d/inwords-deploy

# Free SSL (needs DNS pointing here and port 80 reachable)
certbot --nginx -n --agree-tos --register-unsafely-without-email --redirect \
  -d "$DOMAIN" -d "www.$DOMAIN" || echo "SSL step failed: check that ports 80/443 are open in the hPanel firewall, then re-run this script."

echo "Done. Visit http://$DOMAIN"
