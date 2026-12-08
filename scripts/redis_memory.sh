#!/usr/bin/env bash
# Redis memory against its maxmemory. Redis runs with maxmemory-policy noeviction (queued arq
# jobs must never be evicted), so when it is full, writes FAIL: catch it well before that.
#
#   scripts/redis_memory.sh            # prints usage; exit 1 at or above the threshold
#   REDIS_WARN_PERCENT=70 scripts/redis_memory.sh
#
# From cron, e.g. every 10 minutes (cron mails any output if MAILTO is set):
#   */10 * * * *  /opt/gis/scripts/redis_memory.sh --quiet || echo "Redis memory high"
source "$(dirname "$0")/lib.sh"

WARN="${REDIS_WARN_PERCENT:-80}"
info="$(compose exec -T redis redis-cli info memory | tr -d '\r')"
used="$(sed -n 's/^used_memory:\([0-9]*\)$/\1/p' <<<"$info")"
max="$(sed -n 's/^maxmemory:\([0-9]*\)$/\1/p' <<<"$info")"
policy="$(sed -n 's/^maxmemory_policy:\(.*\)$/\1/p' <<<"$info")"
peak="$(sed -n 's/^used_memory_peak_human:\(.*\)$/\1/p' <<<"$info")"
keys="$(compose exec -T redis redis-cli dbsize | tr -d '\r')"
rejected="$(compose exec -T redis redis-cli info stats | tr -d '\r' | sed -n 's/^rejected_connections:\(.*\)$/\1/p')"
oom="$(compose exec -T redis redis-cli info errorstats | tr -d '\r' | sed -n 's/^errorstat_OOM:count=\([0-9]*\).*$/\1/p')"

[[ "$max" -gt 0 ]] || die "maxmemory is not set"
pct=$((used * 100 / max))
if [[ "${1:-}" != "--quiet" || "$pct" -ge "$WARN" || "${oom:-0}" -gt 0 ]]; then
  printf 'redis: %s%% of maxmemory (%s / %s bytes, peak %s), %s keys, policy %s, OOM errors %s, rejected connections %s\n' \
    "$pct" "$used" "$max" "$peak" "$keys" "$policy" "${oom:-0}" "${rejected:-0}"
fi
[[ "$pct" -lt "$WARN" ]]
