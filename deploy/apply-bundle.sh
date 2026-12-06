#!/usr/bin/env bash
# Installed as /usr/local/sbin/gsp-apply-bundle; run by gsp-deploy.service (root) when POST /deploy drops a bundle.
# Copies the app files in, updates packages and restarts the line. Systemd units are not touched (use install.sh).
set -euo pipefail
DEST=/opt/gsp-line
IN="$DEST/data/incoming/bundle.tgz"
exec >>/var/log/gsp-deploy.log 2>&1
chmod 644 /var/log/gsp-deploy.log
[ -e "$IN" ] || exit 0
echo "=== $(date '+%F %T') deploy"
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
if [ -L "$IN" ] || [ ! -f "$IN" ]; then rm -f "$IN"; echo "FAILED: not a regular file"; exit 1; fi
mv "$IN" "$STAGE/bundle.tgz"
mkdir "$STAGE/src"
tar -xzf "$STAGE/bundle.tgz" -C "$STAGE/src" --no-same-owner --no-same-permissions || { echo "FAILED: bad bundle"; exit 1; }
[ -f "$STAGE/src/app.py" ] && [ -f "$STAGE/src/requirements.txt" ] || { echo "FAILED: app.py or requirements.txt missing"; exit 1; }
rsync -a --delete --exclude /.git --exclude /.venv --exclude /.env --exclude /data --exclude __pycache__ \
  "$STAGE/src/" "$DEST/"
"$DEST/.venv/bin/pip" install -q -r "$DEST/requirements.txt"
chown -R gspline:gspline "$DEST"
chmod 600 "$DEST/.env"
systemctl restart gsp-line
sleep 4
if curl -fsS http://127.0.0.1:8091/health; then echo; echo "OK $(cat "$DEST/VERSION" 2>/dev/null)"; else echo "FAILED: health check"; systemctl status gsp-line --no-pager -n 20 || true; fi
