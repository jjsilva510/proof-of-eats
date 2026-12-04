#!/usr/bin/env bash
# GrubSeal deploy → OVH VPS (root@89.147.111.140, Caddy).
#
# Usage:
#   ./deploy/deploy.sh staging           # interim beta host: grubseal.silvafamily.space (app only)
#   ./deploy/deploy.sh prod              # grubseal.com triple (domain + JPUB placeholders filled first)
#   ./deploy/deploy.sh --check           # curl-verify live endpoints (both hosts), change nothing
#
# Secrets: the Cloudflare API token is read from /etc/caddy/cloudflare-token.txt ON THE BOX
# and injected into the Caddy block at deploy time — it must NEVER be committed here.
set -euo pipefail

VPS=root@89.147.111.140
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
REMOTE_DIR=/var/www/grubseal
CADDY_TOKEN_FILE=/etc/caddy/cloudflare-token.txt
STAGING_HOST=grubseal.silvafamily.space

code() { # http_code for a URL, or 'unreachable'
  local c
  c=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null || true)
  printf '%s' "${c:-000}" | sed 's/^000$/unreachable/'
}

check() {
  echo "staging root:  $(code https://$STAGING_HOST/)"
  echo "prod root:     $(code https://grubseal.com/)"
  echo "prod nip05:    $(code https://grubseal.com/.well-known/nostr.json)"
  echo "prod www:      $(code https://www.grubseal.com/)"
  echo "prod jefizzle: $(code https://grubseal.com/jefizzle)"
}

rsync_app() {
  echo "==> rsync app -> $REMOTE_DIR"
  ssh "$VPS" "mkdir -p $REMOTE_DIR"
  rsync -az --delete \
    --exclude .git --exclude deploy --exclude 'cat-*' --exclude 'search-styles.html' \
    --exclude 'search-styles.css' --exclude README.md \
    "$APP_DIR/" "$VPS:$REMOTE_DIR/"
}

caddy_apply_block() { # $1 = template file under deploy/, $2 = block grep pattern
  local tpl="$APP_DIR/deploy/$1" block="$2" TOKEN
  if ssh "$VPS" "grep -q '$block' /etc/caddy/Caddyfile"; then
    echo "==> caddy block present, skipping (edit /etc/caddy/Caddyfile to update)"
  else
    TOKEN=$(ssh "$VPS" "cat $CADDY_TOKEN_FILE")
    ssh "$VPS" "cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-\$(date +%s)"
    sed "s|__CF_TOKEN__|$TOKEN|" "$tpl" | ssh "$VPS" "cat >> /etc/caddy/Caddyfile"
    echo "==> caddy block appended"
  fi
  echo "==> validate + reload"
  ssh "$VPS" "caddy validate --config /etc/caddy/Caddyfile >/dev/null && systemctl reload caddy"
}

TARGET="${1:-prod}"

case "$TARGET" in
  --check) check; exit 0 ;;

  staging)
    rsync_app
    # ensure Cloudflare A record (idempotent, proxied — same pattern as chatto/livekit)
    ssh "$VPS" "bash -s" <<'DNS'
set -e
TOKEN=$(cat /etc/caddy/cloudflare-token.txt)
ZONE=$(curl -s "https://api.cloudflare.com/client/v4/zones?name=silvafamily.space" -H "Authorization: Bearer $TOKEN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"][0]["id"])')
if curl -s "https://api.cloudflare.com/client/v4/zones/$ZONE/dns_records?name=grubseal.silvafamily.space" -H "Authorization: Bearer $TOKEN" | grep -q '"id"'; then
  echo "==> dns record present"
else
  curl -s -X POST "https://api.cloudflare.com/client/v4/zones/$ZONE/dns_records" \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    --data '{"type":"A","name":"grubseal.silvafamily.space","content":"89.147.111.140","proxied":true,"ttl":1}' \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); print("==> dns record created:", d["success"], d.get("errors"))'
fi
DNS
    caddy_apply_block Caddyfile.grubseal-staging "$STAGING_HOST {"
    echo "done. live: https://$STAGING_HOST — verify with: ./deploy/deploy.sh --check"
    ;;

  prod)
    # grubseal.com triple: NIP-05 + redirects require real values — refuse placeholders
    if grep -q "JPUB" "$APP_DIR/deploy/nostr.json" "$APP_DIR/deploy/Caddyfile.grubseal"; then
      echo "!! fill JPUBKEY_HEX_PLACEHOLDER / JPUB_PLACEHOLDER first (full main pubkey hex from app Settings or Alby)" >&2
      exit 1
    fi
    rsync_app
    ssh "$VPS" "mkdir -p $REMOTE_DIR/.well-known"
    rsync -az "$APP_DIR/deploy/nostr.json" "$VPS:$REMOTE_DIR/.well-known/nostr.json"
    caddy_apply_block Caddyfile.grubseal "grubseal.com {"
    echo "done. verify with: ./deploy/deploy.sh --check"
    ;;

  *) echo "usage: deploy.sh [staging|prod|--check]" >&2; exit 2 ;;
esac
