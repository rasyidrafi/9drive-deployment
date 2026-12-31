#!/usr/bin/env bash
# Read-only drain gate for native Ono deploys (see current_deployment.md).
# Exits 0 only when no worker holds an active lease on Ono. Run this
# immediately before stopping workers/API and again before switching the
# release symlink. Never stop units with active leases to speed a deploy:
# wait and re-run instead.
#
# Usage: ops/release/check-drain.sh
# Optional: SHOUDO_PASS='…' to supply the Ono sudo password non-interactively
# (for agent sessions). Without it, run `ssh ono sudo -v` first.
set -euo pipefail

query='
SELECT "processing_jobs", COUNT(*) FROM processing_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3)
UNION ALL SELECT "ai_jobs", COUNT(*) FROM ai_jobs WHERE lease_expires_at > UTC_TIMESTAMP(3)
UNION ALL SELECT "media_jobs", COUNT(*) FROM media_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3)
UNION ALL SELECT "compression_jobs", COUNT(*) FROM compression_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3) OR validationLeaseExpiresAt > UTC_TIMESTAMP(3)
UNION ALL SELECT "archive_jobs", COUNT(*) FROM archive_jobs WHERE leaseUntil > UTC_TIMESTAMP(3)
UNION ALL SELECT "thumbnail_replica_queue", COUNT(*) FROM thumbnail_replica_queue WHERE lease_expires_at > UTC_TIMESTAMP(3)
UNION ALL SELECT "upload_sessions_active", COUNT(*) FROM upload_sessions WHERE status = "active";'

db=(mariadb --defaults-file=/etc/9drive/mysql-admin.cnf -N nine)
if [[ -n ${SHOUDO_PASS:-} ]]; then
  out=$({ printf '%s\n' "$SHOUDO_PASS"; printf '%s\n' "$query"; } | ssh -o BatchMode=yes ono \
    "sudo -S ${db[*]} 2>/dev/null")
else
  out=$(printf '%s\n' "$query" | ssh -o BatchMode=yes ono \
    "sudo -n ${db[*]} 2>/dev/null") || {
      echo 'check-drain: cannot read Ono database (run: ssh ono sudo -v)' >&2
      exit 2
    }
fi

total=0
while IFS=$'\t' read -r table count; do
  [[ -n $table && -n $count ]] || continue
  printf 'active-leases %s=%s\n' "$table" "$count"
  total=$((total + count))
done <<<"$out"

if (( total > 0 )); then
  echo "check-drain: NOT drained ($total active leases) - do not stop workers or the API" >&2
  exit 1
fi
echo 'check-drain: drained (0 active leases)'
