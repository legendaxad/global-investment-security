#!/usr/bin/env bash
# Invite codes for REGISTRATION_MODE=invite, run inside the backend container:
#
#   scripts/invite.sh create [--count N] [--days D | --no-expiry] [--note TEXT]
#   scripts/invite.sh list [--all]
#   scripts/invite.sh revoke ID_PREFIX
#
# Each code is printed once (only its hash is stored) with a sign-up link that fills it in.
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"

[[ $# -gt 0 ]] || { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
compose exec -T -e "SITE_URL=https://$(env_value DOMAIN localhost)" backend python -m app.scripts.invites "$@"
