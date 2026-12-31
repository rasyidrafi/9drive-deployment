# Rendition coordinators and external workers

Start one image and one video coordinator with the API. They share a private `RENDITION_ROOT` containing queue records, locks, manifests and small JSON receipts. An entry named after a WebP, MP4, VTT or HLS asset contains only its receipt. Keep this directory outside the web root. Create a clean directory at the direct-storage cutover. Never copy old cached media into it.

## Publication

1. Enroll an [external processing worker](../../9drive/workers/README.md) for `image.rendition`, `video.rendition` and `video.frame`. The registered owner must own the source.
2. A preview request can queue a source-bound job. A coordinator checks the current file and sends an authorized source reference to the selected executor. The executor gets the original directly from S3 and renders using worker-local scratch.
3. For each output, request a scoped URL and upload directly to S3. Acknowledge its digest, size and name. When storage omits SHA-256, the executor reads back the exact generation and verifies it before acknowledgment. Publication rechecks permissions, source generation, lease and receipt references.
4. The signed [playback path](playback.md) is available once the coordinator publishes the manifest. A small healthy image may reuse the original. A missing or expired receipt is regenerated through the queue.

## Queue and storage

A foreground request can promote a backfill entry. Monitor queue capacity, worker heartbeat and the storage account's free space. Receipt eviction only removes the local publication record. Private S3 artifacts remain subject to source deletion and storage retention. Ensure enough scratch on the external worker for the source, intermediate files and outputs.

## Runtime settings

Use the same settings across processes. Recreate all after profile changes. These are process defaults; Compose sets `RENDITION_ROOT` explicitly.

| Variable | Default | Meaning |
| --- | --- | --- |
| `RENDITION_ROOT` | unset | Private shared metadata directory. Unset disables rendition scheduling. |
| `RENDITION_MAX_JOBS` | `256` | Shared bound on queued/running jobs (4–4096). Backfill may only occupy the first quarter; interactive work can use all slots. Use the same value everywhere. |
| `RENDITION_MAX_ATTEMPTS` | `3` | Per-identity attempts, including a crashed running attempt. |
| `RENDITION_RETRY_BASE_MS` | `30000` | Exponential retry delay, capped at one hour. |
| `RENDITION_FAILED_TTL_MS` | `86400000` | Retain terminal failures before allowing a new request to retry. |
| `RENDITION_POLL_MS` | `2000` | Idle worker poll interval. |
| `RENDITION_WORKER_LOCK_STALE_MS` | `60000` | Heartbeat age before a replacement worker may recover a lock. |
| `RENDITION_ORPHAN_MS` | `900000` | Minimum age for abandoned queue reservations, temporary jobs and cleanup locks. |
| `RENDITION_IMAGE_MAX_INPUT_BYTES` | `67108864` | Image source-size scheduling/staging bound; the renderer hard cap is currently 64 MiB even if a larger value is set. |
| `RENDITION_VIDEO_MAX_INPUT_BYTES` | `10737418240` | Video scheduling/staging bound (10 GiB). Allow scratch space for the source plus all outputs. |
| `RENDITION_IMAGE_MAX_JOB_BYTES` | `536870912` | Image job and receipt validation bound. |
| `RENDITION_VIDEO_MAX_JOB_BYTES` | `45097156608` | Video job and receipt validation bound. |
| `RENDITION_IMAGE_TIMEOUT_MS` | `120000` | Image job deadline. |
| `RENDITION_VIDEO_TIMEOUT_MS` | `7200000` | Video job deadline. |
| `RENDITION_CACHE_MAX_BYTES` | `21474836480` | Soft total published-artifact quota; `0` disables the quota. |
| `RENDITION_ACCOUNT_MAX_BYTES` | `0` | Optional additional soft quota per connected storage account. |
| `RENDITION_METRICS` | `false` | Log only aggregate work measurements per publication: type, times, byte counts and attempts. |
| `RENDITION_CACHE_MAX_AGE_MS` | `2592000000` | Evict older published artifacts; `0` disables age eviction. |
| `RENDITION_EVICTION_GRACE_MS` | `7200000` | Minimum time since last access before eviction, even over quota. |
| `RENDITION_CLEANUP_INTERVAL_MS` | `300000` | Interval between cleanup passes per worker. |
| `RENDITION_CLEANUP_BATCH` | `100` | Maximum artifacts evicted in one pass. |
| `RENDITION_IMAGE_BACKFILL` | `false` | Set exactly `true` to enable image-only backfill. Does not enable video backfill. |
| `RENDITION_VIDEO_BACKFILL_ONCE` | `false` | On the video dispatcher, set to `true` to queue missing renditions for current, published Compression results once per playback policy. Uses reserved background capacity, checkpoints on disk, and does not rewrite video files. |
| `RENDITION_BACKFILL_INTERVAL_MS` | `30000` | Minimum interval between backfill pages, when interactive work is idle. |
| `RENDITION_BACKFILL_BATCH` | `25` | Maximum files per page (1–200). |
| `RENDITION_BACKFILL_RESCAN_MS` | `86400000` | Delay after a completed full scan before starting another. |
| `RENDITION_STORYBOARD` | `false` | Set exactly `true` to request optional video timeline sprites/cues. |
| `RENDITION_TIERS` | `720,1080` | HLS height tiers. Supported targets are `720` and `1080`. Small sources keep their original height. |
| `RENDITION_GPU` | unset | `nvenc` requests GPU encoding on the external worker. Install the matching drivers there. |
