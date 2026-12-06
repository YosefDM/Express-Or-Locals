#!/usr/bin/env bash
# Push the current code straight to the server (no GitHub).
# Needs the server's DEPLOY_TOKEN (in /opt/gsp-line/.env) in $DEPLOY_TOKEN or in .deploy-token.
set -euo pipefail
cd "$(dirname "$0")/.."
URL=${GSP_URL:-$(cat .deploy-url 2>/dev/null || true)}
[ -n "$URL" ] || { echo "set GSP_URL (e.g. https://gsp.example.com) or .deploy-url"; exit 1; }
TOKEN=${DEPLOY_TOKEN:-$(cat .deploy-token 2>/dev/null || true)}
[ -n "$TOKEN" ] || { echo "no DEPLOY_TOKEN"; exit 1; }
VERSION="$(git rev-parse --short HEAD 2>/dev/null || echo local)$(git diff --quiet HEAD 2>/dev/null || echo -modified)-$(date +%m%d%H%M%S)"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
echo "$VERSION" > "$TMP/VERSION"
{ git ls-files -co --exclude-standard | grep -v '^\.deploy-token$'; if [ -d local ]; then find local -type f -name '*.py'; fi; } \
  | tar -czf "$TMP/bundle.tgz" -T - -C "$TMP" VERSION   # local/: private add-ons, never in git
curl -fsS -X POST --data-binary @"$TMP/bundle.tgz" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/gzip" "$URL/deploy"; echo
for i in $(seq 30); do
  sleep 2
  if curl -fsS "$URL/health" 2>/dev/null | grep -q "\"$VERSION\""; then echo "live: $VERSION"; exit 0; fi
done
echo "not live after 60s; deploy log:"; curl -fsS -H "Authorization: Bearer $TOKEN" "$URL/deploy/log" | tail -30; exit 1
