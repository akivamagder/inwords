#!/usr/bin/env bash
# One-time setup for the Inwords VPS (Ubuntu/Debian). Safe to re-run.
# Serves github.com/akivamagder/inwords (branch main) with nginx,
# runs the meditations app (app/) behind it, pulls new commits every minute,
# opens ports 80/443, and adds free Let's Encrypt SSL.
# Run it in an interactive shell the first time: it asks for the Claude API key and an admin password.
set -euo pipefail
DOMAIN=inwords.me
REPO=https://github.com/akivamagder/inwords.git
DIR=/var/www/inwords
VENV=/opt/inwords-venv
ENV_FILE=/etc/inwords/app.env

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y nginx git certbot python3-certbot-nginx python3-venv

# Get the site files
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else rm -rf "$DIR"; git clone --branch main "$REPO" "$DIR"; fi

# Meditations app: Python venv, secrets, database folder, systemd service
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$DIR/app/requirements.txt"

mkdir -p /etc/inwords /var/lib/inwords
chown www-data:www-data /var/lib/inwords
chmod 750 /var/lib/inwords
if [ ! -f "$ENV_FILE" ]; then
  read -r -s -p "Claude API key (from console.anthropic.com): " API_KEY; echo
  read -r -p "Admin username [akiva]: " ADMIN_USER; ADMIN_USER=${ADMIN_USER:-akiva}
  read -r -s -p "Admin password for /admin/: " ADMIN_PW; echo
  HASH=$(ADMIN_PW="$ADMIN_PW" "$VENV/bin/python" -c 'import os; from werkzeug.security import generate_password_hash as g; print(g(os.environ["ADMIN_PW"]))')
  umask 077
  cat > "$ENV_FILE" <<ENV
ANTHROPIC_API_KEY='$API_KEY'
ADMIN_USER='$ADMIN_USER'
ADMIN_PASSWORD_HASH='$HASH'
INWORDS_DB=/var/lib/inwords/meditations.db
ENV
  umask 022
fi
chown root:www-data "$ENV_FILE"
chmod 640 "$ENV_FILE"

cat > /etc/systemd/system/inwords-app.service <<UNIT
[Unit]
Description=inwords meditations app
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=$DIR/app
EnvironmentFile=$ENV_FILE
ExecStart=$VENV/bin/gunicorn --workers 2 --threads 4 --timeout 600 --bind 127.0.0.1:8001 app:app
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now inwords-app
systemctl restart inwords-app

# nginx site
cat > /etc/nginx/sites-available/inwords <<NGINX
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN www.$DOMAIN;
    root $DIR;
    index index.html;
    location ~ /\.git { deny all; }
    # App source and deploy scripts live in the web root; never serve them as files
    location ^~ /app/ { deny all; }
    location ^~ /deploy/ { deny all; }
    location = /meditations { return 301 /meditations/; }
    location = /admin { return 301 /admin/; }
    location ^~ /meditations/ { include /etc/nginx/inwords-proxy.conf; }
    location ^~ /admin/ { include /etc/nginx/inwords-proxy.conf; }
    location / { try_files \$uri \$uri/ =404; }
}
NGINX
cat > /etc/nginx/inwords-proxy.conf <<'PROXY'
proxy_pass http://127.0.0.1:8001;
proxy_set_header Host $host;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_read_timeout 600s;
client_max_body_size 60m;
PROXY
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

# Auto-deploy: pull main every minute; restart the app when its code changed
cat > /usr/local/bin/inwords-deploy <<DEPLOY
#!/usr/bin/env bash
set -e
before=\$(git -C $DIR rev-parse HEAD)
git -C $DIR pull --ff-only -q
after=\$(git -C $DIR rev-parse HEAD)
if [ "\$before" != "\$after" ] && ! git -C $DIR diff --quiet "\$before" "\$after" -- app; then
  $VENV/bin/pip install -q -r $DIR/app/requirements.txt
  systemctl restart inwords-app
fi
DEPLOY
chmod 755 /usr/local/bin/inwords-deploy
echo "* * * * * root /usr/local/bin/inwords-deploy" > /etc/cron.d/inwords-deploy
chmod 644 /etc/cron.d/inwords-deploy

# Free SSL (needs DNS pointing here and port 80 reachable)
certbot --nginx -n --agree-tos --register-unsafely-without-email --redirect \
  -d "$DOMAIN" -d "www.$DOMAIN" || echo "SSL step failed: check that ports 80/443 are open in the hPanel firewall, then re-run this script."

echo "Done. Visit https://$DOMAIN  (drafts: https://$DOMAIN/admin/  public: https://$DOMAIN/meditations/)"
