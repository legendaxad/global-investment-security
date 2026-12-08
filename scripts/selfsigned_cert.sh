#!/usr/bin/env bash
# A self-signed certificate where Nginx expects the Let's Encrypt one, so the production
# stack can run on https://localhost (browsers will warn; curl needs -k).
#
#   scripts/selfsigned_cert.sh            # for DOMAIN=localhost
#   scripts/selfsigned_cert.sh my.test    # another name (add it to /etc/hosts)
#
# Local use only: on a server, scripts/init_letsencrypt.sh gets a real certificate without one.
source "$(dirname "$0")/lib.sh"

DOMAIN="${1:-localhost}"
DAYS="${DAYS:-30}"
DIR="certbot/conf/live/$DOMAIN"
OPENSSL="$(command -v /opt/homebrew/bin/openssl || command -v openssl)"

mkdir -p "$DIR" certbot/www
umask 077
"$OPENSSL" req -x509 -nodes -days "$DAYS" \
  -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
  -keyout "$DIR/privkey.pem" -out "$DIR/fullchain.pem" \
  -subj "/CN=$DOMAIN" \
  -addext "subjectAltName=DNS:$DOMAIN,IP:127.0.0.1" >/dev/null 2>&1
cp "$DIR/fullchain.pem" "$DIR/chain.pem"
log "self-signed certificate for $DOMAIN (valid $DAYS days) in $DIR"
