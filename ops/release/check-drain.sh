#!/usr/bin/env bash
# Read-only drain gate for native deploys (see current_deployment.md).
# A point-in-time zero-lease check, not a lock on new work. Quiesce admissions
# and claims first. Run immediately before stopping workers/API and again before
# switching the release symlink. Never stop units with active leases to speed a
# deploy: wait and re-run instead.
#
# Usage: ops/release/check-drain.sh [bull|ono]
# Bull is production; 'ono' is for inspecting the retired source only.
# SHOUDO_PASS remains supported for a noninteractive Ono sudo check.
set -euo pipefail

# Only in-flight operation leases belong here. In particular:
# - upload_sessions.s3_busy is the 15-minute operation lease from
#   UPLOAD_LEASE_MS/isFreshBusy. s3_multipart is resumable state retained for
#   48 hours, not an active lease, and must not block a deploy. "active" is
#   not an upload-session state in the direct-upload schema.
# - Verification workers lease files.verify_after, compression derivative
#   outputVerifyAfter, and private_artifacts.verify_after. These fields also
#   store retry timestamps; count a future value conservatively, because a
#   retry cannot be distinguished from a live lease by a database read.
# Older previous releases may not have the newest tables or columns yet, and a
# fresh install may have no rows. Each optional check is gated on
# information_schema metadata and reports 0 when its schema is not present.
query=$(cat <<'SQL'
SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'processing_jobs' AND column_name = 'leaseExpiresAt') = 1,
  'SELECT "processing_jobs", COUNT(*) FROM processing_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3)',
  'SELECT "processing_jobs", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'ai_jobs' AND column_name = 'lease_expires_at') = 1,
  'SELECT "ai_jobs", COUNT(*) FROM ai_jobs WHERE lease_expires_at > UTC_TIMESTAMP(3)',
  'SELECT "ai_jobs", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'media_jobs' AND column_name = 'leaseExpiresAt') = 1,
  'SELECT "media_jobs", COUNT(*) FROM media_jobs WHERE leaseExpiresAt > UTC_TIMESTAMP(3)',
  'SELECT "media_jobs", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @where = NULLIF(IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'compression_jobs' AND column_name = 'leaseExpiresAt') = 1,
  'leaseExpiresAt > UTC_TIMESTAMP(3)', ''), '');
SET @where = CONCAT_WS(' OR ', @where, NULLIF(IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'compression_jobs' AND column_name = 'validationLeaseExpiresAt') = 1,
  'validationLeaseExpiresAt > UTC_TIMESTAMP(3)', ''), ''));
SET @sql = IF(@where IS NULL OR @where = '',
  'SELECT "compression_jobs", 0',
  CONCAT('SELECT "compression_jobs", COUNT(*) FROM compression_jobs WHERE ', @where));
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'archive_jobs' AND column_name = 'leaseUntil') = 1,
  'SELECT "archive_jobs", COUNT(*) FROM archive_jobs WHERE leaseUntil > UTC_TIMESTAMP(3)',
  'SELECT "archive_jobs", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'thumbnail_replica_queue' AND column_name = 'lease_expires_at') = 1,
  'SELECT "thumbnail_replica_queue", COUNT(*) FROM thumbnail_replica_queue WHERE lease_expires_at > UTC_TIMESTAMP(3)',
  'SELECT "thumbnail_replica_queue", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'upload_sessions' AND column_name IN ('status', 's3_updated_at')) = 2,
  'SELECT "upload_sessions_busy", COUNT(*) FROM upload_sessions WHERE status = "s3_busy" AND s3_updated_at > UTC_TIMESTAMP(3) - INTERVAL 900 SECOND',
  'SELECT "upload_sessions_busy", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND table_name = 'files' AND column_name IN ('status', 'deleted_at', 'provider', 'verify_after')) = 4,
  'SELECT "file_verifications", COUNT(*) FROM files WHERE status = "active" AND deleted_at IS NULL AND provider = "s3" AND verify_after > UTC_TIMESTAMP(3)',
  'SELECT "file_verifications", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND (
     (table_name = 'compression_jobs' AND column_name IN ('fileId', 'userId', 'mode', 'status', 'outputVerifyAfter', 'outputModifiedAt'))
     OR (table_name = 'files' AND column_name IN ('id', 'user_id', 'status', 'deleted_at', 'provider')))) = 11,
  'SELECT "compression_output_verifications", COUNT(*) FROM compression_jobs j JOIN files f ON f.id = j.fileId AND f.user_id = j.userId WHERE j.status = "completed" AND j.mode = "derivative" AND j.outputModifiedAt IS NULL AND j.outputVerifyAfter > UTC_TIMESTAMP(3) AND f.status = "active" AND f.deleted_at IS NULL AND f.provider = "s3"',
  'SELECT "compression_output_verifications", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;

SET @sql = IF(
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND (
     (table_name = 'private_artifacts' AND column_name IN ('file_id', 'user_id', 'account_id', 'verify_after', 'verified_etag', 'verified_modified_at', 'delete_after'))
     OR (table_name = 'files' AND column_name IN ('id', 'user_id', 'connected_account_id', 'status', 'deleted_at', 'provider')))) = 13,
  'SELECT "private_artifact_verifications", COUNT(*) FROM private_artifacts a JOIN files f ON f.id = a.file_id AND f.user_id = a.user_id AND f.connected_account_id = a.account_id WHERE a.verify_after > UTC_TIMESTAMP(3) AND a.verified_etag IS NOT NULL AND a.verified_modified_at IS NULL AND a.delete_after IS NULL AND f.status = "active" AND f.deleted_at IS NULL AND f.provider = "s3"',
  'SELECT "private_artifact_verifications", 0');
PREPARE check_drain FROM @sql;
EXECUTE check_drain;
DEALLOCATE PREPARE check_drain;
SQL
)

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

expected=(processing_jobs ai_jobs media_jobs compression_jobs archive_jobs thumbnail_replica_queue upload_sessions_busy file_verifications compression_output_verifications private_artifact_verifications)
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
