# Preview delivery

The API checks the session or share, expiry and source version for every request, including playlists and segments. Never log capability URLs. Public shares must not expose Google file IDs or presigned originals.

- `POST /files/:id/preview-token` returns a private `path`, `version` and optional `driveUrl` or [direct S3 URL](../storage/direct-playback.md).
- `GET /files/:id/medium?v=<thumbnailVersion>` returns WebP, `202` while pending or `404` for original fallback. Private and shared previews use `/media.json` and relative artifacts.
- [Rendition workers](renditions.md) produce images, remuxes and HLS without altering originals. Fast-start MP4s may need only a 2 MiB probe; conversion and optional storyboards can require the full source.

## Optional edge cache

Deploy [edge.mjs](../../ops/media/edge.mjs) on both `/api/files/preview/*` and `/api/public/files/*` on the same origin. Keep synthetic `/api/files/preview/_edge/*` keys private. Disable URL logging and competing cache rules. Each lookup requires an uncached authorized origin HEAD. Only versioned derivatives up to 16 MiB cache for one hour. Originals, manifests and Range requests pass through. Remove routes and purge the cache to roll back.

## Verify

From the deployment root, run `bun test ops/media/edge.test.mjs` with Bun 1.5.0 and `./9drive/e2e/media-run.sh`. The latter builds disposable Docker services and tests private and shared previews, byte ranges, seeking, HLS, renewal, revocation and expiry in Chromium against emulated S3.

Separately verify the deployed proxy and Google Drive, native mobile playback, slow connections and long sessions. Use [viewer diagnostics](../../9drive/docs/media-metrics.md) and `RENDITION_METRICS=true` for aggregate timings.
