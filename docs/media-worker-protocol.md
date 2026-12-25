# Media Worker Protocol v1

This document describes the media-only worker plane for 9Drive thumbnail generation. It is
separate from the AI worker protocol (`/worker/v1`), AI task grants, taxonomy, consent and
vector processing. A media worker credential never authorizes AI work, and an AI worker grant
never authorizes media work.

Media processing is part of core. Compose automatically provisions a private deployment
credential for the built-in worker. Without a valid deployment secret worker authentication
fails closed; requests never invoke a second renderer. Never commit a real token, credential, lease or
other secret to a repository, log, screenshot or status response.

## Endpoint and transport

- Base path: `/api/media-worker/v1` via the web proxy or `/media-worker/v1` on the API directly (the built-in worker uses
  `MEDIA_API_URL=http://backend:4000/media-worker/v1` on the private Compose network).
- Production/public traffic must use HTTPS. Never follow redirects with a bearer credential;
  treat a redirect as an error.
- Requests use `Authorization: Bearer <credential>` and, for every job request,
  `X-Media-Lease: <lease>`. Credentials and leases belong only in headers. Never put a token or
  lease in a URL, query string, fragment, JSON body or log.
- JSON requests use `Content-Type: application/json`. Result uploads use raw `image/webp`
  bytes with `Content-Type: image/webp`. Do not use `Content-Encoding` (an absent header or
  `identity` is accepted for result uploads).
- All worker router responses set `Cache-Control: private, no-store`,
  `X-Content-Type-Options: nosniff` and `Vary: Authorization, X-Media-Lease`; streamed input
  responses use `Cache-Control: no-store` and retain the same nosniff/Vary headers. Errors use JSON
  `{ "code": "...", "message": "..." }`; branch on the HTTP status and stable `code`, not on
  `message`. A connection may be closed early for oversized uploads or after streaming starts.

## Credentials, enrollment, rotation and revocation

### Built-in deployment worker

The built-in worker authenticates with the deployment-configured `MEDIA_WORKER_TOKEN`
(random high-entropy secret supplied through the deployment secret store, never checked into
source control). Its identity is `builtin` and it is global (the deployment operator's worker
for all owners). Do not give this credential to external workers or expose it to user-facing
tools.

Rotate it by updating `MEDIA_WORKER_TOKEN` together on the backend and the built-in worker and
restarting both; the previous value is rejected immediately afterwards. Treat it as a
deployment secret with rotation on suspected exposure.

### External owner-scoped workers

An owner-admin creates an external worker through the admin media settings/API with a name,
explicit task grants (`image.thumbnail` and/or `video.thumbnail`) and a concurrency limit.
Creation returns the credential **once**. Store it in a secret manager or deployment secret; the
server stores only its SHA-256 hash. The worker is bound to that owner and only receives that
owner's jobs for its granted tasks. Creation requires explicit approval because the worker
receives source media bytes for those tasks.

A media worker credential must refer to an `active` external worker with a null `managedKey`,
media-only grants and an active owner-admin. There are no AI grants or implicit model/task
inheritance. To stop or decommission a worker:

- **Paused** or **revoked** workers are rejected at authentication and rechecked before input,
  renewal and publication. In-flight work stops on the next check.
- **Revoke immediately** if a credential may have leaked, then create a replacement worker and
  deploy its new credential. Pausing is for temporary maintenance; revoked workers should be
  replaced rather than reused.
- Rotate external credentials on a regular schedule (and after any suspected exposure) by
  creating a replacement, switching the worker deployment to the new credential, verifying
  heartbeats/claims, then revoking the old worker. There is no endpoint that re-displays an
  existing credential.

There is no automatic credential expiry on the media worker plane; treat external credentials
as long-lived secrets and rotate/revoke them operationally. Keep credentials out of logs,
process listings, crash reports and error messages.

## Required headers

| Header | Applies to | Rules |
| --- | --- | --- |
| `Authorization` | Every request | Exactly one header: `Bearer <credential>`. One ASCII space after `Bearer` (scheme is case-insensitive). Credential is 1–512 printable ASCII characters with no whitespace. Missing, malformed, duplicated, oversized, revoked or ineligible credentials return `401 MEDIA_AUTH_INVALID` with `WWW-Authenticate: Bearer`. |
| `X-Media-Lease` | Every `/jobs/:id/*` request | Exactly one header containing the lease returned by `/claim`. 1–512 printable ASCII characters with no whitespace. Never in a URL, query string, body or log. Missing, malformed, duplicated, expired, mismatched or revoked leases return `409 LEASE_STALE` (or `409 MEDIA_LEASE_STALE` during publication). |
| `Content-Type` | JSON endpoints | `application/json`. |
| `Content-Type` | `PUT /jobs/:id/result` | Exactly `image/webp` (no parameters). Any other type returns `415 MEDIA_UNSUPPORTED`. |
| `Range` | `GET /jobs/:id/input` | Optional single byte range: `bytes=start-end`, `bytes=start-` or `bytes=-suffix`. No multi-ranges or other units. Header length is bounded (128 characters). Recommended `Accept-Encoding: identity`. |
| `Content-Encoding` | `PUT /jobs/:id/result` | Must be absent (or `identity`). Compressed bodies return `415 MEDIA_UNSUPPORTED`. |

Authorization and lease headers are checked for duplicate occurrences, not just comma-joined
values. A missing or malformed lease is never treated as "no lease"; all job routes require it.

## Worker identity and job payload

`POST /claim` returns either `{"job": null}` or a single lease-scoped job:

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | string | Canonical lowercase UUID of the media job. Echo it in the job path. |
| `task` | string | `image.thumbnail` or `video.thumbnail`. |
| `lease` | string | Opaque lease secret for this claim. Send it only in `X-Media-Lease`. |
| `expiresAt` | string | ISO-8601 UTC lease deadline. Image leases start at 60 seconds; video leases at 180 seconds. |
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

The backend authoritatively validates the returned WebP container, dimensions, complete decode,
single-frame/static shape, byte size, worker eligibility, source version and live lease before
atomically publishing it. Invalid or stale output is rejected and never stored as a completed
job.

## Endpoints

All JSON endpoints require authentication. Unknown routes/methods return
`404 NOT_FOUND` with the private response headers. JSON bodies are strict object schemas:
unknown fields, wrong types, extra keys, empty/oversized fields and malformed JSON are rejected
with `400` (`VALIDATION_ERROR` or `INVALID_REQUEST`).

### `POST /heartbeat`

Reports capacity and supported input MIME formats. Send at startup and at least every 15
seconds; the server considers a worker fresh for 45 seconds. A worker with no fresh heartbeat is
ineligible and does not block other workers (including the built-in worker).

Request body (strict):

```json
{
  "capacity": 1,
  "formats": ["image/jpeg", "image/png", "video/mp4"]
}
```

- `capacity`: integer from `1` through `64` (the built-in worker reports `1`). The scheduler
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
    "lease": "<opaque-lease>",
    "expiresAt": "2026-01-01T00:00:00.000Z",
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

Path `id` must be a canonical lowercase UUID. Requires `X-Media-Lease`. Request body: `{}` (or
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

Lease-scoped source read with optional single `Range`. Requires `X-Media-Lease`. The backend
checks authentication, worker/owner/grant status, lease, active source and content version
before and during streaming. Provider credentials and URLs never reach the worker.

- No `Range`: `200` with the full source (`Content-Type` set to the source MIME type,
  `Content-Length`, `Accept-Ranges: bytes`).
- Single valid `Range`: `206 Partial Content` with `Content-Type`, `Content-Length` equal to
  the selected range length, `Content-Range: bytes start-end/total` and `Accept-Ranges: bytes`.
- Invalid, multi-part, out-of-bounds or unsatisfiable ranges: `416 MEDIA_INVALID_RANGE` with
  `Content-Range: bytes */<total>` and no source bytes.
- Source changed/replaced during the read: `409 MEDIA_SOURCE_CHANGED`.
- Provider failure/unavailable source: `502 MEDIA_SOURCE_UNAVAILABLE`.
- Too many concurrent source reads: `503 MEDIA_INPUT_BUSY` (back off and retry later).
- Lease/worker invalid or expired: `409 LEASE_STALE` (or `401 MEDIA_AUTH_INVALID` if the
  credential/worker was revoked); treat as lease lost and abort.

Use bounded reads rather than downloading a whole large video. The built-in worker seeks
through lease-scoped 512 KiB windows (at most 10 distinct windows per attempt), and reads
an image at most once, up to 16 MiB. These are internal choices, **not** a sampling contract
for external workers. An approved worker chooses the poster; no timestamps, scores or
additional frames are required. The server validates the lease and the submitted WebP,
not its visual quality. It never re-fetches the original to compare a poster or sends a
completed result to a second worker for ranking. The
server may internally read the complete image for capture-date enrichment while returning only
the requested range; this requires no extra client action.

### `PUT /jobs/:id/result`

Uploads the finished thumbnail as raw binary WebP. Requires `X-Media-Lease` and exactly
`Content-Type: image/webp` with no content encoding (or `identity`).

- Maximum body size: **2,097,152 bytes (2 MiB)**, inclusive. Larger bodies return
  `413 MEDIA_RESULT_TOO_LARGE`; known oversized `Content-Length` and chunked overflow are both
  bounded before publication. The server closes the connection on oversized uploads.
- Missing/other `Content-Type`, parameters, duplicate content type or non-identity
  `Content-Encoding`: `415 MEDIA_UNSUPPORTED`.
- Empty body or bytes that are not a WebP container: `400 MEDIA_INVALID_RESULT` (additional
  full container, dimension, decode, size and source-version validation runs before atomic
  publication).
- Success: `204 No Content` with an empty body. Publication rechecks worker eligibility, lease,
  active source/version and lease expiry under row locks before atomically writing and marking
  the job complete.
- Stale/reassigned/expired lease, or source/job fields changed during rendering:
  `409 LEASE_STALE` or `409 MEDIA_LEASE_STALE`.
- Output volume not configured/available: `503 MEDIA_STORAGE_UNAVAILABLE`.
- Invalid result bytes/size: `400 MEDIA_INVALID_RESULT` / `413 MEDIA_RESULT_TOO_LARGE`.

If a result is rejected with `400`, `413` or `415` while the lease is still live, treat that
render as failed with `RESULT_FAILED`/`OUTPUT_TOO_LARGE` rather than retrying the same output.
If the rejection is `401`/`404`/`409`/`410`, treat the lease as lost: discard output and do not
report failure with the stale lease. Never upload a partial or old-profile result.

### `POST /jobs/:id/fail`

Reports that the leased job could not be rendered. Requires `X-Media-Lease` and strict JSON
body `{"code":"<CODE>"}`. `code` must match `^[A-Z][A-Z0-9_]{0,47}$` (uppercase ASCII letters,
digits and underscores, 1–48 characters). `400 VALIDATION_ERROR` is returned for missing,
lowercase, overlong or extra fields; no failure state is changed.

Recommended stable codes:

`INVALID_JOB`, `UNSUPPORTED_PROFILE`, `UNSUPPORTED_MEDIA`, `INPUT_TOO_LARGE`,
`INPUT_UNAVAILABLE`, `RENDER_FAILED`, `OUTPUT_TOO_LARGE`, `RESULT_FAILED`, `LEASE_LOST`.

Use static codes only; never put filenames, paths, URLs, source bytes, exception text, tokens or
leases in the code. `LEASE_LOST` should not normally be sent: a lost lease is already rejected,
so abort work and let the scheduler recover the job. The scheduler owns retry/attempt limits
(up to 3 attempts), bounded exponential backoff and per-worker cooldown; a successful `204`
means only that the failure report was accepted, not that the job is permanently failed. A
worker must not retry with the same lease; it claims a new lease later if the scheduler retries
the job.

## Status and error summary

| Status | Codes | Meaning / client action |
| --- | --- | --- |
| `200` | — | Claim or renew JSON, or full input body. |
| `204` | — | Heartbeat, result or fail accepted; no response body. |
| `206` | — | Partial input body with exact `Content-Range`. |
| `400` | `VALIDATION_ERROR`, `INVALID_REQUEST`, `MEDIA_INVALID_RESULT` | Invalid request/JSON/body shape or invalid result payload. Fix the client; do not repeat the same malformed request. |
| `401` | `MEDIA_AUTH_INVALID` | Missing/malformed/revoked/paused credential or worker no longer eligible. Response includes `WWW-Authenticate: Bearer`. Stop the worker loop, check credential/status and back off; do not log the credential. |
| `404` | `NOT_FOUND` | Unknown route/method or non-canonical job id. Do not retry. |
| `409` | `LEASE_STALE`, `MEDIA_LEASE_STALE`, `MEDIA_SOURCE_CHANGED` | Lease/worker/source no longer valid. Abort work, discard output, never republish with the old lease. |
| `413` | `MEDIA_RESULT_TOO_LARGE` | Result exceeds 2 MiB. Treat as output failure if the lease is still live; connection may be closed. |
| `415` | `MEDIA_UNSUPPORTED` | Result is not exact raw `image/webp` or uses unsupported content encoding. Fix the worker; do not republish same payload. |
| `416` | `MEDIA_INVALID_RANGE` | Invalid or unsatisfiable single byte range. Correct the range using `sizeBytes`. |
| `500` | `INTERNAL_SERVER_ERROR` | Unexpected server failure. Back off; report a stable failure code if the lease is still live. |
| `502` | `MEDIA_SOURCE_UNAVAILABLE` | Backend could not retrieve the authorized source. Retry/report `INPUT_UNAVAILABLE` with backoff; never fabricate bytes. |
| `503` | `MEDIA_INPUT_BUSY`, `MEDIA_STORAGE_UNAVAILABLE` | Bounded capacity saturation or output storage unavailable. Back off and respect lease expiry; do not spin. |

Malformed or oversized JSON may be rejected by the HTTP body parser as `400 INVALID_REQUEST`
or `413 INVALID_REQUEST`; keep JSON payloads small and within the documented schemas.

## Minimal client flow

```text
loop:
  heartbeat(capacity, exact supported MIME formats) every 15s
  job = POST /claim {}
  if job is null: sleep ~2s; continue
  start lease renewal before expiresAt (image 60s / video 180s)
  read only needed source ranges with GET /jobs/<id>/input + X-Media-Lease
  render profile-1 static WebP (<=384px inside, quality 75, <=2 MiB)
  if lease lost or shutdown: abort reads/decoding, discard output, publish nothing
  else: PUT /jobs/<id>/result raw image/webp with the same lease
  on render failure while lease live: POST /jobs/<id>/fail {"code":"..."}
```

Operational guidance:

- Heartbeat every 15 seconds and keep capacity equal to available render slots. A worker that
  stops heartbeating becomes ineligible after 45 seconds; offline workers must not block the
  built-in worker.
- One job occupies one slot. Do not run concurrent jobs beyond advertised capacity and never
  reuse a lease across jobs, retries or concurrent uploads.
- On shutdown or credential revocation, cancel active decoders/reads, discard partial output
  and stop publishing. Leases not completed are recovered by the scheduler after expiry.
- Treat all source bytes and thumbnails as private user media. Keep only what is needed for the
  active job in memory, do not log payloads or credentials, and do not send media to any third
  party. Only request the job's lease-scoped input and only publish an output for that job.
- The built-in worker and external workers are independent of AI availability. Do not use AI
  endpoints or AI credentials to access media jobs.
