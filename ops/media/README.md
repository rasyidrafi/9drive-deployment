# Media thumbnails and built-in worker

> **First media-worker release:** `20270102000000_media` renames the worker registry from `ai_workers` to `workers`. There is no compatibility view. Use a fresh database or a coordinated maintenance cutover with a verified pre-migration backup. Do **not** use automatic image-only rollback across this migration: stop writers and restore the matching database and images together. Normal image-only release automation is for subsequent schema-compatible releases.

Compose starts a **default-on** `media-worker` alongside MySQL, the backend and
the frontend. It runs the core backend image (never the optional AI build),
handles `image.thumbnail` and `video.thumbnail`, and uses Sharp plus FFmpeg.
AI is independent: `AI_ENABLED=false` (core) and `AI_ENABLED=true` both run the
same media worker, and thumbnails keep working without AI workers, models or
Redis.

## Provisioning and credentials

No `.env` value or manual step is needed for the built-in media worker. Two
private persistent volumes are created automatically:

- `media_secrets` — mounted read-write only by `backend` and read-only by
  `media-worker` at `/var/lib/9drive/media-secrets`.
- `media_outputs` — mounted read-write only by `backend` at
  `/var/lib/9drive/media` (`MEDIA_OUTPUT_DIR`). Validated WebP derivatives are
  durable outputs here, not a disposable cache.

Before Node starts, `backend` runs the credential wrapper
(`9drive/backend/docker/backend-entrypoint.sh`) and `media-worker` runs
`9drive/backend/docker/media-worker-entrypoint.sh`. The Node helper
(`9drive/backend/docker/worker-token.cjs`) creates a 256-bit random token
(64 lowercase hex characters) once, using an atomic hard link so concurrent
first starts settle on one value. The token is stored at
`/var/lib/9drive/media-secrets/token` with private permissions (directory
`0750`, file `0640`, group `10001`). Both wrappers read it into
`process.env.MEDIA_WORKER_TOKEN` before executing `dist/server.js` or
`dist/scripts/media-worker.js`. The token is never written to `.env`, image
layers, Compose output or logs, and persists across container re-creation and
image upgrades.

`media-worker` is internal-only (no published ports), runs as UID/GID
`10001:10001`, uses a read-only root filesystem with a bounded `/tmp` tmpfs,
drops all Linux capabilities, and has separate CPU/memory/PID limits. It only
receives lease-scoped source ranges and uploads bounded WebP results through
`MEDIA_API_URL=http://backend:4000/media-worker/v1`. It never receives database
access, storage-provider credentials, the outputs volume, or the AI build.

The old `thumbnail_cache` volume and `THUMBNAIL_CACHE_DIR` setting are removed.
There is no fallback path that renders thumbnails inline in the backend.

## Phase 2 thumbnail delivery switches

Two independent, default-on flags control Phase 2 thumbnail delivery. They are
separate from each other and from `AI_ENABLED`, and both work with the built-in
media worker in core or AI builds.

| Layer | Setting | Default | Where it applies |
| --- | --- | --- | --- |
| Server delivery | `THUMBNAIL_REVALIDATION` | `true` | Backend runtime environment; read when `backend` starts. |
| Client reuse | `VITE_THUMBNAIL_REUSE` | `true` | Frontend Vite build argument; baked into the frontend image. |

Set either to `false` to disable that layer without touching the other or the
media worker:

- `THUMBNAIL_REVALIDATION=false` restores non-revalidating private responses
  (`Cache-Control: private, no-store`) for thumbnails. Durable WebP outputs in
  `media_outputs` are retained; recreate the backend service to pick it up
  (`docker compose up -d --force-recreate backend`). No image rebuild or
  media-worker change is needed.
- `VITE_THUMBNAIL_REUSE=false` disables resident client reuse. Concurrent consumers can
  still share in-flight work. HTTP revalidation remains independently controlled. Rebuild and recreate only the
  frontend image (`docker compose build frontend && docker compose up -d
  --force-recreate frontend`); both root and standalone Compose variants and
  `.env.example` / `.env.docker.example` expose the switch.

On stale displays or privacy failures, disable the affected layer immediately,
clear session/cache state in the browser, and keep durable server outputs.
Unversioned thumbnail requests always stay `private, no-store`.

### Proxy and PWA privacy

Private media must never enter a shared CDN, reverse-proxy cache or generic
service-worker cache. The tracked proxies (`9drive/frontend/nginx.conf` and
`nginx/9drive.conf.example`) explicitly disable proxy caching and forward
upstream response headers unchanged. The PWA configuration precaches only
static application-shell build assets, keeps `runtimeCaching` empty, and
excludes API and private route prefixes from navigation fallback. Thumbnail
requests stay authenticated and owner-scoped whether delivered with private
validators or as `private, no-store`. `ops/media/check.sh` verifies the switch
wiring, Docker build argument, env examples, proxy cache policy and PWA cache
configuration alongside the existing worker checks.

## Operating

Use the normal Compose commands from the deployment root:

```sh
docker compose ps
docker compose logs --tail=100 media-worker
```

Admin workers, grants, routing policy, backfill, retry and job status are in
**Settings → Administration → Media Processing / Workers**, or the admin API
under `/system/media` (external `/api/system/media`). Avoid dumping container
environment variables or rendered Compose config; they are not needed for
diagnosis.

The built-in token is shared by the `backend` and `media-worker` services. To
rotate it on a host with a fresh Compose invocation, stop both services, remove
only the token file from the private volume without printing it, then start
the services again so the wrapper bootstraps a new value:

```sh
docker compose stop media-worker backend
docker compose run --rm --no-deps --entrypoint sh backend -ec \
  'rm -f /var/lib/9drive/media-secrets/token'
docker compose up -d backend media-worker frontend
```

Changing or rotating the built-in token does not rotate external worker
credentials. External media workers are enrolled and revoked explicitly by an
administrator through the admin UI/API (`POST /system/media/workers` returns a
one-time token; `PATCH /system/media/workers/:id` pauses, resumes or revokes).
Their credentials are stored hashed in MySQL and are scoped to media task
grants only. Keep those tokens out of argv, logs and committed files.

## Rollback and data safety

- `media_outputs` is backend-owned durable data. Preserve it when rolling back
  or recreating containers. Do not delete the volume during a normal app
  rollback; MySQL's `media_jobs` rows point at its keys. Unreferenced files are
  reconciled by the backend cleanup loop, not by operators.
- `media_secrets` must be preserved together with the running stack. Deleting
  it rotates the built-in token; the backend and media worker must both be
  recreated to pick up the new value.
- Schema migrations are additive and run from the backend entrypoint. Roll back
  app images/config together and keep both volumes; do not run `docker compose
  down -v` on a real installation.
- `docker compose config -q` validates the deployment; `ops/media/check.sh`
  also checks the worker limits, secret wiring, removed cache config and both
  core/AI configurations.

## External worker protocol summary

External media workers authenticate with `Authorization: Bearer <token>` and
use lease-scoped requests with `X-Media-Lease`:

| Method | Path under `/media-worker/v1` | Purpose |
| --- | --- | --- |
| `POST` | `/heartbeat` | `{capacity, formats}` → `204` |
| `POST` | `/claim` | Claim one queued lease → `{job}` or `{job:null}` |
| `POST` | `/jobs/:id/renew` | Renew lease → `{expiresAt}` |
| `GET` | `/jobs/:id/input` | Lease-scoped source bytes with `Range` support |
| `PUT` | `/jobs/:id/result` | Bounded WebP result (max 2 MiB) → `204` |
| `POST` | `/jobs/:id/fail` | `{code}` → `204` |

Leases never appear in URLs. Workers can only access their own leased jobs;
revocation, expiry and source replacement invalidate further input/result
calls. External worker examples, expiry, rotation and revocation (including
owner scoping and explicit per-task approval) are documented alongside the
protocol and admin UI.

## Smart posters (built-in worker)

The worker image includes `9drive-video`, a C helper built against Alpine's libavformat, libavcodec, libavutil and libswscale. The helper gets only source length and bounded byte ranges over pipes. It never gets the worker token, provider credentials or a source URL. Image sequences use bounded compositing or restricted FFmpeg/ffprobe pipes. No AI service, extra port, volume, flag or schema migration is needed.

The worker periodically reports `media.render` aggregate counts when it has work. `sampled` means multiple candidates were available. `single` includes normal stills and degraded single-candidate results. `requests` and `bytes` are attempts made to the input API, not a provider invoice. `ms` is cumulative wall time across render calls, not a percentile or CPU time. Failed publication and job retries are still tracked by Jobs. Do not log originals or credentials to investigate selection.

Existing posters are not invalidated. To verify an upgrade, use **new synthetic files**: a GIF with transparent or black opening, an animated WebP and an indexed movie with later visible content. Confirm the job was claimed by `builtin` before judging its strategy. Do not change routing on a live user's account for testing. External workers are trusted to choose their own posters; the server only enforces the normal result and security contract.

For a worker-only rollout on an existing profile-1 installation, record the running image ID (`docker inspect -f '{{.Image}}' "$(docker compose ps -q media-worker)"`), tag it locally, and build `docker compose build media-worker`. Confirm there are no in-progress built-in leases before replacing it with `docker compose up -d --no-build --no-deps media-worker`. Verify heartbeat, service health, new posters and cache hits. On regression, retag the saved image to the worker's Compose image name, then recreate just `media-worker` with `--no-build --no-deps --force-recreate`. Do not clear durable outputs, reset jobs, rotate tokens or restore an old database. Follow the standard release procedure instead if changing other services at the same time.

## Compression service

`compression-worker` uses the same image build and token helper but **not** the thumbnail token or output volume. The backend creates the credential on `compression_secrets`; only this worker receives a read-only mount. Preserve both secrets volumes across upgrades. Default: images only, one slot, no automatic uploads. Set `COMPRESSION_VIDEO_ENABLED=true` and recreate the compressor to opt into local video. Its 2 GiB scratch must fit both files: for large video prefer a separately provisioned external worker. Never raise CPU or scratch limits without sizing the memory cgroup. Do not log request arguments, authentication headers, preview tokens or provider upload URLs.

See [compression operations and release boundaries](../../docs/file-compression-worker.md#implementation-notes-and-rollout-boundaries) and [external setup](../../9drive/README.md#file-compression-workers). Do not grant compression credentials to an untrusted thumbnail worker. Pausing a worker invalidates its leases, not owner review decisions.
