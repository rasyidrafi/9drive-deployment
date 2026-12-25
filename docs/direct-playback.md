# Direct S3 playback (opt-in)

Direct playback lets the backend return a short-lived presigned S3 `GET` URL for an already-authorized **private** video, so the browser can fetch compatible S3 bytes and range requests from the provider instead of relaying every byte through the backend. It is disabled by default and falls back to the authenticated proxy stream on any doubt.

## Environment

The backend reads these variables at request time:

| Variable | Default | Meaning |
| --- | --- | --- |
| `S3_DIRECT_PLAYBACK_ENABLED` | `false` | Set to exactly `true` (case-insensitive) to enable. Any other value, including unset, keeps direct playback off. |
| `S3_DIRECT_PLAYBACK_ENDPOINT_ALLOWLIST` | empty | Comma-separated, explicit HTTPS origins trusted for signed playback URLs, for example `https://s3.us-east-1.amazonaws.com,https://s3.example.com`. Wildcards, paths, query strings, fragments and URL credentials are rejected. If any non-empty entry is malformed or not HTTPS, direct playback is disabled. |
| `S3_DIRECT_PLAYBACK_TTL_SECONDS` | `300` | Signed URL lifetime in seconds. Must be a positive integer. Values above the hard cap of `900` seconds (15 minutes) are clamped to `900`. Malformed or non-positive values disable direct playback. |

Example backend environment:

```dotenv
S3_DIRECT_PLAYBACK_ENABLED=true
S3_DIRECT_PLAYBACK_ENDPOINT_ALLOWLIST=https://s3.us-east-1.amazonaws.com
S3_DIRECT_PLAYBACK_TTL_SECONDS=300
```

With Docker Compose, add these variables to the `backend` service environment (and the deployment's `.env` file) before restarting it. No database migration, worker, or new credential is required; the backend reuses the existing active S3 storage configuration and encrypted credentials.

### Endpoint allowlist notes

- Entries are exact origins (`https://host[:port]`). The configured S3 endpoint, when present, must match an allowlisted origin before signing.
- Both path-style (`https://s3.example.com/bucket/key`) and virtual-hosted-style (`https://bucket.s3.example.com/key`) URLs are accepted when the host matches an allowlisted origin exactly or has the file's bucket prepended to an allowlisted hostname. The final signed URL must also be HTTPS, have no embedded username/password, and pass the same check.
- For AWS S3 without a custom endpoint, list the regional S3 origin actually used by the SDK, such as `https://s3.us-east-1.amazonaws.com`, or the exact bucket host if desired. For a custom S3-compatible provider, list its HTTPS origin, for example `https://minio.example.com:9000`.
- Keep Filen, private/internal endpoints, non-HTTPS endpoints, and providers that are not confirmed compatible out of the allowlist; they stay on the authenticated proxy path.

## Call behavior and safety

`backend/src/modules/renditions/direct.ts` exports:

```ts
export async function directPlaybackUrl(file: File): Promise<string | undefined>
```

The caller must authorize ownership/access for the current user and call this only for private video playback (not public shares or unauthenticated previews). A signed URL remains usable until expiry and cannot be revoked, so do not hand it to public or shared delivery paths.

The function returns `undefined` and never throws for:

- disabled or invalid configuration, malformed/non-HTTPS allowlist or expiry;
- non-S3 files, non-video MIME types, inactive/deleted files or incomplete file records;
- missing/inactive S3 storage configuration, missing credentials or signing errors;
- a configured endpoint or generated URL outside the explicit HTTPS allowlist.

The caller must keep the existing authorized proxy stream as the fallback whenever the result is `undefined` or after the short expiry (re-authorize and request a fresh playback URL for seek/renewal). Signed URLs, credentials, and provider errors are never logged by this path.

## Rollout and verification

1. Leave `S3_DIRECT_PLAYBACK_ENABLED` unset until the target provider and browser origin are ready.
2. Verify CORS on the bucket/provider permits `GET`/`HEAD` with `Range`, and that range requests return `206`/`Content-Range` with the expected video `Content-Type`. A provider that ignores `Range` or returns an incompatible MIME type must remain on the proxy path.
3. Confirm a short expiry and that seeking after expiry requests a fresh URL without silently renewing revoked access. Revoking access stops new URLs immediately; existing signed URLs are bounded by the configured short TTL.
4. To roll back, unset `S3_DIRECT_PLAYBACK_ENABLED` or set it to `false` and restart/redeploy the backend. Clients receive `undefined` and continue through the proxy stream; originals and derivatives are unaffected.

Backend tests:

```bash
cd 9drive/backend
node --import tsx --test tests/direct-playback.test.ts
```
