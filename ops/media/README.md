# Thumbnail operations

Enroll a trusted owner-scoped worker with `image.thumbnail`, `video.thumbnail`, or both. Run the [external thumbnail image](../../9drive/workers/README.md) on the worker machine. Its only credential is the worker token. Give it network access to the authenticated control endpoint and the account's HTTPS S3 storage.

## Rotation and troubleshooting

- Drain current work. Rotate the registration, replace its private token file on the worker host and restart the worker. Check its heartbeat, advertised formats, available slots and the owner's selected route.
- A queued job waits for an eligible worker. Check source verification, grant changes, cooldowns and available worker resources. Keep failed source, signing and storage checks visible.
- Workers sample video using bounded signed ranges. The helper receives byte ranges through pipes on the worker. The API verifies the source generation before signing and before publication.
- Workers send WebP directly to S3. The API stores receipts and validates declared length, MIME and integrity. A storage service that omits a SHA-256 response requires the trusted worker to verify the stored object against the original digest.
- Authorized delivery returns a short-lived redirect with `private, no-store`. Keep credentials and redirect locations out of logs. Public capabilities, owner sessions and versions are checked before minting URLs. Regeneration supersedes previous publication identities.

See the [protocol](../../docs/workers/thumbnail-protocol.md) and [playback guide](../../docs/media/playback.md). The offline configuration check is `bash ops/media/check.sh`.
