# Thumbnail worker protocol v2

Use `/api/worker/v2/media` through HTTPS. Enroll a trusted owner-scoped thumbnail worker for `image.thumbnail` and/or `video.thumbnail`. Store its one-time credential privately on that host. The worker can read original content for the leased job.

## Authentication

Send one `Authorization: Bearer <credential>` header on every request to the API. Send one `X-Worker-Lease` header for each `/jobs/:id/*` request. Use `application/json` for request bodies. Never send these credentials to storage or include them in a URL or log. A revoked or expired lease stops work.

## Worker identity and job payload

`POST /claim` returns either `{"job": null}` or a single lease-scoped job:

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | string | Canonical lowercase UUID of the media job. Echo it in the job path. |
| `task` | string | `image.thumbnail` or `video.thumbnail`. |
| `leaseToken` | string | Opaque lease secret for this claim. Send it only in `X-Worker-Lease`. |
| `leaseExpiresAt` | string | ISO-8601 UTC lease deadline. Image leases start at 60 seconds; video leases at 180 seconds. |
| `mimeType` | string | Source media MIME type selected for the job. |
| `sizeBytes` | string | Decimal byte length of the source (may exceed JavaScript's safe integer range; parse as bigint/decimal). |
| `profileVersion` | number | Output profile version. Currently only `1` is valid. |

The payload deliberately excludes file paths, filenames, provider identifiers, signed provider
URLs, owner details and database credentials. Do not expect or attempt to fetch those outside
the lease-scoped input route.

### Output profile 1

Render a static, single-frame WebP thumbnail that fits inside 384×384 pixels without
enlargement, quality 75, metadata stripped (including EXIF/ICC/capture data), and no alpha
animation. Sources are decoded as untrusted data: never execute SVG, follow external URLs or
trust the declared MIME type without validating bytes. Only process raster/image and supported
video media using bounded decoders. Do not use remote decoders or provider credentials; workers
never mount provider credentials.

The trusted worker validates the image before publication. The API verifies the lease, source, receipt and storage metadata.

## Endpoints

All JSON endpoints require authentication. Unknown routes/methods return
`404 NOT_FOUND` with the private response headers. JSON bodies are strict object schemas:
unknown fields, wrong types, extra keys, empty/oversized fields and malformed JSON are rejected
with `400` (`VALIDATION_ERROR` or `INVALID_REQUEST`).

### `POST /heartbeat`

Reports capacity and supported input MIME formats. Send at startup and at least every 15
seconds; the server considers a worker fresh for 45 seconds. A worker with no fresh heartbeat is
ineligible and does not block other workers.

Request body (strict):

```json
{
  "protocolVersion": 2,
  "capabilities": {
    "concurrency": 1,
    "formats": ["image/jpeg", "image/png", "video/mp4"]
  }
}
```

- `concurrency`: integer from `1` through `64`. The scheduler
  clamps effective capacity with the worker's configured concurrency limit.
- `formats`: nonempty array of up to 10 unique, exact, lowercase supported MIME strings. The
  complete supported set is:
  `image/jpeg`, `image/png`, `image/webp`, `image/gif`, `image/avif`, `image/heic`,
  `image/heif`, `video/mp4`, `video/quicktime`, `video/webm`.
  Aliases (`image`, `image.thumbnail`), wildcards (`image/*`, `*/*`), other MIME types,
  uppercase variants, duplicates and an empty array are rejected with `400`.

Response: `204 No Content` with an empty body. Rejected heartbeats apply no update.

### `POST /claim`

Request body: empty JSON object (`{}`). An absent body is treated as `{}`; any field is
rejected with `400`.

Response `200`:

```json
{
  "job": {
    "id": "<job-uuid>",
    "task": "image.thumbnail",
    "leaseToken": "<opaque-lease>",
    "leaseExpiresAt": "2026-01-01T00:00:00.000Z",
    "mimeType": "image/png",
    "sizeBytes": "12345",
    "profileVersion": 1
  }
}
```

No claimable job returns `{"job": null}`. Polling about every 2 seconds while idle is expected;
back off on errors instead of tight-looping. Claiming never preempts another live lease. The
scheduler may return `null` while a preferred worker is online, while the worker is cooled down
after failures, or while its capacity is saturated. Expired leases are recovered by the
scheduler, never reissued with the old lease.

### `POST /jobs/:id/renew`

Path `id` must be a canonical lowercase UUID. Requires `X-Worker-Lease`. Request body: `{}` (or
no body).

Response `200`:

```json
{ "expiresAt": "2026-01-01T00:00:00.000Z" }
```

Renew before the deadline (for example, at the midpoint of the remaining lease or at least
every 15 seconds, whichever is sooner) while work is in flight. Renewal extends the lease using
the same lease secret. A `409 LEASE_STALE` means the lease is expired, revoked, reassigned,
belongs to a different worker, or the job/source/worker grant is no longer valid. On a stale
lease, abort reads/decoding and discard output; do not upload a result or report failure with
that lease. The worker may claim fresh work later.

### `GET /jobs/:id/input`

Request one optional byte range. The response carries `X-9Drive-Input: s3` and JSON with a short-lived signed URL. Fetch directly from storage with the same range and `Accept-Encoding: identity`. Send `If-Match` for an `etag` ticket. A verified source whose provider now reports an empty ETag can instead carry `lastModified` and `sha256`. Send `If-Unmodified-Since` with that date and compare the digest on a whole-object read. Check the exact content range, total length, encoding and received byte count. A provider returning HTTP 200 for a range still needs a matching Content-Range.

For a repaired or partially recovered file the input ticket points to the verified recovery. The worker must use this ticket for every read. A changed recovery invalidates the previous thumbnail.

### `POST /jobs/:id/result`

1. Send `{"action":"sign","bytes":123,"digest":"<lowercase SHA-256 hex>"}`. Maximum output size is 2 MiB. The server returns `url` and `headers` for one conditional PUT.
2. Send the static WebP to that HTTPS S3 URL using exactly those headers. Keep redirects disabled. Return the same metadata to the result route with `action` set to `ack`.
3. HTTP 204 means publication completed. HTTP 202 returns a signed `url` and `etag` for worker verification. GET the stored object with `If-Match`, require that ETag and verify its length and digest. Acknowledge again with the matching `verifiedEtag`. Stop on failure or stale identity.
4. Authorized clients can receive a private S3 redirect or, when the default-off replica is enabled and valid, a verified local WebP. The API does not decode or render the thumbnail.

### Browser delivery and optional replicas

The browser authorizes current thumbnail revisions before reusing cached bytes or requesting delivery. A valid private local replica can be served after a fresh authorization and revision check. Otherwise the API issues a short-lived S3 grant or uses the existing individual fallback. A pending gallery thumbnail can return HTTP 202 with `Retry-After`. Public shares remain separately authorized and do not use the private replica path.

Replication is separate from generation and is off by default. A permitted external worker uses the private authenticated ingress and its existing worker credential to copy only an exact, verified finished WebP from a signed, pinned S3 GET. It checks the length and SHA-256 before submitting the bytes. It never sends its bearer to storage, reads originals for a copy, renders on the API host or turns the ingress into a general media proxy. The API validates the receipt and WebP constraints and rechecks current access. The [replica design](../../9drive/docs/storage/thumbnail-replicas.md) describes the limits and configuration.

### `POST /jobs/:id/fail`

Reports that the leased job could not be rendered. Requires `X-Worker-Lease` and strict JSON
body `{"code":"<CODE>"}`. `code` must match `^[A-Z][A-Z0-9_]{0,47}$` (uppercase ASCII letters,
digits and underscores, 1–48 characters). `400 VALIDATION_ERROR` is returned for missing,
lowercase, overlong or extra fields; no failure state is changed.

Use a stable failure code.

`INVALID_JOB`, `UNSUPPORTED_PROFILE`, `UNSUPPORTED_MEDIA`, `INPUT_TOO_LARGE`,
`INPUT_UNAVAILABLE`, `RENDER_FAILED`, `OUTPUT_TOO_LARGE`, `RESULT_FAILED`, `LEASE_LOST`.

Use static codes only; never put filenames, paths, URLs, source bytes, exception text, tokens or
leases in the code. `LEASE_LOST` should not normally be sent: a lost lease is already rejected,
so abort work and let the scheduler recover the job. The scheduler owns retry/attempt limits
(up to 3 attempts), bounded exponential backoff and per-worker cooldown; a successful `204`
means only that the failure report was accepted, not that the job is permanently failed. A
worker must not retry with the same lease; it claims a new lease later if the scheduler retries
the job.
