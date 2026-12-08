#!/usr/bin/env bash
# Renew Let's Encrypt certificates that are due (certbot does nothing otherwise) and reload
# Nginx so it serves the new one. Run twice a day from cron (docs/DEPLOY.md).
source "$(dirname "$0")/lib.sh"

compose run --rm certbot renew --quiet --webroot -w /var/www/certbot
compose exec -T nginx nginx -s reload
log "certificates checked; nginx reloaded"
