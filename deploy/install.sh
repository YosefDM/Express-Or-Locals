#!/usr/bin/env bash
# Install or update the GSP locals-or-express line on an Ubuntu server that already runs Caddy.
# Run from the repo checkout:  sudo bash deploy/install.sh
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/opt/gsp-line

apt-get update -qq
apt-get install -y -qq python3-venv rsync curl >/dev/null

id gspline >/dev/null 2>&1 || useradd --system --home "$DEST" --shell /usr/sbin/nologin gspline
mkdir -p "$DEST"
rsync -a --delete --exclude /.git --exclude /.venv --exclude /.env --exclude /data --exclude __pycache__ \
  "$SRC/" "$DEST/"
mkdir -p "$DEST/data/incoming"
git -C "$SRC" rev-parse --short HEAD > "$DEST/VERSION" 2>/dev/null || echo unknown > "$DEST/VERSION"

python3 -m venv "$DEST/.venv"
"$DEST/.venv/bin/pip" install -q --upgrade pip
"$DEST/.venv/bin/pip" install -q -r "$DEST/requirements.txt"

if [ ! -f "$DEST/.env" ]; then
  cp "$DEST/.env.example" "$DEST/.env"
  echo ">>> Created $DEST/.env: fill in GOOGLE_MAPS_API_KEY and TWILIO_AUTH_TOKEN, then: systemctl restart gsp-line"
fi
chmod 600 "$DEST/.env"
chown -R gspline:gspline "$DEST"

if ! grep -q '^DEPLOY_TOKEN=.' "$DEST/.env"; then
  sed -i '/^DEPLOY_TOKEN=/d' "$DEST/.env"
  echo "DEPLOY_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> "$DEST/.env"
fi

# Remote deploys: POST /deploy drops a bundle, gsp-deploy.path notices it and runs gsp-apply-bundle as root.
install -m 755 -o root -g root "$DEST/deploy/apply-bundle.sh" /usr/local/sbin/gsp-apply-bundle
cp "$DEST/deploy/gsp-line.service" "$DEST/deploy/gsp-deploy.service" "$DEST/deploy/gsp-deploy.path" /etc/systemd/system/
systemctl disable --now gsp-autodeploy.timer >/dev/null 2>&1 || true
rm -f /etc/systemd/system/gsp-autodeploy.service /etc/systemd/system/gsp-autodeploy.timer
systemctl daemon-reload
systemctl enable gsp-line >/dev/null
systemctl enable --now gsp-deploy.path >/dev/null
systemctl restart gsp-line
sleep 5
curl -fsS http://127.0.0.1:8091/health && echo " <- gsp-line is up"
