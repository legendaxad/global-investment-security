#!/usr/bin/env bash
# First Let's Encrypt certificate on a fresh server. Run once, as the deploy user in the deploy
# folder, after the first scripts/deploy.sh and once DNS points here.
#
#   STAGING=1 scripts/init_letsencrypt.sh  # dry run against the staging CA: tests DNS, port 80
#                                          # and the challenge; saves nothing, no rate limits
#   scripts/init_letsencrypt.sh            # the real certificate, then Nginx starts
#   FORCE=1 scripts/init_letsencrypt.sh    # get a new one even if a certificate exists
#
# The certificate covers DOMAIN, plus www.DOMAIN when WWW_REDIRECT=true (both need a DNS
# record pointing here). Nginx redirects www to the bare domain.
#
# How: Nginx can't start without a certificate, so it is NOT used for the first one. certbot
# answers the HTTP-01 challenge itself (--standalone) on port 80 while Nginx is stopped; then
# Nginx starts with the real certificate. No temporary self-signed certificate, so nothing is
# deleted under a running Nginx. (Up to v1.0.0 this script removed a dummy certificate while
# Nginx was still starting: Nginx crash-looped and the challenge got "Connection refused".)
# Renewals go through the running Nginx (webroot): scripts/renew_certs.sh, from cron.
#
# certbot runs as root, so certbot/conf belongs to root: this script never touches it from the
# host (no rm -rf), only through the certbot container.
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"

DOMAIN="$(env_value DOMAIN)"
EMAIL="$(env_value LETSENCRYPT_EMAIL)"
[[ -n "$DOMAIN" && "$DOMAIN" != "localhost" && "$DOMAIN" != "example.com" ]] || die "set DOMAIN in $ENV_FILE"
[[ -n "$EMAIL" ]] || die "set LETSENCRYPT_EMAIL in $ENV_FILE"
[[ -f "$TAG_FILE" ]] || die "no $TAG_FILE: deploy first (scripts/deploy.sh vX.Y.Z from your computer), then run this"
hosts=("$DOMAIN")
[[ "$(env_value WWW_REDIRECT false)" == "true" ]] && hosts+=("www.$DOMAIN")
names=()
for host in "${hosts[@]}"; do names+=(-d "$host"); done
dry_run=()
[[ "${STAGING:-0}" == "1" ]] && dry_run=(--dry-run)

renewal=()
if lineage_exists "$DOMAIN"; then
  if [[ "${FORCE:-0}" != "1" && "${STAGING:-0}" != "1" ]]; then
    log "a Let's Encrypt certificate for $DOMAIN already exists. Renewal: scripts/renew_certs.sh (FORCE=1 to replace it)"
    exit 0
  fi
  renewal=(--force-renewal)
fi

log "1/5 checking DNS for ${hosts[*]}"
for host in "${hosts[@]}"; do
  addr="$(getent ahostsv4 "$host" 2>/dev/null | awk 'NR==1 {print $1}' || true)"
  [[ -n "$addr" ]] || die "$host does not resolve. Add an A record pointing to this server and wait for it to appear."
  log "    $host -> $addr"
done

nginx_was_running=0
if service_running nginx; then nginx_was_running=1; fi
restore_nginx() {
  if (( nginx_was_running )) && ! service_running nginx; then
    log "starting Nginx again (with the certificate it had)"
    compose up -d nginx </dev/null || true
  fi
}
trap restore_nginx EXIT

log "2/5 stopping Nginx: certbot needs port 80 for a minute"
compose stop nginx </dev/null >/dev/null 2>&1 || true
if command -v ss >/dev/null && [[ -n "$(ss -Hltn 'sport = :80' 2>/dev/null)" ]]; then
  die "port 80 is still in use (sudo ss -ltnp 'sport = :80' shows by what). Stop that program and run this again."
fi

if [[ ${#renewal[@]} -eq 0 && ${#dry_run[@]} -eq 0 ]]; then
  log "3/5 removing leftovers of earlier attempts (e.g. a self-signed certificate)"
  certbot_sh "rm -rf /etc/letsencrypt/live/$DOMAIN /etc/letsencrypt/archive/$DOMAIN" \
    || die "could not clean certbot/conf through the certbot container (is Docker running?)"
else
  log "3/5 nothing to clean up"
fi

log "4/5 requesting the certificate for ${hosts[*]}$([[ ${#dry_run[@]} -gt 0 ]] && echo ' (DRY RUN, staging CA)')"
if ! compose run --rm -T --publish 80:80 certbot certonly --standalone --preferred-challenges http \
  --cert-name "$DOMAIN" "${names[@]}" --email "$EMAIL" --agree-tos --no-eff-email \
  --key-type ecdsa --non-interactive ${renewal[@]+"${renewal[@]}"} ${dry_run[@]+"${dry_run[@]}"} </dev/null; then
  die "certbot failed (its message is above). Check: DNS of ${hosts[*]} points to this server; port 80 is open in ufw AND in the Azure network security group; try STAGING=1 first (the real CA allows 5 failures per hour)."
fi

if [[ ${#dry_run[@]} -gt 0 ]]; then
  log "dry run passed: DNS, port 80 and the challenge work. Now run: scripts/init_letsencrypt.sh"
  exit 0
fi

log "5/5 starting Nginx with the new certificate"
publish_cert_info "$DOMAIN"
compose up -d --wait --wait-timeout 180 nginx </dev/null || die "Nginx did not become healthy: scripts/dc.sh logs --tail 50 nginx"
nginx_was_running=0
if command -v curl >/dev/null; then
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/" || true)"
  log "https://$DOMAIN/ answers HTTP $code (from this server)"
fi
log "done: https://$DOMAIN. Add the renewal cron job (docs/DEPLOY.md section 6)."
