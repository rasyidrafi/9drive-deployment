# Rendition queue and worker operations

The optional image and video rendition workers use a durable filesystem queue,
not a new database table. The API and both workers must mount the **same private,
persistent** `RENDITION_ROOT`. If it is unset, the API reports `original` and
the worker exits without importing its database/provider dependencies.

Run one process of each kind (never scale either kind above one replica):

```sh
node dist/modules/renditions/worker.js image
node dist/modules/renditions/worker.js video
```

Both workers need the normal database and provider credentials/configuration,
and FFmpeg/FFprobe on `PATH` (images may also need FFmpeg for HEIF). Run as a
non-root user with private filesystem permissions. Do not serve this directory
as static content: authorized API routes alone must serve the derivatives. The
mount must support atomic same-filesystem rename, exclusive creation and file
and directory `fsync`, and all replicas must see coherent directory contents.
Do not use ephemeral per-container filesystems or assume an object-store FUSE
mount provides those semantics. Back up originals independently; everything in
this directory is regenerable but queue loss will discard pending work.

Configure CPU, memory, process count, **hard volume/scratch quota**, network and
shutdown grace limits externally. `RENDITION_*_MAX_JOB_BYTES` is a periodic
cooperative watchdog plus a final check, not a hard disk limit: writes can
overshoot between checks. The cache quota is a soft target and can be exceeded
by scratch data, queued work, active leases and the eviction grace period.

All API instances and workers must use the same queue capacity and profile
settings. In particular `RENDITION_TIERS` and `RENDITION_STORYBOARD` are part
of the video version key. Restart all processes together after changing them.
The per-kind filesystem lock, heartbeat and crash recovery are a safeguard,
not distributed consensus: the orchestrator must enforce one worker per kind
and prevent split brain. Use synchronized clocks and a lock-stale threshold
longer than any expected host pause. Restarting a crashed worker requeues its
running job; exhausted attempts remain failed until their retention expires.
SIGTERM/SIGINT abort work. A cancellation-ignoring renderer makes the worker
exit rather than starting another job.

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

Numeric settings are decimal integers; invalid values revert to their defaults
and out-of-range values are clamped. An unknown or oversized media type, full
queue, disabled cache or cache I/O error falls back to the original rather
than blocking delivery. Failed jobs return `failed` until their retention
expires. Repeated requests deduplicate on an opaque owner/source/profile hash;
a viewer request promotes an existing backfill job. Backfill checkpoints after
each item and waits for reserved capacity rather than skipping saturated work.

The worker stages privately, validates paths and output, rechecks source state,
then atomically publishes a versioned artifact directory. New versions cannot
read artifacts of replaced sources. A cache hit returns relative artifact names,
never provider identifiers or filesystem paths. Cleanup only visits this
private root and never removes originals. Delete this root only while workers
are stopped; cache and pending work will be regenerated on subsequent requests.
Published quota accounting includes payload bytes and a small per-artifact
metadata estimate; it is not an exact filesystem block accounting tool.
Eligible MP4s first use a version-validated 2 MiB prefix probe; when it can
prove direct playback is appropriate, the worker avoids staging the remainder.
Otherwise it stages the full source. Enabling storyboards requires full staging.
The source key inherits the existing media-version limitation: an out-of-band,
same-key S3 overwrite without a changed size/checksum in the database cannot be
identified as a new cached version without a provider refresh/version check.

**Playback retention:** A ready HLS/remux manifest pins its version for six
minutes. The player refreshes the pin via an authorized HEAD every four minutes,
including when paused. Closing stops renewal; suspended tabs can outlive the pin.
Individual remux transfers also hold a lease until the response closes. Recently
accessed files get the configured grace period. A pin prevents quota eviction;
it does not confer access or bypass revocation.
