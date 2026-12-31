# Preview delivery

A private client requests `POST /files/:id/preview-token`. A public client uses an active, unexpired file share. The returned application path authorizes short-lived S3 redirects for originals and individual published artifacts. The API returns only control JSON, headers and empty redirects. Storage handles byte ranges, seeking and response bodies.

- The `media.json` manifest lists relative names for eligible resources. Resolve playlist entries against the authorized application path. Request each playlist, initialization segment, video segment, storyboard and poster separately. Direct S3 URLs are specific to one object.
- Manual posters override automatic posters and are bound to the current source. Changing the source invalidates previous capabilities. Wait for queued receipts on HTTP 202. Reauthorize after a stale version. Do not persist signed locations.
- Repaired and partial media use a verified presentation for private preview. Preserve the untouched original as a distinct authenticated attachment. An unsafe or ambiguous presentation can be unavailable. Share revocation stops issuance of new URLs.
- Keep nginx and application responses private. Avoid caching redirects, capability paths and playlists at a shared edge. Never add an API media cache.

For the five video playback cases (direct, remux, encoded MP4, and the two HLS paths), see the [video playback policy](../../9drive/docs/video-playback.md#playback-cases), including the [playback readiness gate](../../9drive/docs/video-playback.md#playback-readiness) and [foreground job priority](../../9drive/docs/video-playback.md#workers-and-job-triggers).

See [direct playback settings](../storage/direct-playback.md), [renditions](renditions.md) and [transfer operations](../../9drive/docs/storage/transfers.md).
