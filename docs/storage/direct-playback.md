# Direct S3 playback

Only already-authorized private videos may use presigned GETs. Never provide them to shares. The proxy remains the fallback. Set these in the backend environment, not just the Compose `.env` file:

| Variable | Default | Meaning |
| --- | --- | --- |
| `S3_DIRECT_PLAYBACK_ENABLED` | `true` | Enabled by default for registered HTTPS endpoints. Set `false` to force the proxy. |
| `S3_DIRECT_PLAYBACK_ENDPOINT_ALLOWLIST` | empty | Optional restriction. When empty, trust only the current owner’s registered HTTPS endpoint and bucket host. Otherwise use comma-separated, explicit HTTPS origins trusted for signed playback URLs, for example `https://s3.us-east-1.amazonaws.com,https://s3.example.com`. Wildcards, paths, query strings, fragments and URL credentials are rejected. If any non-empty entry is malformed or not HTTPS, direct playback is disabled. |
| `S3_DIRECT_PLAYBACK_TTL_SECONDS` | `300` | Signed URL lifetime in seconds. Must be a positive integer. Values above the hard cap of `900` seconds (15 minutes) are clamped to `900`. Malformed or non-positive values disable direct playback. |

Allow only trusted public provider origins. Both the configured endpoint and the signed URL must match; virtual-hosted buckets can prepend their own name to the trusted host. Exclude private endpoints and incompatible providers.

## Rollout and verification

1. Automatic playback prefers direct S3; on playback error the player falls back to available HLS or the authenticated original. Explicit bandwidth preferences are respected.
2. Verify CORS on the bucket/provider permits `GET`/`HEAD` with `Range`, and that range requests return `206`/`Content-Range` with the expected video `Content-Type`. A provider that ignores `Range` or returns an incompatible MIME type must remain on the proxy path.
3. Confirm a short expiry and that seeking after expiry requests a fresh URL without silently renewing revoked access. Revoking access stops new URLs immediately; existing signed URLs are bounded by the configured short TTL.
4. To roll back, set `S3_DIRECT_PLAYBACK_ENABLED` to `false` and restart/redeploy the backend. Clients receive `undefined` and continue through the proxy stream; originals and derivatives are unaffected.

Backend tests:

```bash
cd 9drive/backend
../scripts/safe-check.sh bun run test -- tests/direct-playback.test.ts
```
