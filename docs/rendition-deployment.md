# Rendition worker deployment

Compose runs two separate single-flight rendition workers alongside the backend:
`rendition-image-worker` (medium WebP image previews) and
`rendition-video-worker` (probe, remux, poster, storyboard and H.264/AAC HLS).
Both are default-on in the root Compose stack and in the standalone
`9drive/docker-compose.yml`. They are independent of `AI_ENABLED`: both build
the core backend image with `AI_ENABLED=false`, which already contains
`ffmpeg`, `ffprobe`, libx264 and AAC encoding/decoding.

| Service | Entrypoint (`/app`) | Purpose |
| --- | --- | --- |
| `backend` | `/usr/local/bin/9drive-backend-entrypoint` | Serves preview metadata/artifacts and schedules on-demand jobs. |
| `rendition-image-worker` | `node dist/modules/renditions/worker.js image` | One image job at a time. |
| `rendition-video-worker` | `node dist/modules/renditions/worker.js video` | One video job at a time. |

The workers override the backend entrypoint directly; they do not run
migrations, seed scripts, the media worker credential wrapper or the
compression worker wrapper. They receive the database URL and the backend
environment needed to read private source files and validate source versions.
They never run AI code and do not mount the media or compression secret volumes
or publish ports.

## Shared private rendition volume

All three services mount the named volume `rendition_outputs` at
`/var/lib/9drive/renditions`, and set:

```text
RENDITION_ROOT=/var/lib/9drive/renditions
```

Only `backend`, `rendition-image-worker` and `rendition-video-worker` mount
this volume. It contains private job/queue files, scratch space and derived
previews (`preview.webp`, posters, fast-start remuxes, storyboard sprites/WebVTT
and HLS playlists/segments). It is not a cache to place on a public path, and
no other container or host service should mount it.

The image creates `/var/lib/9drive/renditions` in the backend image. On a fresh
named volume Docker initializes the volume from that directory. Preserve the
volume across container recreation, image upgrades and rollbacks; do not use
`docker compose down -v` on an installation whose derivatives you want to keep.
Deleting the volume only discards regenerable previews and queue state, never
provider originals, but it also loses pending work and eviction state.

The backend and workers share the backend's UID so the owner-only queue files
and directories created under `RENDITION_ROOT` are readable by both processes.
The workers still use read-only root filesystems, bounded `/tmp` tmpfs, dropped
capabilities (`cap_drop: [ALL]`) and `no-new-privileges`, and they have no
published ports. Keep the volume filesystem private to the Compose project.

## Environment

`.env.example` and `9drive/.env.docker.example` expose the operational
switches. Compose passes them to the relevant services.

| Variable | Default | Applies to | Notes |
| --- | --- | --- | --- |
| `RENDITION_ROOT` | `/var/lib/9drive/renditions` | backend and workers | Fixed inside Compose to match the shared volume mount. Unset/blank disables the queue and falls back to originals when running a local process. |
| `RENDITION_GPU` | empty (CPU) | video worker | Set to `nvenc` to request NVIDIA NVENC hardware encoding. The worker probes the encoder and falls back to CPU libx264 when the device, driver or encoder is unavailable. Any other/blank value uses CPU. |
| `RENDITION_TIERS` | `480,720` | video worker | Comma-separated HLS ladder heights from `360,480,720,1080`. Heights above the source are not upscaled; small sources still get one proportional rendition. Invalid values fail the video render; validate before deployment. |
| `RENDITION_IMAGE_BACKFILL` | `false` | backend/workers | Literal `true` enables the low-priority image backfill scanner. Leave `false` by default, especially on existing libraries. |
| `RENDITION_MAX_JOBS` | `256` | backend/workers | Queue capacity (`4`–`4096`). Backfill can use only the reserved low-priority quarter. |
| `RENDITION_IMAGE_MAX_INPUT_BYTES` | `67108864` | backend/image worker | Maximum source image size (64 MiB); larger files stay on original delivery. |
| `RENDITION_VIDEO_MAX_INPUT_BYTES` | `10737418240` | backend/video worker | Maximum source video size (10 GiB); larger files stay on original delivery. |
| `RENDITION_CACHE_MAX_BYTES` | `21474836480` | workers/backend | Derivative cache quota (20 GiB default). Eviction never touches provider originals. |
| `RENDITION_CACHE_MAX_AGE_MS` | `2592000000` | workers/backend | Maximum derivative age (30 days default) before eviction considers it. |
| `RENDITION_EVICTION_GRACE_MS` | `7200000` | workers/backend | Minimum recency grace before eviction (2 hours default). |
| `RENDITION_ORPHAN_MS` | `900000` | workers/backend | Age before stale scratch/orphan reservations are repaired (15 minutes default). |
| `RENDITION_FAILED_TTL_MS` | `86400000` | workers/backend | Failed job retention (24 hours default). |
| `RENDITION_CLEANUP_BATCH` | `100` | workers/backend | Bounded cleanup pass size. |
| `RENDITION_BACKFILL_BATCH` | `25` | backfill scanner | Image backfill page size (`1`–`200`). |
| `RENDITION_BACKFILL_RESCAN_MS` | `86400000` | backfill scanner | Delay before restarting a completed image backfill pass (24 hours default). |

Only the required switches (`RENDITION_GPU`, `RENDITION_TIERS`,
`RENDITION_IMAGE_BACKFILL`) are interpolated in the base Compose files. The
remaining tuning variables are read by the application from the container
environment; set them through a private Compose override if you need to change
the defaults. Do not put worker tokens, database passwords, provider secrets or
rendition contents in `RENDITION_*` files or logs.

The worker environment intentionally includes the same `DATABASE_URL`,
`JWT_ACCESS_SECRET`, `TOKEN_ENCRYPTION_KEY`, `FRONTEND_URL` and Google/AWS
provider settings as the backend because source staging uses the existing
provider adapters. Credentials stay in the container environment; the shared
volume only contains queue state and derived artifacts.

## Resource limits and isolation

Base Compose limits each worker so background encoding cannot starve
thumbnails, compression or uploads:

| Service | CPUs | Memory | `/tmp` tmpfs | PIDs | Root filesystem |
| --- | ---: | ---: | ---: | ---: | --- |
| `rendition-image-worker` | 1.0 | 1 GiB | 512 MiB | 128 | read-only |
| `rendition-video-worker` | 2.0 | 4 GiB | 2 GiB | 128 | read-only |

Both services also set `mem_limit`, `deploy.resources.limits`, `cpus`,
`cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]` and `read_only: true`.
The video worker runs one render at a time; the image worker also handles one
job at a time. The two kinds have separate job directories and separate slot
budgets, so a saturated video encode does not block image previews.

The video pipeline stages bounded source bytes, renders segments/poster in
scratch and atomically publishes a manifest. Output is bounded by input size
ceilings, the cache quota, wall-clock timeouts and process limits. If you raise
CPU, memory or `/tmp`, size all three together: the tmpfs pages count against
the container memory cgroup and an undersized scratch disk fails large video
renders. Do not grant additional capabilities or mount provider credential
files into either worker.

## GPU option

`RENDITION_GPU=nvenc` is optional and only affects the video worker. It makes
the FFmpeg invocation try NVENC first, then fall back to CPU libx264 if the GPU
is absent, the driver is unavailable or the encoder fails. The stock Alpine
`ffmpeg` package in the backend image does not include `h264_nvenc`, so on the
stock image `RENDITION_GPU=nvenc` safely falls back to CPU. To actually use
NVENC:

1. Build a backend image whose FFmpeg includes NVIDIA encode support and keep
   the same shared `/app` layout, ffprobe and CPU fallback.
2. Grant only the video worker access to the GPU through a private Compose
   override, for example:

```yaml
services:
  rendition-video-worker:
    gpus: all
```

3. Set `RENDITION_GPU=nvenc` in the deployment environment and recreate the
   video worker. Verify a real HLS render and fallback before relying on it.
4. To roll back to CPU-only operation, clear `RENDITION_GPU` and recreate the
   video worker. No image rebuild is required.

An invalid or unavailable GPU must never block original delivery; keep the CPU
fallback and re-check resource limits after enabling GPU access.

## Backfill and cache eviction

`RENDITION_IMAGE_BACKFILL` defaults to `false`. Existing images are not scanned
or transcoded automatically. Newly requested previews and explicit requests
still enqueue on-demand work. Backfill uses the reserved low-priority quarter
of `RENDITION_MAX_JOBS` and stores a checkpoint under `RENDITION_ROOT`; it is
replay-safe and bounded per page. Enable it only after measuring storage, CPU
and provider egress, then recreate the services that read it. To stop scanning,
set it back to `false` (or remove the override) and recreate; already queued
jobs are still processed unless workers are stopped or the queue is drained.
There is no automatic video backfill.

Derivatives are evicted by the bounded cleanup pass according to
`RENDITION_CACHE_MAX_BYTES`, `RENDITION_CACHE_MAX_AGE_MS` and
`RENDITION_EVICTION_GRACE_MS`. Active playback pins and recent directory
activity are respected. Eviction moves only derivative directories to
`trash`; provider originals are never deleted or modified. Incomplete/crashed
job scratch is repaired after `RENDITION_ORPHAN_MS`.

## Config checks and rollout

Run these checks from the deployment root before rolling out. They only
validate configuration and do not render live media or print secrets:

```sh
docker compose config -q
(cd 9drive && docker compose config -q)
bash ops/media/check.sh
```

`ops/media/check.sh` validates both Compose variants, the existing worker
isolation, env examples and proxy/PWA checks. The backend image can be built
without AI:

```sh
docker compose build backend rendition-image-worker rendition-video-worker
```

The backend Dockerfile verifies `ffmpeg`, `ffprobe`, HEVC/dav1d decoders and
libx264/AAC encoders at build time. If any of those checks fail, fix the image
base/package before deploying; do not let the workers start without `ffprobe`.

Recommended rollout order:

1. Preserve the previous backend, frontend, media-worker and compression-worker
   images and take a database backup. Review Compose/env changes separately so
   the previous images can still run with the new environment.
2. Confirm `RENDITION_IMAGE_BACKFILL=false` and `RENDITION_GPU=` (CPU) for the
   first rollout, and start with the default `RENDITION_TIERS=480,720`.
3. Build and recreate backend first, then both rendition workers, then the
   frontend if its config/image changed. For a worker-only rollout use
   `docker compose up -d --no-build --no-deps rendition-image-worker
   rendition-video-worker` after backend readiness. The workers depend on the
   backend health check because migrations must have run first.
4. Verify `docker compose ps` shows no published ports for either worker and
   all services healthy/started; inspect `docker compose logs --tail=100
   rendition-image-worker rendition-video-worker` for startup errors only.
5. On a disposable test library (never a live user library), upload or open a
   small image and video, confirm the preview endpoint transitions from
   `pending` to `ready`, `/files/:id/medium` returns a WebP or bounded `202`,
   and HLS master/segments load and seek. Confirm the original remains
   downloadable and unchanged. Check `RENDITION_ROOT` has only expected
   derivative/queue directories and that both workers stay within their resource
   limits.
6. Enable `RENDITION_IMAGE_BACKFILL=true` only after measuring storage, CPU,
   queue depth and provider egress; roll out to a small cohort first. Never
   enable it just to test a deployment.

Useful inspection commands (avoid dumping container environments or rendered
Compose configs into shared logs):

```sh
docker compose ps rendition-image-worker rendition-video-worker
docker compose logs --tail=100 rendition-image-worker rendition-video-worker
docker compose exec backend node -e "console.log(process.env.RENDITION_ROOT)"
```

Do not delete `rendition_outputs` while workers are running or during a normal
rollback.

## Rollback and data safety

Renditions are additive derivatives and never mutate or delete provider
originals. A rollback stops new expensive work and restores original/previous
delivery behavior; it does not undo files already published to the private
volume, but those files are ignored by releases that do not read
`RENDITION_ROOT`.

1. **Stop new rendition work.** Stop both workers first, for example
   `docker compose stop rendition-image-worker rendition-video-worker`. They
   finish or abandon in-flight jobs safely; incomplete scratch is repaired by
   the cleanup pass after `RENDITION_ORPHAN_MS`. Do not delete the volume yet.
2. **Disable backfill.** Set `RENDITION_IMAGE_BACKFILL=false` (or remove the
   override) and recreate any backend/worker that reads it.
3. **Restore application images together.** Follow the normal release/rollback
   procedure and restore the previous backend, frontend, media-worker,
   compression-worker and frontend images with the matching database state and
   volumes. Keep `rendition_outputs` and all existing media/compression secret
   volumes. Do not restore a database over newer provider publications; a
   backup cannot undo provider-side changes.
4. **Remove new services if the previous Compose file did not define them.**
   The previous backend ignores `RENDITION_ROOT` and ignores the rendition
   volume. Remove only the two rendition worker containers/services after the
   old backend is healthy, or leave them stopped while keeping the volume for
   a later re-enable.
5. **Verify rollback.** Confirm backend `/ready`, frontend rendering and
   authenticated/public preview delivery work. Preview endpoints should fall
   back to the original stream (or previous implementation behavior), and no
   new rendition jobs should be claimed. Confirm the MySQL container was not
   recreated and existing media/compression workers still run their saved
   images.
6. **Re-enabling later.** Start the backend with the new image first, then the
   two workers. Reuse the preserved `rendition_outputs`; stale/orphaned entries
   are reconciled by the cleanup pass. Do not recreate the volume unless
   discarding pending work and regenerable derivatives is intentional.

For a GPU-only rollback, clear `RENDITION_GPU` and recreate just
`rendition-video-worker`; keep CPU fallback enabled. For a tier rollout
rollback, restore the previous `RENDITION_TIERS` value and recreate the video
worker. Existing ready manifests generated under the previous configuration
remain servable until invalidated/evicted; configuration changes apply to new
renders.

## Implementation references

- Queue, delivery and cleanup: `9drive/backend/src/modules/renditions/`
- Worker entrypoint: `node dist/modules/renditions/worker.js image|video`
- Backend image: `9drive/backend/Dockerfile`
- Compose: `docker-compose.yml` and `9drive/docker-compose.yml`
- Environment examples: `.env.example` and `9drive/.env.docker.example`
- Preview/streaming design and delivery contract: [media-preview-and-streaming.md](media-preview-and-streaming.md)
- Worker queue and tuning defaults: `9drive/backend/src/modules/renditions/queue.ts`, `cleanup.ts`, `backfill.ts`.
