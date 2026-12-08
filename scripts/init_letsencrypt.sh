#!/usr/bin/env bash
# First Let's Encrypt certificate on a fresh server (run once, after DNS points here).
#
#   scripts/init_letsencrypt.sh            # real certificate
#   STAGING=1 scripts/init_letsencrypt.sh  # test run against the staging CA (no rate limits)
#
# The certificate covers DOMAIN, plus www.DOMAIN when WWW_REDIRECT=true in the env file (both
# need a DNS record pointing here). Nginx redirects www to the bare domain.
#
# Nginx can't start without a certificate, and certbot needs Nginx to answer the HTTP
# challenge. So: temporary self-signed certificate -> start Nginx -> remove it -> certbot
# (webroot) -> reload Nginx. Renewal afterwards: scripts/renew_certs.sh from cron.
source "$(dirname "$0")/lib.sh"

DOMAIN="$(env_value DOMAIN)"
EMAIL="$(env_value LETSENCRYPT_EMAIL)"
[[ -n "$DOMAIN" && "$DOMAIN" != "localhost" ]] || die "set DOMAIN in $ENV_FILE"
[[ -n "$EMAIL" ]] || die "set LETSENCRYPT_EMAIL in $ENV_FILE"
hosts="$DOMAIN"
names=(-d "$DOMAIN")
if [[ "$(env_value WWW_REDIRECT false)" == "true" ]]; then
  hosts="$DOMAIN www.$DOMAIN"
  names+=(-d "www.$DOMAIN")
fi

if [[ -f "certbot/conf/renewal/$DOMAIN.conf" ]]; then
  log "a Let's Encrypt certificate for $DOMAIN already exists; use scripts/renew_certs.sh"
  exit 0
fi

log "1/4 temporary certificate so Nginx can start"
"$ROOT/scripts/selfsigned_cert.sh" "$DOMAIN"
compose up -d nginx

log "2/4 removing the temporary certificate"
rm -rf "certbot/conf/live/$DOMAIN" "certbot/conf/archive/$DOMAIN" "certbot/conf/renewal/$DOMAIN.conf"

log "3/4 requesting the certificate for $hosts (HTTP-01 challenge via /.well-known/acme-challenge/)"
staging=()
[[ "${STAGING:-0}" == "1" ]] && staging=(--staging)
compose run --rm certbot certonly --webroot -w /var/www/certbot \
  "${names[@]}" --email "$EMAIL" --agree-tos --no-eff-email \
  --key-type ecdsa --non-interactive ${staging[@]+"${staging[@]}"}

log "4/4 reloading Nginx"
compose exec nginx nginx -s reload
log "done: https://$DOMAIN"
