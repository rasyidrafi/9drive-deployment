# Upload deployment guidance

Apply the Prisma migrations (`npm run db:migrate:deploy` from `9drive/backend`) before starting the backend. The upload cancellation worker uses the indexed `cancel_requested_at` field.

This guide covers the request-body limits and timeouts at each proxy layer and bucket-side cleanup for incomplete S3-compatible multipart uploads. Keep it aligned with the deployment's `MAX_UPLOAD_BYTES` setting and S3 prefix.

## Request body ceilings and timeouts

The backend accepts files up to `MAX_UPLOAD_BYTES` (default `5368709120` bytes, or 5 GiB). The multipart form endpoints (`POST /uploads` and `POST /api/v1/uploads`) need additional bytes for multipart boundaries, part headers, and metadata fields. All layers therefore use a request-body ceiling of `MAX_UPLOAD_BYTES + 1 MiB`:

- default `MAX_UPLOAD_BYTES`: `5368709120` bytes (5 GiB)
- default request ceiling: `5369757696` bytes (5121 MiB)
- nginx directive: `client_max_body_size 5121m;`

`5G` in nginx is exactly 5120 MiB, which leaves no room for the multipart envelope and can reject a maximum-size form upload. The frontend and host nginx configurations use `5121m` instead:

- `9drive/frontend/nginx.conf` — the frontend container's `/api/` proxy
- `nginx/9drive.conf` and `nginx/9drive.conf.example` — the host reverse proxy

The backend enforces the same ceiling in `9drive/backend/src/server.ts`. Declared `Content-Length` values are rejected before reading the body; uploads without a declared length (chunked transfer encoding) are counted while streaming, without buffering, and aborted with HTTP 413 and code `UPLOAD_TOO_LARGE` if they exceed the ceiling. This preserves streaming for Busboy multipart uploads and resumable chunk `PUT` requests. The ceiling applies to the whole form request, so if several files are sent in one multipart form request, their combined request body must still fit under the ceiling; use the resumable browser/API flow for larger batches.

Long uploads require streaming and timeouts that allow active transfers to finish:

- keep `proxy_request_buffering off;` and `proxy_buffering off;` in every upload proxy; do not add a buffering reverse proxy, WAF, or middleware in front of these routes
- proxy connect timeout is bounded at `60s`
- proxy read/send, client-body, and response-send inactivity timeouts are bounded at `3600s` (1 hour)
- the backend HTTP server uses a 1-hour total request timeout and idle socket timeout, with bounded 66-second header and 65-second keep-alive timeouts

If `MAX_UPLOAD_BYTES` is overridden, update every nginx `client_max_body_size` to at least `MAX_UPLOAD_BYTES + 1 MiB` (in bytes or MiB) and reload/restart the frontend proxy, host proxy, and backend. Leaving an upstream proxy lower than the backend ceiling causes nginx to reject valid maximum-size uploads with its own HTML 413 before the backend can process them. Keep the ceilings identical rather than only raising one layer.

## S3 incomplete multipart lifecycle

S3-compatible uploads over 16 MiB use multipart uploads. The backend's expiry sweep runs every 15 minutes, tries to abort up to 25 sessions that have been inactive for 48 hours, and retries failed cleanup on later sweeps. Browser checkpoints expire after 24 hours. This clears normal abandoned sessions, but a multipart upload can still remain at the provider when:

- the backend crashes or loses its database between creating the provider multipart upload and recording its upload ID (the backend attempts a scoped lookup and abort, but that cleanup is best-effort)
- the expiry sweep cannot reach the bucket, credentials are rotated/revoked, or the database is unavailable longer than expected
- an operator cancels or deletes data while a provider abort fails

Incomplete multipart uploads store parts and can incur provider storage charges until aborted. Configure an `AbortIncompleteMultipartUpload` lifecycle rule on every bucket used for 9Drive as a safety net, in addition to keeping the application sweep and bucket credentials working.

### Rule shape

Scope the rule to the bucket prefix used by 9Drive (default `9drive/`; use the configured S3 prefix if it differs). Set `DaysAfterInitiation` longer than the backend's 48-hour inactivity expiry and longer than any single active multipart upload you expect to allow. AWS counts days from upload initiation, not from the most recent part, so a very slow active upload can be aborted if the threshold is too short. Seven days is a reasonable starting point for typical deployments; increase it if slow connections must support multi-day uploads.

Do not add an object `Expiration` action unless you intend lifecycle to delete completed files: object expiration applies to finished objects as well as incomplete uploads. An `AbortIncompleteMultipartUpload`-only rule leaves completed objects alone.

Example AWS S3 lifecycle rule:

```json
{
  "Rules": [
    {
      "ID": "9drive-abort-incomplete-multipart",
      "Filter": { "Prefix": "9drive/" },
      "Status": "Enabled",
      "AbortIncompleteMultipartUpload": { "DaysAfterInitiation": 7 }
    }
  ]
}
```

Apply it with the provider's normal deployment tooling, for example:

```bash
aws s3api put-bucket-lifecycle-configuration \
  --bucket YOUR_BUCKET \
  --lifecycle-configuration file://9drive-lifecycle.json
```

`put-bucket-lifecycle-configuration` replaces the bucket's whole lifecycle configuration. First inspect the existing configuration with `aws s3api get-bucket-lifecycle-configuration --bucket YOUR_BUCKET` and merge this rule into any existing rules instead of overwriting unrelated lifecycle policies. For S3-compatible providers, check the provider's lifecycle API/console for support for aborting incomplete multipart uploads and for its prefix and day granularity; if the provider does not support the rule, rely on the backend sweep and periodic operator checks.

### Verification and operational notes

- Read-only checks: `aws s3api get-bucket-lifecycle-configuration --bucket YOUR_BUCKET` should show the rule and prefix; `aws s3api list-multipart-uploads --bucket YOUR_BUCKET --prefix 9drive/` lists any unfinished uploads still present.
- Keep bucket access and credentials valid until app cleanup has completed. The expiry sweep needs the bucket to abort sessions and release their database reservations; the lifecycle rule cannot release application quota holds or reconcile the database.
- Provider lifecycle cleanup may be asynchronous and is not a substitute for the backend sweep. If a lifecycle rule aborts a session before the app sweep runs, the next sweep handles the missing provider upload (`NoSuchUpload`) and removes the expired session.
- Watch the backend logs for `multipart_expiry_failed` and `multipart_expiry_unavailable`. Do not log bucket secrets, credentials, or upload URLs while investigating.
- No live bucket, credential, or deployment changes are made by this repository's tests or checks.
