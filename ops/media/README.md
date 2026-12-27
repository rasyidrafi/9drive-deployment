# Thumbnail operations

Compose starts `media-worker` for image and video thumbnails without AI or Redis. It runs as UID 10001 with a read-only root, bounded scratch and no published ports. Keep database credentials, provider access and the output volume on the backend.

- `media_outputs` holds durable WebPs referenced by MySQL. Preserve it on rollback. Never run `docker compose down -v` on live data.
- `media_secrets` contains the generated built-in credential. Only the backend writes it. Never print it or add it to `.env`.
- `processing-worker` uses a separate `processing_secrets` volume and credential, mounted read-only by the worker. Its tasks include AI/people tasks only when AI is enabled. It has no database or provider credentials. See the [v2 protocol](../../9drive/contracts/worker/v2/PROTOCOL.md).
- Manage jobs, routing, grants and backfill in **Settings → Administration** or `/system/media`. [External tokens](../../docs/workers/thumbnail-protocol.md) are owner-scoped and rotate separately. Compression uses a [different credential and protocol](../../docs/workers/compression.md).

## Rotate the built-in token

Stop both services, delete only the token and restart together:

```sh
docker compose stop media-worker backend
docker compose run --rm --no-deps --entrypoint sh backend -ec \
  'rm -f /var/lib/9drive/media-secrets/token'
docker compose up -d backend media-worker frontend
```

## Delivery and rollback

- Set `THUMBNAIL_REVALIDATION=false` and recreate the backend to restore `private, no-store`. Unversioned requests always use no-store.
- Set `VITE_THUMBNAIL_REUSE=false` and rebuild the frontend to disable resident client reuse. Concurrent consumers still share in-flight requests.
- Keep private thumbnails out of proxy, CDN and service-worker caches. On stale or unsafe reuse disable the affected layer and clear browser state, not server outputs.
- Run `bash ops/media/check.sh` to verify Compose, worker isolation and cache wiring. Check `docker compose logs --tail=100 media-worker` privately. Never publish rendered Compose configuration.

## Posters

The worker image includes `9drive-video`, a C helper built against Alpine's libavformat, libavcodec, libavutil and libswscale. The helper gets only source length and bounded byte ranges over pipes. It never gets the worker token, provider credentials or a source URL. Image sequences use bounded compositing or restricted FFmpeg/ffprobe pipes. No AI service, extra port, volume, flag or schema migration is needed.

The worker periodically reports `media.render` aggregate counts when it has work. `sampled` means multiple candidates were available. `single` includes normal stills and degraded single-candidate results. `requests` and `bytes` are attempts made to the input API, not a provider invoice. `ms` is cumulative wall time across render calls, not a percentile or CPU time. Failed publication and job retries are still tracked by Jobs. Do not log originals or credentials to investigate selection.

Existing posters are not invalidated. To verify an upgrade, use **new synthetic files**: a GIF with transparent or black opening, an animated WebP and an indexed movie with later visible content. Confirm the job was claimed by `builtin` before judging its strategy. Do not change routing on a live user's account for testing. External workers are trusted to choose their own posters; the server only enforces the normal result and security contract.

For a worker-only rollout on a compatible v2 installation, record the running image ID (`docker inspect -f '{{.Image}}' "$(docker compose ps -q media-worker)"`), tag it locally, and build `docker compose build media-worker`. Confirm there are no in-progress built-in leases before replacing it with `docker compose up -d --no-build --no-deps media-worker`. Verify heartbeat, service health, new posters and cache hits. On regression, retag the saved image to the worker's Compose image name, then recreate just `media-worker` with `--no-build --no-deps --force-recreate`. Do not clear durable outputs, reset jobs or rotate tokens. Follow the coordinated release procedure for protocol or schema changes.
