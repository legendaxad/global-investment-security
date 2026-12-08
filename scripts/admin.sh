#!/usr/bin/env bash
# Superadmin management on the server, run inside the backend container:
#
#   scripts/admin.sh promote --email you@example.com [--replace]
#   scripts/admin.sh demote
#   scripts/admin.sh set-password      # asks twice (min. 16 characters, not the login password)
#   scripts/admin.sh show
#
# There is no API or web page for any of this, on purpose. Every change is audited.
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"

[[ $# -gt 0 ]] || { sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
if [[ "$1" == "set-password" && " $* " != *" --stdin "* ]]; then
  [[ -t 0 ]] || die "set-password asks for the password: run it in an interactive terminal (or pass --stdin)"
  compose exec backend python -m app.scripts.admin "$@"   # with a TTY, so the prompt hides what you type
else
  compose exec -T backend python -m app.scripts.admin "$@"
fi
