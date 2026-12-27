# Compression workers

Compression replaces an original, unlike thumbnails or renditions. Back up first. Automatic processing is opt-in and review is the default. Replacement changes existing links and cannot be undone by rolling back images. Use trusted workers only. [External setup](../../9drive/README.md#file-compression-workers).

- **S3:** Require conditional reads, multipart completion and deletion. Keep buckets private. Staged outputs consume quota. Investigate changed ETags and blocked cleanup entries; never force-delete a referenced object. Logical savings exclude provider history.
- **Google Drive:** Leave `COMPRESSION_DRIVE_CONDITIONAL_WRITES` off until stale ETag rejection for PATCH and DELETE is independently verified on a disposable account.
- **Limits:** Images up to 64 MiB, 64 MP cumulative and 120 frames. Videos up to 2 GiB and three hours, scaled to fit landscape or portrait 4K. Codec support, resource limits and validation can still prevent conversion.
- **Built-in video worker:** Compose enables `VIDEO_ENCODER=libsvtav1` for SVT-AV1 preset 7, CRF 37 and two logical processors. Standalone workers may also select `libaom-av1` or `av1_nvenc`. No encoder retries.
- **Reference worker (one encode):** Choose AVIF for opaque still images, WebP for transparency or animation, or AV1 with optional Opus audio in WebM for video. Preserve rates up to 30 fps and cap higher rates at 30 fps. The validator compares decoded pixels, video frames and audio samples without re-encoding. Skip results saving less than 5%; never try another format.
- **Best-effort conversion:** Automatic uploads must exceed the configured threshold; manual requests bypass it and can reopen skipped versions. Inputs include fragmented MP4, WebM, Matroska, AVI, TIFF and other locally decodable media. Normalized copies require review before replacement because extra tracks or metadata may be omitted.
- **Resources:** Decoded work is bounded by the pixel equivalent of three hours of 4K60, with separate timeline, report and runtime limits. Allow scratch space for both files and overhead per concurrent job; the default 2 GiB tmpfs may not fit larger jobs. Unsupported inputs and failed validation do not authorize deletion.
- **Review:** Session-bound grants expire after 15 minutes, pending reviews after seven days. Never log query strings. Pausing a worker invalidates leases, not owner decisions.

## Worker HTTP contract

Both built-in and external workers use the same job and output contract. The default is **prefer external** with built-in fallback. Set image and video routing separately in compression worker settings. An *only* or *specific worker* route waits when no eligible worker matches; it does not fall back. A claim does not prescribe encoder software, presets, threads or quality settings.

Output validation is independent of worker identity. Normalized results support `image/avif` (still), `image/webp` (still or animation) and `video/webm` (AV1, optional Opus). Existing strict WebP and H.264 MP4 workers use the original completion contract. Output types, savings, decoded similarity, timing, leases and publication rules are enforced by the server.

Base `/worker/v2/compression` (prefix `/api` through the frontend). Bearer token on all requests, plus `X-Worker-Lease` containing the claimed `leaseToken` on every job request. Never put worker credentials in URLs. The reference process sends a heartbeat every 15 seconds and renews while working. Set `COMPRESSION_CONCURRENCY` to 1–4 (default 1) to advertise and run independent slots. Heartbeats are fresh for 45 seconds; leases last 120 seconds. Do not continue after lease loss.

1. `POST /heartbeat` with `{"protocolVersion":2,"capabilities":{"tasks":["image.compress"],"concurrency":1}}` or authorized video/both. `POST /claim` returns `{job:null}` or `{job:{id,task,mimeType,sizeBytes,leaseToken}}`. Lengths and offsets are decimal strings in JSON.
2. `GET /jobs/:id/input` streams the original. `POST /jobs/:id/renew` keeps the lease. `POST /jobs/:id/skip` accepts `{reason:"unsupported"}` or `{reason:"insufficient"}`. An unsupported result may include an allowlisted `detail` code from `9drive/backend/src/modules/compression/skip.ts`; older workers omit it. Never send raw media metadata or diagnostics. `POST /jobs/:id/fail` reports an attempt failure without provider errors or paths.
3. `POST /jobs/:id/output` with `{sizeBytes,mimeType,sha256}` (lowercase hex SHA-256) returns `{offset,chunkSize}`. Repeat with exactly the same declaration after an interrupted response. `PUT /jobs/:id/output` carries at most 16 MiB of bytes, `Content-Range: bytes start-end/total`, inclusive, starting at the last acknowledged offset. Only the final request can be smaller. Never advance based on sent bytes alone.
4. `POST /jobs/:id/complete` acknowledges durable handoff, **not approval**. Send `{normalized:true}` for a best-effort conversion; these outputs always go to review. The trusted backend loop claims parked outputs independently, validates them and stages review or automatic publication. Workers cannot approve, delete originals or change policy.

Renewals may include `progressPercent` (integer 0–100) and `etaSeconds` (integer 1–604800). Omit unknown measurements; the UI does not use time spent queued as encoding time.

## Release

Drain leases and pending validations, stop writers and back up MySQL. Migrate the backend before starting workers. Do not mix old synchronous validators with the new queue on one database. Check unauthorized requests return 401, heartbeats, job counts and policy before enabling. Test with `9drive/e2e/run.sh` on disposable data.

For rollback, stop the compressor and record pending reviews and cleanup entries. Restore compatible images together, retaining volumes and additive columns. Do not restore an older database over newer provider publications.
