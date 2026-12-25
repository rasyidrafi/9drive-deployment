# Compression workers

Compression replaces an original, unlike thumbnails or renditions. Back up first. Automatic processing is opt-in and review is the default. Replacement changes existing links and cannot be undone by rolling back images. Use trusted workers only. [External setup](../../9drive/README.md#file-compression-workers).

- **S3:** Require conditional reads, multipart completion and deletion. Keep buckets private. Staged outputs consume quota. Investigate changed ETags and blocked cleanup entries; never force-delete a referenced object. Logical savings exclude provider history.
- **Google Drive:** Leave `COMPRESSION_DRIVE_CONDITIONAL_WRITES` off until stale ETag rejection for PATCH and DELETE is independently verified on a disposable account.
- **Limits:** Images up to 64 MiB, 30 MP cumulative and 120 frames; restricted HEIF support. Video targets fast-start H.264 MP4 with compatible AAC, up to 2 GiB and 20,000 frames. Unsupported inputs and failed validation do not authorize deletion.
- **Review:** Session-bound grants expire after 15 minutes, pending reviews after seven days. Never log query strings. Pausing a worker invalidates leases, not owner decisions.

## Worker HTTP contract

Base `/compression-worker/v1` (`/api/compression-worker/v1` through the frontend). Bearer token on all requests, plus `X-Compression-Lease` on every job request. Never put worker credentials in URLs. The reference process sends a heartbeat every 15 seconds, renews while working, and advertises capacity one. 45 seconds freshness, 120 seconds per lease. Do not continue after lease loss.

1. `POST /heartbeat` with `{tasks:["image.compress"],capacity:1}` or authorized video/both. `POST /claim` returns `{job:null}` or `{job:{id,task,mimeType,sizeBytes,leaseToken}}`. Lengths and offsets are decimal strings in JSON.
2. `GET /jobs/:id/input` streams the original. `POST /jobs/:id/renew` keeps the lease. `POST /jobs/:id/skip` accepts `{reason:"unsupported"}` or `{reason:"insufficient"}`. `POST /jobs/:id/fail` reports an attempt failure without provider errors or paths.
3. `POST /jobs/:id/output` with `{sizeBytes,mimeType,sha256}` (lowercase hex SHA-256) returns `{offset,chunkSize}`. Repeat with exactly the same declaration after an interrupted response. `PUT /jobs/:id/output` carries at most 16 MiB of bytes, `Content-Range: bytes start-end/total`, inclusive, starting at the last acknowledged offset. Only the final request can be smaller. Never advance based on sent bytes alone.
4. `POST /jobs/:id/complete` validates the provider object and stages review or automatic publication. Workers cannot approve, delete originals or change policy.

## Release

Drain leases, stop writers and back up MySQL. Migrate the backend before starting workers. Check unauthorized requests return 401, heartbeats, job counts and policy before enabling. Test with `9drive/e2e/run.sh` on disposable data.

For rollback, stop the compressor and record pending reviews and cleanup entries. Restore compatible images together, retaining volumes and additive columns. Do not restore an older database over newer provider publications.
