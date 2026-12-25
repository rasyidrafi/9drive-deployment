# Rendition workers

Run **one** `rendition-image-worker` and **one** `rendition-video-worker`. The API and both workers share the private `rendition_outputs` volume at `/var/lib/9drive/renditions`. Without `RENDITION_ROOT`, the API uses originals. Never serve this volume directly.

The filesystem must support coherent directory reads, atomic rename, exclusive creation and fsync. Keep clocks synchronized and the stale-lock timeout longer than host pauses. Apply hard disk limits separately: job watchdogs and cache targets can overshoot. Preserve the volume during rollback; deleting it loses pending work.

## Rollout

1. Back up MySQL and retain the current images. Run `docker compose config -q` and `bash ops/media/check.sh`. Keep backfill off, use CPU and start with `480,720` tiers.
2. Build the backend and both workers. Recreate the backend first; wait for migrations and `/ready`. Then start the workers and frontend. Keep workers private, non-root and resource-limited.
3. Run the [playback checks](playback.md#verify). Monitor queue depth, scratch use, CPU and provider egress before enabling image backfill. Turning backfill off stops scanning, not jobs already queued.
4. For NVENC, provide FFmpeg with `h264_nvenc`, drivers and GPU access only to the video worker. Verify CPU fallback. Clear `RENDITION_GPU` and recreate that worker to revert.
5. For rollback stop both workers, disable backfill, restore compatible [application images](../../ops/release/README.md) and check readiness and original delivery. Keep volumes and do not rewind MySQL over provider changes.

## Queue and cache

Requests deduplicate by owner, source version and profile. Interactive requests promote queued backfill. Missing capacity, oversized inputs and cache failures fall back to originals. Crashed jobs retry up to the attempt limit. Publication rechecks the source before atomic rename. Same-key S3 overwrites with unchanged recorded size and checksum require provider refresh.

HLS and remux manifests pin artifacts for six minutes. Authorized HEAD requests renew every four minutes, even while paused. Pins block eviction, not revocation. Cleanup removes only derivatives and abandoned scratch.

## Runtime settings

Use the same settings across processes. Recreate all after profile changes. These are process defaults; Compose sets `RENDITION_ROOT` explicitly.

| Variable | Default | Meaning |
| --- | --- | --- |
| `RENDITION_ROOT` | unset | Shared private persistent directory; unset disables the feature. |
| `RENDITION_MAX_JOBS` | `256` | Shared bound on queued/running jobs (4–4096). Backfill may only occupy the first quarter; interactive work can use all slots. Use the same value everywhere. |
| `RENDITION_MAX_ATTEMPTS` | `3` | Per-identity attempts, including a crashed running attempt. |
| `RENDITION_RETRY_BASE_MS` | `30000` | Exponential retry delay, capped at one hour. |
| `RENDITION_FAILED_TTL_MS` | `86400000` | Retain terminal failures before allowing a new request to retry. |
| `RENDITION_POLL_MS` | `2000` | Idle worker poll interval. |
| `RENDITION_WORKER_LOCK_STALE_MS` | `60000` | Heartbeat age before a replacement worker may recover a lock. |
| `RENDITION_ORPHAN_MS` | `900000` | Minimum age for abandoned queue reservations, temporary jobs and cleanup locks. |
| `RENDITION_IMAGE_MAX_INPUT_BYTES` | `67108864` | Image source-size scheduling/staging bound; the renderer hard cap is currently 64 MiB even if a larger value is set. |
| `RENDITION_VIDEO_MAX_INPUT_BYTES` | `10737418240` | Video scheduling/staging bound (10 GiB). Allow scratch space for the source plus all outputs. |
| `RENDITION_IMAGE_MAX_JOB_BYTES` | `536870912` | Combined image scratch source and output watchdog. |
| `RENDITION_VIDEO_MAX_JOB_BYTES` | `32212254720` | Combined video scratch source and output watchdog. |
| `RENDITION_IMAGE_TIMEOUT_MS` | `120000` | Image job deadline. |
| `RENDITION_VIDEO_TIMEOUT_MS` | `7200000` | Video job deadline. |
| `RENDITION_CACHE_MAX_BYTES` | `21474836480` | Soft total published-artifact quota; `0` disables the quota. |
| `RENDITION_ACCOUNT_MAX_BYTES` | `0` | Optional additional soft quota per connected storage account. |
| `RENDITION_METRICS` | `false` | Log only aggregate work measurements per publication: type, times, byte counts and attempts. |
| `RENDITION_CACHE_MAX_AGE_MS` | `2592000000` | Evict older published artifacts; `0` disables age eviction. |
| `RENDITION_EVICTION_GRACE_MS` | `7200000` | Minimum time since last access before eviction, even over quota. |
| `RENDITION_CLEANUP_INTERVAL_MS` | `300000` | Interval between cleanup passes per worker. |
| `RENDITION_CLEANUP_BATCH` | `100` | Maximum artifacts evicted in one pass. |
| `RENDITION_IMAGE_BACKFILL` | `false` | Set exactly `true` to enable image-only backfill. Video backfill is never automatic. |
| `RENDITION_BACKFILL_INTERVAL_MS` | `30000` | Minimum interval between backfill pages, when interactive work is idle. |
| `RENDITION_BACKFILL_BATCH` | `25` | Maximum files per page (1–200). |
| `RENDITION_BACKFILL_RESCAN_MS` | `86400000` | Delay after a completed full scan before starting another. |
| `RENDITION_STORYBOARD` | `false` | Set exactly `true` to request optional video timeline sprites/cues. |
| `RENDITION_TIERS` | `480,720` | HLS height tiers; accepted values are `360,480,720,1080`. |
| `RENDITION_GPU` | unset | `nvenc` requests GPU encoding with CPU fallback; ensure the worker has the matching drivers. |
