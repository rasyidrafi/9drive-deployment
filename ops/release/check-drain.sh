#!/usr/bin/env bash
# Read-only drain gate for native deploys (see current_deployment.md).
# Exits 0 only when no worker holds an active lease on the selected host. Run this
# immediately before stopping workers/API and again before switching the
# release symlink. Never stop units with active leases to speed a deploy:
# wait and re-run instead.
#
# Usage: ops/release/check-drain.sh [bull|ono]
# Bull is production; 'ono' is for inspecting the retired source only.
# SHOUDO_PASS remains supported for a noninteractive Ono sudo check.
set -euo pipefail

query='
SELECT "processing_jobs", COUNT(*) FROM processing_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3)
UNION ALL SELECT "ai_jobs", COUNT(*) FROM ai_jobs WHERE lease_expires_at > UTC_TIMESTAMP(3)
UNION ALL SELECT "media_jobs", COUNT(*) FROM media_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3)
UNION ALL SELECT "compression_jobs", COUNT(*) FROM compression_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3) OR validationLeaseExpiresAt > UTC_TIMESTAMP(3)
UNION ALL SELECT "archive_jobs", COUNT(*) FROM archive_jobs WHERE leaseUntil > UTC_TIMESTAMP(3)
UNION ALL SELECT "thumbnail_replica_queue", COUNT(*) FROM thumbnail_replica_queue WHERE lease_expires_at > UTC_TIMESTAMP(3)
UNION ALL SELECT "upload_sessions_active", COUNT(*) FROM upload_sessions WHERE status = "active";'

if (( $# > 1 )); then
  echo 'usage: check-drain.sh [bull|ono]' >&2
  exit 2
fi
case "${1:-bull}" in
  bull)
    remote='sudo -n docker exec -i 9drive-mysql mysql --defaults-extra-file=/run/9drive-mysql-secrets/client.cnf -N nine'
    if ! out=$(printf '%s\n' "$query" | ssh -o BatchMode=yes bull "$remote"); then
      echo 'check-drain: cannot read Bull database' >&2
      exit 2
    fi ;;
  ono)
    remote='mariadb --defaults-file=/etc/9drive/mysql-admin.cnf -N nine'
    if [[ -n ${SHOUDO_PASS:-} ]]; then
      out=$({ printf '%s\n' "$SHOUDO_PASS"; printf '%s\n' "$query"; } | ssh -o BatchMode=yes ono "sudo -k -S -p '' $remote") || exit 2
    else
      out=$(printf '%s\n' "$query" | ssh -o BatchMode=yes ono "sudo -n $remote") || exit 2
    fi ;;
  *) echo 'usage: check-drain.sh [bull|ono]' >&2; exit 2 ;;
esac

expected=(processing_jobs ai_jobs media_jobs compression_jobs archive_jobs thumbnail_replica_queue upload_sessions_active)
mapfile -t rows <<< "$out"
if (( ${#rows[@]} != ${#expected[@]} )); then
  echo 'check-drain: incomplete lease results' >&2
  exit 2
fi

total=0
for i in "${!expected[@]}"; do
  IFS=$'\t' read -r table count extra <<< "${rows[i]}"
  if [[ $table != "${expected[i]}" || ! $count =~ ^(0|[1-9][0-9]*)$ || -n $extra ]]; then
    echo 'check-drain: invalid lease results' >&2
    exit 2
  fi
  printf 'active-leases %s=%s\n' "$table" "$count"
  total=$((total + count))
done

if (( total > 0 )); then
  echo "check-drain: NOT drained ($total active leases) - do not stop workers or the API" >&2
  exit 1
fi
echo 'check-drain: drained (0 active leases)'
