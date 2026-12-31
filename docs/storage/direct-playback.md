# Direct S3 playback

An authorized video preview token can include a direct S3 URL. Each preview, public download, thumbnail and rendition capability is checked against the owner's current file and permissions. Authorization can also issue a bodyless redirect to a fresh signed object URL. An expired or revoked application capability cannot mint another URL. Previously issued S3 URLs remain valid until their own expiry.

| Setting | Behavior |
| --- | --- |
| `S3_DIRECT_PLAYBACK_ENDPOINT_ALLOWLIST` | Optional list of HTTPS origins allowed for the video token's direct URL. The registered HTTPS endpoint is used by default. Bucket subdomains are allowed with the same port. |
| `S3_DIRECT_PLAYBACK_TTL_SECONDS` | Defaults to 300 and is capped at 900 for that URL. Inline original redirects last 600 seconds (media pipelines pin the redirected URL for later range reads, so it must outlive the preview capability window); attachment redirects last 60 seconds. Private artifact redirects last at most 45 seconds. |

Give storage its own origin. Support GET, HEAD, browser CORS and byte ranges for seeking. Avoid forwarding cookies, authorization headers, application tokens or the page referrer. Keep redirect responses and object URLs out of caches and logs. Refresh a failed capability through the API after reauthorization. Incompatible providers fail explicitly.

See [preview delivery](../media/playback.md) for segmented playback and restrictions.
