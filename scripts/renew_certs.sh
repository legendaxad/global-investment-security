#!/usr/bin/env bash
# Renew Let's Encrypt certificates that are due (certbot does nothing otherwise), reload Nginx
# so it serves the new one, and refresh state/cert.pem (the expiry date on /admin). Run twice a
# day from cron, as the deploy user (docs/DEPLOY.md section 6):
#
#   17 3,15 * * *  /opt/gis/scripts/renew_certs.sh >> /var/log/gis/renew.log 2>&1
#
# The certificate files belong to root (certbot runs as root in its container) and the deploy
# user can't read them: everything here goes through the certbot or nginx container.
# With Nginx running, the challenge is answered through it (webroot); with Nginx stopped,
# certbot answers it itself on port 80 (standalone). Either way overrides whatever the
# certificate's renewal config remembers from the first request.
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"

DOMAIN="$(env_value DOMAIN)"
[[ -n "$DOMAIN" ]] || die "set DOMAIN in $ENV_FILE"
lineage_exists "$DOMAIN" || die "no Let's Encrypt certificate for $DOMAIN yet: run scripts/init_letsencrypt.sh first"

if service_running nginx; then
  compose run --rm -T certbot renew --quiet --webroot -w /var/www/certbot </dev/null \
    || die "certbot renew failed (message above). Is http://$DOMAIN/.well-known/acme-challenge/ reachable?"
  compose exec -T nginx nginx -s reload </dev/null || die "nginx reload failed: scripts/dc.sh logs --tail 50 nginx"
  log "certificates checked; Nginx reloaded"
else
  compose run --rm -T --publish 80:80 certbot renew --quiet --standalone </dev/null \
    || die "certbot renew failed (message above). Nginx is not running; is port 80 free?"
  log "certificates checked (Nginx is not running: start it with scripts/dc.sh up -d nginx)"
fi
publish_cert_info "$DOMAIN"
